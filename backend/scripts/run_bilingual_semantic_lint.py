"""Run bilingual semantic rules using the repository Paper Model and campus API."""
from __future__ import annotations

import argparse
import difflib
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from functools import partial
import json
import math
import os
import re
import sqlite3
import unicodedata
import urllib.request
import urllib.error
import time

_LAST_REQUEST_AT = 0.0
from pathlib import Path
from threading import Lock
from typing import Any

from paper_model_bilingual_rules import extract_bilingual_facts, _json_object
from pdf_evidence_locations import quote_rects as _quote_rects, quote_location, evidence_document
from paper_compiler.frontend import build_paper
from paper_compiler.campus_requests import campus_request
from paper_compiler.semantic_cache import SemanticResponseCache
from paper_compiler.semantic_schemas import campus_response_format
from paper_compiler.abstract_metric_evidence import counterpart_measurement_hints, generic_metric_context, metric_evidence
from paper_compiler.typo_spelling import (cited_author_evidence, discovery_hint, disputed_term_evidence,
                                         manuscript_contrasts, requires_author_evidence, typo_reason_matches_replacement)
from semantic_recovery import is_transient_failure, retry_transient_operation
from paper_compiler.storage import json_bytes
from paper_compiler.account_credit import bill_model_request, billing_rule
from paper_compiler.timeout_recovery import (new_retry_state, read_timeout_retry, recover_typo_chunk,
                                            is_read_timeout, is_socket_timeout, ProviderReadTimeout,
                                            TypoDiscoveryFormatError, merge_typo_discoveries)
from native_typo_scope import filter_native_typo_ir


BILINGUAL_RULES = {
    "bilingual_abstract_consistency_check",
    "bilingual_keywords_correspondence_check",
}
TYPO_RULE = "typo_detection_check"
NUMERIC_RULE = "abstract_numeric_consistency_check"
API_CAPACITY_MESSAGE = "当前系统使用人数较多，API 调用暂时繁忙，请稍后重试。"
RULE_RETRY_MESSAGE = "当前规则暂时无法完成，请稍后重试。"
API_TIMEOUT_MESSAGE = "API 响应超时，部分检测未完成。已完成的有效结果仍予以保留。"
_TYPO_JSON_SCHEMAS = {
    'typo-discovery': '只返回含 errors 数组的 JSON 对象。数组每项必须含非空字符串 original、context、reason，corrected 必须为字符串；空字符串仅作为待复核候选，不代表有效替换。没有候选时返回 {"errors":[]}。',
    'typo-review': '只返回含 accepted 和 reason 的 JSON 对象。accepted 必须为 JSON 布尔值，reason 必须为非空字符串。',
    'typo-fields': '只返回含 accepted 和 reason 的 JSON 对象。accepted 必须为 JSON 布尔值，reason 必须为非空字符串；accepted 为 true 时还必须含非空字符串 original、corrected。',
}
_TYPO_OUTPUT_LIMITS = {'typo-discovery':2048,'typo-review':512,'typo-fields':512}
_TYPO_AMBIGUOUS_REVIEW_LIMIT = 8
_TYPO_CONTEXT_RADIUS = 72
_KEYWORD_RESPONSE_CONTRACT = 'keyword-comparison'
# Complete bilingual terms only. Substrings and reordered words in other
# terminology still require semantic review.
_KEYWORD_EQUIVALENTS = (
    ({'自动化机器学习'}, {'automated machine learning'}),
    ({'算法受控优化', '受控算法优化'}, {
        'controlled algorithm optimization', 'controlled optimization of algorithms',
    }),
)


class ModelOutputTruncated(ValueError):
    output_truncated = True

    def __init__(self, usage):
        super().__init__('模型输出达到上限，检测未完成')
        self.known_model_usage = usage


class KeywordCoverageIncomplete(ValueError):
    def __init__(self, usage):
        super().__init__('关键词重试结果无法确认两侧完整覆盖')
        self.known_model_usage = usage


def _combined_usage(*records):
    return {key: sum(record.get(key, 0) for record in records)
            for key in ('input_tokens', 'output_tokens')}


def public_failure_message(error: object) -> str:
    """Keep transport, SQLite and provider internals out of user reports."""
    if str(error).startswith('可用额度不足'):
        return '可用额度不足，无法继续模型检测；您仍可使用不消耗额度的规则。'
    detail = str(error or "").lower()
    if is_read_timeout(error) or detail in ('timed out','<urlopen error timed out>') or any(
            marker in detail for marker in ('read operation timed out','read timed out','read timeout','socket timed out')):
        return API_TIMEOUT_MESSAGE
    capacity_markers = (
        "database is locked", "locked", "http 429",
        "http_429", "rate limit", "too many requests", "api request", "connection",
        "deepseek", "campus api", "shared slot", "service unavailable",
    )
    return API_CAPACITY_MESSAGE if any(marker in detail for marker in capacity_markers) else RULE_RETRY_MESSAGE


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--rule", action="append", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--progress-jsonl", action="store_true")
    parser.add_argument("--allow-incomplete-structure", action="store_true")
    parser.add_argument("--typo-workers", type=int, choices=range(1, 9), default=None, help=argparse.SUPPRESS)
    return parser.parse_args()


def api_config() -> tuple[str, str, str, str]:
    from paper_compiler.model_selection import external_model_config
    external = external_model_config()
    if external:
        return external['MAAS_API_KEY'], external['MAAS_BASE_URL'], external['MAAS_MODEL'], external['MODEL_PROVIDER']
    campus = (
        os.environ.get("SJTU_API_KEY", "").strip()
        and os.environ.get("SJTU_API_BASE_URL", "").strip()
        and os.environ.get("SJTU_API_MODEL", "").strip()
    )
    if campus:
        return (
            os.environ["SJTU_API_KEY"].strip(),
            os.environ["SJTU_API_BASE_URL"].rstrip("/"),
            os.environ["SJTU_API_MODEL"].strip(),
            "sjtu",
        )
    key = os.environ.get("REVIEW_PILOT_DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise RuntimeError("语义规则尚未配置校内 SJTU_API_*")
    return key, "https://api.deepseek.com", "deepseek-v4-flash", "deepseek"


def _typo_json(content,contract):
    """Decode the whole answer; recover only complete top-level array prefixes."""
    if isinstance(content,dict):return content
    if not isinstance(content,str):raise ValueError('错别字模型未返回 JSON 对象')
    text=content.strip()
    fenced=re.fullmatch(r'```(?:json)?\s*(.*?)\s*```',text,re.S|re.I)
    if fenced:text=fenced.group(1)
    try:return json.loads(text)
    except ValueError as error:
        if contract!='typo-discovery':raise ValueError('错别字模型未返回完整 JSON') from error
        # Never promote a nested object from a malformed outer envelope. The
        # only salvageable prefix starts with the actual errors array.
        prefix=re.sub(r'\A```(?:json)?\s*','',text,flags=re.I)
        start=re.match(r'\A\s*\{\s*"errors"\s*:\s*\[',prefix)
        rows=[]
        if start:
            position=start.end();decoder=json.JSONDecoder()
            while len(rows)<20:
                while position<len(prefix) and prefix[position].isspace():position+=1
                try:row,position=decoder.raw_decode(prefix,position)
                except ValueError:break
                rows.append(row)
                while position<len(prefix) and prefix[position].isspace():position+=1
                if position>=len(prefix) or prefix[position]!=',':break
                position+=1
        raise TypoDiscoveryFormatError({'errors':rows}) from error


def request_json(messages: list[dict[str, str]], *, observer=None, response_contract=None,
                 _format_retry=False, _timeout_state=None, remaining_time=None,
                 _output_limit=None, alignment_counts=None, target_count=None, _object_only=False,
                 _compact=False) -> tuple[dict[str, Any], dict[str, int]]:
    global _LAST_REQUEST_AT
    timeout_state=_timeout_state if _timeout_state is not None else new_retry_state()
    if remaining_time is not None:remaining_time()
    key, base_url, model, _provider = api_config()
    if _provider == "deepseek":
        try:
            min_interval = max(0.0, float(os.environ.get("SJTU_API_MIN_INTERVAL_SECONDS", "6")))
        except (TypeError, ValueError):
            min_interval = 6.0
        wait = min_interval - (time.monotonic() - _LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(min(wait,max(0,remaining_time())) if remaining_time is not None else wait)
            if remaining_time is not None:remaining_time()
        _LAST_REQUEST_AT = time.monotonic()
    # PDF font maps may expose unpaired UTF-16 code units. Keep those units as
    # literal escapes in model input: campus proxies also require scalar UTF-8
    # after decoding JSON. The original messages/IR remain untouched.
    model_messages = [{name: value.encode('utf-8', 'backslashreplace').decode('utf-8')
                       if isinstance(value, str) else value for name, value in message.items()}
                      for message in messages]
    if _format_retry and response_contract in _TYPO_JSON_SCHEMAS:
        field_repair = ''
        if response_contract == 'typo-fields':
            field_repair = (
                '只有原段落中明确可定位的错误汉字和另一个不同的替换汉字同时存在时才返回 accepted=true。'
                '没有可逐字定位的替换、仅涉及删除或插入、内容原本正确或无法确认时，'
                '必须返回 {"accepted":false,"reason":"简述当前候选不能确认的原因"}。'
                '不要在否决结果中返回 original 或 corrected。'
            )
        model_messages.append({'role':'user','content':
            '上次返回未满足 JSON 格式要求，请重新完成原任务。'+_TYPO_JSON_SCHEMAS[response_contract]+
            field_repair+'沿用原任务的判断标准和原文范围，不得补造候选或省略核验。'})
    output_limit=_output_limit if _output_limit is not None else _TYPO_OUTPUT_LIMITS.get(response_contract,8192)
    payload = {
        "model": model,
        "messages": model_messages,
        "temperature": 0,
        "max_tokens": output_limit,
        "response_format": {"type": "json_object"},
    }
    if _provider == 'siliconflow':
        payload.pop('response_format', None)
        payload['enable_thinking'] = False
    elif _provider == 'sjtu':
        # Retain the numeric audit's original request. Its compact recovery
        # needs the output budget for the locators even with tracing enabled.
        if observer is None or _compact:
            payload['chat_template_kwargs'] = {'thinking': False}
        if observer is None and not _object_only:
            contract = 'abstract-alignment' if alignment_counts is not None else response_contract
            payload['response_format'] = campus_response_format(contract, alignment_counts=alignment_counts, target_count=target_count)
    cache = None
    cache_root = os.environ.get('SJTU_API_RESPONSE_CACHE_DIR', '').strip()
    if _provider in {'sjtu', 'siliconflow'} and observer is None and cache_root and not _compact:
        cache = SemanticResponseCache(cache_root, base_url, key, payload, response_contract=response_contract)
        cached = cache.read()
        if cached is not None:
            timeout_state['cacheable_response'] = True
            return cached, {'input_tokens': 0, 'output_tokens': 0}
    if observer:
        from urllib.parse import urlsplit
        observer('request_config', {'provider': _provider, 'host': urlsplit(base_url).hostname, 'parameters': payload})
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json_bytes(payload),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        request_timeout = max(
            120.0,
            float(os.environ.get("SJTU_API_REQUEST_TIMEOUT_SECONDS", "300")),
        )
    except (TypeError, ValueError):
        request_timeout = 300.0
    attempts = 0
    def send(remaining):
        def transport():
            nonlocal attempts
            attempts += 1
            if observer:
                observer('request_attempt', {'attempt': attempts})
            try:
                available=min(remaining,remaining_time()) if remaining_time is not None else remaining
                try:
                    response=opener.open(request,timeout=available)
                except Exception as error:
                    # A connect/task/queue timeout is not a response-read timeout.
                    # SSL header reads can expose this explicit read error here.
                    if is_socket_timeout(error) and any(marker in str(error).lower() for marker in
                            ('read operation timed out','read timed out','read timeout')):
                        raise ProviderReadTimeout(str(error)) from error
                    raise
                with response:
                    try:return response.read(8 * 1024 * 1024 + 1)
                    except Exception as error:
                        if is_socket_timeout(error):raise ProviderReadTimeout(str(error)) from error
                        raise
            except urllib.error.HTTPError as error:
                if observer:
                    observer('http_error', {'attempt': attempts, 'status': error.code})
                raise
        # The queue can wait without holding funds. Each actual attempt has one
        # receipt; valid usage settles before answer decoding or validation.
        return bill_model_request(payload, transport)
    try:
        options={'payload':payload}
        if remaining_time is not None:options['remaining_time']=remaining_time
        def dispatch():
            for retry in range(2):
                try:
                    return campus_request(request.full_url,dict(request.header_items()),request_timeout,send,**options)
                except urllib.error.HTTPError as error:
                    if _provider != 'siliconflow' or error.code != 429 or retry:
                        raise
                    from paper_compiler.model_selection import wait_for_external_retry
                    wait_for_external_retry(error, remaining_time)
        raw = read_timeout_retry(dispatch,
                                 state=timeout_state,remaining_time=remaining_time,observer=observer)
    except sqlite3.OperationalError as error:
        # A lock after send may be in settlement or queue cleanup. Replaying a
        # successful inference there would charge it twice.
        error.request_not_sent = attempts == 0
        raise
    except urllib.error.HTTPError as error:
        detail = error.read(2000).decode("utf-8", "replace")
        if (error.code in (400, 422) and payload.get('response_format', {}).get('type') == 'json_schema'
                and re.search(r'json.schema|response.format|guided.decoding', detail, re.I)
                and re.search(r'not.supported|unsupported|invalid|not.allowed|not.permitted|not.implemented', detail, re.I)):
            # A gateway that rejects this schema has not run inference. Keep local
            # validation and recover just this call using its original JSON mode.
            return request_json(messages, observer=observer, response_contract=response_contract,
                                alignment_counts=alignment_counts, target_count=target_count, _object_only=True,
                                _format_retry=_format_retry, _timeout_state=timeout_state,
                                remaining_time=remaining_time, _output_limit=_output_limit, _compact=_compact)
        label = '校外' if _provider == 'siliconflow' else '校内'
        raise RuntimeError(f"{label} DeepSeek 请求失败（HTTP {error.code}）：{detail[:500]}") from error
    if observer:
        observer('raw_response', {'body': raw.decode('utf-8', 'replace')})
    data = json.loads(raw)
    usage = data.get("usage") or {}
    known_usage = {"input_tokens": int(usage.get("prompt_tokens") or 0),
                   "output_tokens": int(usage.get("completion_tokens") or 0)}
    choice = (data.get('choices') or [{}])[0]
    finish_reason = choice.get('finish_reason')
    timeout_state['cacheable_response'] = finish_reason == 'stop'
    truncated = finish_reason == 'length'
    if truncated and response_contract not in _TYPO_JSON_SCHEMAS and (
            observer or response_contract == _KEYWORD_RESPONSE_CONTRACT):
        raise ModelOutputTruncated(known_usage)
    if _compact and response_contract == _KEYWORD_RESPONSE_CONTRACT and finish_reason != 'stop':
        raise KeywordCoverageIncomplete(known_usage)
    try:
        content = (choice.get("message") or {}).get("content")
        result = (_typo_json(content,response_contract) if response_contract in _TYPO_JSON_SCHEMAS
                  else content if isinstance(content, dict) else _json_object(content))
        if response_contract in _TYPO_JSON_SCHEMAS and truncated:
            if response_contract=='typo-discovery':raise TypoDiscoveryFormatError(result)
            raise ValueError('模型输出达到上限，检测未完成')
        if response_contract in _TYPO_JSON_SCHEMAS and not timeout_state['cacheable_response']:
            if response_contract=='typo-discovery':raise TypoDiscoveryFormatError(result)
            raise ValueError('错别字模型响应未完整结束')
        if response_contract in _TYPO_JSON_SCHEMAS and not SemanticResponseCache.reusable(result,response_contract):
            if response_contract=='typo-discovery':raise TypoDiscoveryFormatError(result)
            raise ValueError(f'错别字模型返回字段不完整（{response_contract}）')
    except ValueError as error:
        if truncated:
            error.args=('模型输出达到上限，检测未完成',)
            error.output_truncated = True
        # A malformed discovery answer is not a clean chunk. Retry only its
        # format once; every HTTP attempt still passes the queue and billing.
        expand=truncated and output_limit<8192
        if response_contract in _TYPO_JSON_SCHEMAS and (expand or (not truncated and not _format_retry)):
            timeout_state['reason']='output_limit' if expand else 'format'
            # A complete response can still select the positive branch of the
            # gateway's union without producing a replacement. Reconsider the
            # same candidate in JSON-object mode and keep local validation.
            retry_object_only = _object_only or (not expand and response_contract == 'typo-fields')
            try:
                result, retried_usage = request_json(messages, observer=observer,
                    response_contract=response_contract, _format_retry=_format_retry if expand else True,
                    _output_limit=min(8192,output_limit*2) if expand else output_limit,
                    _timeout_state=timeout_state,remaining_time=remaining_time,
                    alignment_counts=alignment_counts, _object_only=retry_object_only, _compact=_compact)
            except Exception as retried_error:
                if response_contract=='typo-discovery' and getattr(error,'partial_typo_result',None):
                    retried_error.partial_typo_result=merge_typo_discoveries(
                        error.partial_typo_result,getattr(retried_error,'partial_typo_result',None))
                previous = getattr(retried_error, 'known_model_usage', {})
                retried_error.known_model_usage = {key: value + previous.get(key, 0)
                                                 for key, value in known_usage.items()}
                raise
            if response_contract=='typo-discovery':
                result=merge_typo_discoveries(getattr(error,'partial_typo_result',None),result)
            if cache and timeout_state.get('cacheable_response'):
                cache.write(result)
            return result, {key: value + retried_usage.get(key, 0)
                            for key, value in known_usage.items()}
        error.known_model_usage = known_usage
        raise
    if cache and finish_reason == 'stop':
        cache.write(result)
    return result, known_usage


def prompt_for(rule_id: str, facts: dict[str, Any]) -> str | None:
    if rule_id == NUMERIC_RULE:
        return None
    if rule_id == "bilingual_abstract_consistency_check":
        left, right = facts.get("chinese_abstract"), facts.get("english_abstract")
        if not left or not right:
            return None
        return (
            # Preflight/context helper; the two model prompts are assembled by
            # _run_aligned_abstract with their separate alignment/review schemas.
            "必须双向覆盖每个完整句子。信息缺失型不一致须经全文复核确认独立核心事实完全缺失。"
            "missing_in_english / missing_in_chinese 仅由复核确认的方向生成。\n"
            "中文摘要：\n" + _numbered_abstract(_abstract_sentences(left)) +
            "\n\n英文摘要：\n" + _numbered_abstract(_abstract_sentences(right))
        )
    left, right = facts.get("chinese_keywords"), facts.get("english_keywords")
    if not left or not right:
        return None
    return _keyword_prompt(facts)


def _keyword_source_key(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value or ''))).strip().casefold()


def _keyword_matching_forms(keywords):
    source = keywords.get('values') or []
    comparison = keywords.get('match_values') or []
    return comparison if len(comparison) == len(source) else source


def _known_keyword_matches(facts):
    left = facts['chinese_keywords'].get('values') or []
    right = facts['english_keywords'].get('values') or []
    comparison = _keyword_matching_forms(facts['english_keywords'])
    pairs = []
    for chinese_terms, english_terms in _KEYWORD_EQUIVALENTS:
        chinese = [value for value in left if _keyword_source_key(value) in chinese_terms]
        english = [raw for raw, form in zip(right, comparison)
                   if _keyword_source_key(raw) in english_terms or _keyword_source_key(form) in english_terms]
        if len(chinese) == len(english) == 1:
            pairs.append((chinese[0], english[0]))
    return pairs


def _keyword_prompt(facts, *, compact=False):
    left = facts['chinese_keywords'].get('values') or []
    right = facts['english_keywords'].get('values') or []
    comparison = _keyword_matching_forms(facts['english_keywords'])
    source_note = ''
    if comparison != right:
        source_note = (
            '英文列表提供按 PDF 断行归并的比较写法。只按概念比较；'
            '原文连字符照录也不代表拼写错误、有概念冲突或缺失。原文与比较列表按顺序对应。\n'
            '英文关键词原文：' + json.dumps(right, ensure_ascii=False) + '\n'
        )
    confirmed = _known_keyword_matches(facts)
    if confirmed:
        source_note += '以下完整关键词已经确认语义对应：' + json.dumps(confirmed, ensure_ascii=False) + '\n'
    right = comparison
    if compact:
        contract = (
            '两侧列表各自从 1 开始编号。只输出精简 JSON，格式为 '
            '{"outcome":"consistent","summary":"简短结论","pairs":[[1,1,true,"简短依据"]],'
            '"missing_chinese":[],"missing_english":[]}。outcome 限 consistent、inconsistent、inconclusive。'
            'pairs 每项依次是中文编号、英文编号、布尔值 match、简短中文依据，不要复述原词。'
            '可用 null 表示没有对应项，并在相应的 missing 数组内列出原项编号。'
            'missing_english 使用中文编号，missing_chinese 使用英文编号。'
            '逐项覆盖两侧所有编号，无需给出推理过程。\n'
        )
        left, right = list(enumerate(left, 1)), list(enumerate(right, 1))
    else:
        contract = (
            '仅返回 JSON，键为：outcome (consistent|inconsistent|inconclusive), '
            'summary, pairs (array of objects with chinese, english, match, reason), '
            'missing_chinese (array), missing_english (array)。\n'
        )
    return (
        "按研究对象、作用和条件匹配中英文关键词。拼写及版式检查不属于本规则。请用简体中文填写 summary、reason 和其它说明字段。"
        + contract
        + "关键词以逗号或分号等原文分隔符分项，and连接的短语仍是一项。"
        + "换行、同义译法、词序、单复数和修饰位置本身不足以证明概念不同；"
        + "报告冲突时，说明哪一个对象、操作或条件实际发生了变化。\n"
        + source_note
        + "中文关键词：" + json.dumps(left, ensure_ascii=False)
        + "\n英文关键词：" + json.dumps(right, ensure_ascii=False)
        + _terminology_prompt(facts)
    )


_PDF_WRAP = '\ue000'
_ABSTRACT_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？；])\s*|(?<=[.!?])\s+(?=(?:[•●▪]\s*)?[A-Z0-9(])")
_ABSTRACT_ITEM_NUMBER = re.compile(r"[1-9][0-9]?\.(?!\S)")


def _abstract_sentences(text: str, *, mark_wraps=False) -> list[str]:
    if mark_wraps:
        # Preserve literal hyphens; only a hyphen immediately at a PDF line
        # boundary can be discretionary. Keep the signed source text separately.
        text = re.sub(r"(?<=[A-Za-z])-[ \t]*\r?\n[ \t]*(?=[a-z])", _PDF_WRAP, text)
    normalized = _model_piece(text)
    sentences = []
    start = 0
    for boundary in _ABSTRACT_SENTENCE_BOUNDARY.finditer(normalized):
        sentence = normalized[start:boundary.start()].strip()
        if _ABSTRACT_ITEM_NUMBER.fullmatch(sentence):
            following = boundary.end()
            # Preserve the original separator inside a numbered item. A
            # detached number is not a proposition for the semantic rule.
            if (boundary.group().count('\n') <= 1
                    and not _ABSTRACT_ITEM_NUMBER.match(normalized, following)
                    and normalized[following:following + 1] not in ('•', '●', '▪')):
                continue
        elif sentence:
            sentences.append(sentence)
        start = boundary.end()
    tail = normalized[start:].strip()
    if tail and not _ABSTRACT_ITEM_NUMBER.fullmatch(tail):
        sentences.append(tail)
    return sentences


def _numbered_abstract(sentences: list[str], keys=None) -> str:
    return "\n".join((f"[{index}; key={keys[index-1]}] " if keys else f"[{index}] ") + sentence
                     for index, sentence in enumerate(sentences, 1))


def _alignment_sentence_keys(sentences, language):
    import hashlib
    return [f'{language}_{index:x}_{hashlib.sha256(sentence.encode("utf-8", errors="surrogatepass")).hexdigest()[:8]}'
            for index, sentence in enumerate(sentences, 1)]


def _compact_claim(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("-", "").lower()


def _terminology_prompt(facts):
    context = facts.get('terminology_context') or []
    return ('\n正文术语依据（只用于澄清本篇概念和命名；不能代替另一摘要未表达的研究事实，'
            '不能把正文含有某个结果当成摘要已有该结果）：\n'
            + json.dumps(context, ensure_ascii=False)) if context else ''


def _keyword_review_prompt(facts, *, compact=False):
    grounding = (
        '逐项完整覆盖两侧列表，pairs 的两侧编号必须来自对应原列表，match必须为布尔值。'
        if compact else
        '逐项完整覆盖两侧列表，pairs.chinese/english 必须来自对应列表，英文可使用原文或对应的断行归并写法，match 必须为布尔值。'
    )
    return (
        '独立复核中英文关键词，不沿用初审结论。只报告有证据的概念缺失或实质概念冲突。'
        '更地道的译法、连字符版式、名词词性或没有证明对象改变的宽窄措辞不是实质冲突。'
        '结合两侧摘要及正文定义识别同一研究对象；名称不同不自动等于方法不同。'
        + grounding
        + '确无对应项时在missing_english列出缺少英文对应的中文原项，'
        'missing_chinese列出缺少中文对应的英文原项。每个不匹配必须说明实际不同的概念。\n'
        + _keyword_prompt(facts, compact=compact)
        + '\n中文摘要（辅助术语理解）：\n' + str(facts.get('chinese_abstract') or '')
        + '\n英文摘要（辅助术语理解）：\n' + str(facts.get('english_abstract') or '')
    )


def _expand_keyword_response(payload, facts):
    left = facts['chinese_keywords'].get('values') or []
    right = facts['english_keywords'].get('values') or []

    def term(index, terms):
        if type(index) is not int or not 1 <= index <= len(terms):
            raise ValueError('invalid keyword source index')
        return terms[index - 1]

    if (not isinstance(payload, dict)
            or not isinstance(payload.get('summary'), str)
            or not all(isinstance(payload.get(key), list)
                       for key in ('pairs', 'missing_chinese', 'missing_english'))):
        raise ValueError('invalid compact keyword response')

    missing_english = [term(index, left) for index in payload['missing_english']]
    missing_chinese = [term(index, right) for index in payload['missing_chinese']]
    covered_left, covered_right = set(payload['missing_english']), set(payload['missing_chinese'])
    pairs = []
    match_by_pair = {}
    for row in payload['pairs']:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError('invalid compact keyword pair')
        zh, en, match, reason = row
        chinese = term(zh, left) if zh is not None else None
        english = term(en, right) if en is not None else None
        if type(match) is not bool or match_by_pair.get((zh, en), match) != match:
            raise ValueError('conflicting compact keyword pair')
        if match and (zh in payload['missing_english'] or en in payload['missing_chinese']):
            raise ValueError('conflicting compact keyword pair')
        match_by_pair[zh, en] = match
        pairs.append({'chinese': chinese, 'english': english, 'match': match, 'reason': reason})
        if zh is not None:
            covered_left.add(zh)
        if en is not None:
            covered_right.add(en)
    if covered_left != set(range(1, len(left) + 1)) or covered_right != set(range(1, len(right) + 1)):
        raise ValueError('incomplete compact keyword source coverage')
    return {
        'outcome': payload.get('outcome'), 'summary': payload['summary'], 'pairs': pairs,
        'missing_english': missing_english, 'missing_chinese': missing_chinese,
    }


def _request_keyword_json(prompt, facts, *, review=False):
    def request(text, **options):
        return request_json([{'role': 'user', 'content': text}],
                            response_contract=_KEYWORD_RESPONSE_CONTRACT, **options)
    try:
        return request(prompt)
    except ModelOutputTruncated as truncated:
        retry_prompt = (_keyword_review_prompt(facts, compact=True) if review
                        else _keyword_prompt(facts, compact=True))
        try:
            compact, used = request(retry_prompt, _compact=True)
        except Exception as error:
            previous_usage = getattr(error, 'known_model_usage', {})
            error.known_model_usage = _combined_usage(truncated.known_model_usage, previous_usage)
            if isinstance(error, ValueError) and previous_usage and not isinstance(error, ModelOutputTruncated):
                raise KeywordCoverageIncomplete(error.known_model_usage) from error
            raise
        usage = _combined_usage(truncated.known_model_usage, used)
    try:
        checked = _validate_keyword_review(_expand_keyword_response(compact, facts), facts)
    except ValueError as error:
        raise KeywordCoverageIncomplete(usage) from error
    if checked['outcome'] == 'inconclusive':
        raise KeywordCoverageIncomplete(usage)
    return checked, usage


def _review_keyword_mismatch(facts):
    payload, usage = _request_keyword_json(_keyword_review_prompt(facts), facts, review=True)
    return _validate_keyword_review(payload, facts), usage


def _ground_keyword_review(payload, facts):
    def source_map(keywords):
        values = keywords.get('values') or []
        lookup = {_keyword_source_key(value): value for value in values}
        aliases = {}
        for raw, form in zip(values, _keyword_matching_forms(keywords)):
            aliases.setdefault(_keyword_source_key(form), set()).add(raw)
        for key, terms in aliases.items():
            if key not in lookup and len(terms) == 1:
                lookup[key] = next(iter(terms))
        return lookup

    lookups = {field: source_map(facts[field + '_keywords']) for field in ('chinese', 'english')}
    def source(field, value):
        return lookups[field].get(_keyword_source_key(value), value)

    grounded = dict(payload)
    if not isinstance(payload.get('pairs'), list):
        return grounded
    pairs = [{**row, **{field: source(field, row.get(field)) for field in lookups}}
             if isinstance(row, dict) else row for row in payload['pairs']]
    for key, field in [('missing_english', 'chinese'), ('missing_chinese', 'english')]:
        if isinstance(payload.get(key), list):
            grounded[key] = [source(field, value) for value in payload[key]]

    confirmed = _known_keyword_matches(facts)
    if confirmed:
        matched_left, matched_right = zip(*confirmed)
        unrelated = []
        corrected = False
        for row in pairs:
            if not isinstance(row, dict):
                unrelated.append(row)
                continue
            left, right = row.get('chinese'), row.get('english')
            if left in matched_left or right in matched_right:
                corrected |= (left, right) not in confirmed or row.get('match') is not True
            else:
                unrelated.append(row)
        for key, terms in [('missing_english', matched_left), ('missing_chinese', matched_right)]:
            if isinstance(grounded.get(key), list):
                remaining = [value for value in grounded[key] if value not in terms]
                corrected |= remaining != grounded[key]
                grounded[key] = remaining
        pairs = [{'chinese': left, 'english': right, 'match': True, 'reason': '两侧完整术语语义对应。'}
                 for left, right in confirmed] + unrelated
        if corrected:
            reasons = [row['reason'] for row in unrelated if isinstance(row, dict)
                       and row.get('match') is False and isinstance(row.get('reason'), str)]
            for key, label in [('missing_english', '缺少英文对应项'), ('missing_chinese', '缺少中文对应项')]:
                if isinstance(grounded.get(key), list) and grounded[key]:
                    reasons.append(label + '：' + '、'.join(str(value) for value in grounded[key]))
            grounded['summary'] = '；'.join(dict.fromkeys(reasons)) or '两侧已核对的关键词语义对应。'
    grounded['pairs'] = pairs
    return grounded


def _validate_keyword_review(payload, facts):
    if not isinstance(payload, dict):
        raise ValueError('invalid keyword review')
    payload = _ground_keyword_review(payload, facts)
    source_term = _keyword_source_key
    left_values = facts['chinese_keywords'].get('values') or []
    right_values = facts['english_keywords'].get('values') or []
    zh = {source_term(v) for v in left_values}
    en = {source_term(v) for v in right_values}
    covered_zh, covered_en = set(), set()
    differences, invalid = False, not zh or not en
    pairs = payload.get('pairs')
    if not isinstance(pairs, list):
        pairs = []; invalid = True
    for pair in pairs:
        if not isinstance(pair, dict):
            invalid = True; continue
        left, right = source_term(pair.get('chinese')), source_term(pair.get('english'))
        missing_left = payload.get('missing_english')
        missing_right = payload.get('missing_chinese')
        reason = pair.get('reason')
        if (type(pair.get('match')) is bool and pair['match'] is False
                and isinstance(reason, str) and reason.strip()):
            if (left in zh and not right and isinstance(missing_left,list)
                    and left in {source_term(v) for v in missing_left}):
                covered_zh.add(left); differences = True; continue
            if (right in en and not left and isinstance(missing_right,list)
                    and right in {source_term(v) for v in missing_right}):
                covered_en.add(right); differences = True; continue
        if (left not in zh or right not in en or type(pair.get('match')) is not bool
                or not isinstance(reason, str) or not reason.strip()):
            invalid = True; continue
        covered_zh.add(left); covered_en.add(right)
        differences |= pair['match'] is False
    for key, known, covered in [('missing_english',zh,covered_zh),('missing_chinese',en,covered_en)]:
        missing = payload.get(key)
        if not isinstance(missing,list):
            invalid = True; continue
        for value in missing:
            term = source_term(value)
            if term not in known:
                invalid = True; continue
            covered.add(term); differences = True
    complete = covered_zh == zh and covered_en == en
    declared = str(payload.get('outcome') or '').strip().casefold()
    outcome = ('inconclusive' if invalid or not complete or declared not in {'consistent','inconsistent'}
               else 'inconsistent' if differences else 'consistent')
    return {**payload, 'outcome':outcome}


def _dismisses_mismatch(reason: str) -> bool:
    return reason.strip("。.!！ ").endswith((
        "不构成缺失", "不构成核心信息缺失", "不存在缺失", "无缺失", "故不缺失",
        "语义等价", "语义一致", "核心内容对应", "不保留", "无需报告", "侧重点不同",
        "不构成实质差异", "不构成矛盾", "核心贡献一致",
    ))


def _different_topics(reason):
    """A change of subject alone cannot establish incompatible assertions."""
    return isinstance(reason,str) and bool(re.search(
        r'(?:主题|话题|研究对象)(?:完全|明显|并)?(?:不同|不一致|不相关)|'
        r'不同(?:的)?(?:主题|话题|研究对象)|'
        r'\b(?:different|unrelated)\s+(?:research\s+)?(?:topics?|subjects?)\b',
        reason,re.I))


def _abstract_mismatch_summary(mismatches: list[dict[str, Any]]) -> str:
    labels = {
        "missing_in_english": "英文摘要缺失",
        "missing_in_chinese": "中文摘要缺失",
        "conflict": "中英文摘要冲突",
        "comparison_needed": "摘要对应句需核对",
    }
    details = []
    for row in mismatches:
        label = labels[row["mismatch_type"]]
        reason = re.sub(r"\s+", " ", str(row.get("reason") or "")).strip(" 。")
        details.append(f"{label}：{reason}" if reason else label)
    return "；".join(details) + "。"




def _normalize_for_model(text: str) -> str:
    # PDF extraction may insert spaces inside Chinese words (e.g. "剔 除").
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)


def _is_cjk(char: str) -> bool:
    return bool(char) and "\u3400" <= char <= "\u9fff"


def _normalize_layout_line_breaks(text: str) -> str:
    # A PDF line break inside one paragraph is layout, not a sentence boundary.
    # Rejoin hyphenated Latin words and CJK text before sending the chunk to the model.
    text = re.sub(r"([A-Za-z])-\s*\r?\n\s*([A-Za-z])", r"\1-\2", text)
    text = re.sub(r"(?<=[\u3400-\u9fff])\s*\r?\n\s*(?=[\u3400-\u9fff])", "", text)
    text = re.sub(r"(?<=[A-Za-z])\s*\r?\n\s*(?=[A-Za-z])", " ", text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _model_piece(text: str) -> str:
    return _normalize_for_model(_normalize_layout_line_breaks(text)).strip("\r\n")


def _join_model_parts(parts: list[str]) -> str:
    result = ""
    for raw in parts:
        piece = _model_piece(raw)
        if not piece:
            continue
        if result and not (_is_cjk(result[-1:]) and _is_cjk(piece[:1])):
            result += "\n"
        result += piece
    return result


def _split_piece(text: str, size: int) -> list[str]:
    pieces = []
    remaining = text
    punctuation = "。！？；.!?;\n"
    while len(remaining) > size:
        candidates = [i + 1 for i, char in enumerate(remaining[:size]) if char in punctuation]
        cut = max(candidates) if candidates else size
        pieces.append(remaining[:cut])
        remaining = remaining[cut:]
    if remaining:
        pieces.append(remaining)
    return pieces


def _body_chunks(ir: dict[str, Any], size: int = 6000) -> list[dict[str, Any]]:
    """Return sentence-aware chunks and source segments for precise locations."""
    nodes = {node.get("id"): node for node in ir.get("nodes", [])}
    body = next((node for node in ir.get("nodes", []) if node.get("kind") == "Body"), None)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    def walk(node_id: str) -> None:
        if node_id in seen: return
        seen.add(node_id)
        node = nodes.get(node_id)
        if not node: return
        if node.get("kind") in {"Paragraph", "Heading"}:
            candidates.append(node)
        for child in node.get("children", []) or []: walk(child)
    for child in (body or {}).get("children", []) or []: walk(child)
    layout_pages = ir.get('layout', {}).get('pages', []) or []
    page_sizes = {int(page.get('page_index', -1)) + 1: (float(page.get('width') or 0), float(page.get('height') or 0)) for page in layout_pages}

    def source_edge(node: dict[str, Any], first: bool) -> dict[str, Any] | None:
        sources = [item for item in (node.get("provenance") or [])
                   if isinstance(item, dict) and isinstance(item.get("page_index"), int)
                   and isinstance(item.get("bbox"), list) and len(item["bbox"]) == 4]
        if not sources:
            return None
        return sources[0] if first else sources[-1]

    def is_layout_continuation(left: dict[str, Any], right: dict[str, Any]) -> bool:
        left_text = str(left.get("text") or "").strip()
        right_text = str(right.get("text") or "").strip()
        reference_prose = left.get("_typo_reference_prose")
        if (left.get("kind") != "Heading" and not reference_prose) or right.get("kind") != "Paragraph":
            return False
        if len(left_text) < 20 or not left_text or not right_text:
            return False
        if not _is_cjk(left_text[-1:]) or not (_is_cjk(right_text[:1]) or right_text[:1].isalnum()):
            return False
        if re.search(r"[。！？；.!?;：:]$", left_text):
            return False
        if not reference_prose and not re.search(r"[，、：,:]", left_text):
            return False
        left_source = source_edge(left, False)
        right_source = source_edge(right, True)
        if not left_source or not right_source or left_source["page_index"] != right_source["page_index"]:
            return False
        if reference_prose:
            return (bool(left.get("_typo_next_line"))
                    and left["_typo_next_line"] == right_source.get("line_id"))
        gap = float(right_source["bbox"][1]) - float(left_source["bbox"][3])
        return 0 <= gap <= 12

    def continues_across_pages(left, right):
        if left.get('kind') != 'Paragraph' or right.get('kind') != 'Paragraph':
            return False
        old, new = source_edge(left, False), source_edge(right, True)
        end, start = str(left.get('text') or '').rstrip(), str(right.get('text') or '').lstrip()
        if (not old or not new or new['page_index'] != old['page_index'] + 1
                or not _is_cjk(end[-1:]) or not _is_cjk(start[:1])):
            return False
        width, height = page_sizes.get(old['page_index'] + 1, (0, 0))
        next_width, next_height = page_sizes.get(new['page_index'] + 1, (0, 0))
        a, b = old['bbox'], new['bbox']
        line_height = a[3] - a[1]
        return (min(width, height, next_width, next_height, line_height) > 0
                and abs(width - next_width) <= line_height and a[1] >= height * .78
                and b[1] <= next_height * .2 and a[2] - a[0] >= width * .55
                and b[2] - b[0] >= next_width * .4 and abs(b[0] - a[0]) <= line_height * 1.25
                and .75 * line_height <= b[3] - b[1] <= 1.4 * line_height)

    ordered: list[dict[str, Any]] = []
    index = 0
    while index < len(candidates):
        node = candidates[index]
        if (node.get("kind") == "Heading" or node.get("_typo_reference_prose")) and index + 1 < len(candidates):
            following = candidates[index + 1]
            if is_layout_continuation(node, following):
                following["_join_previous_layout_node"] = True
                ordered.append(node)
                index += 1
                node = following
        if node.get("kind") == "Paragraph":
            ordered.append(node)
        index += 1
    if not ordered:
        ordered = [node for node in ir.get("nodes", [])
                   if node.get("kind") in {"Paragraph", "UnknownBlock"} and str(
                       node.get("text") or "").strip()]
    layout_lines = {(int(page['page_index']) + 1, line['id']): line
                    for page in layout_pages if 'page_index' in page
                    for line in (page.get('lines') or []) if 'id' in line}
    chunks: list[dict[str, Any]] = []
    current: list[str] = []
    current_model: list[str] = []
    segments: list[dict[str, Any]] = []
    leading_context = ""
    length = 0
    model_length = 0
    def flush(trailing_context: str = "") -> None:
        nonlocal current, current_model, segments, length, model_length, leading_context
        if current:
            chunks.append({"text": "\n".join(current), "model_text": "".join(current_model),
                           "segments": segments[:], "page": segments[0].get("page") if segments else None,
                           "leading_context": leading_context, "trailing_context": trailing_context})
        current, current_model, segments, length, model_length = [], [], [], 0, 0
        leading_context = ""
    previous_node = None
    for node in ordered:
        raw = str(node.get("text") or "")
        if not raw.strip(): continue
        provenance = node.get("provenance") or []
        source_parts = []
        for source in provenance:
            if not isinstance(source, dict) or not isinstance(source.get("page_index"), int):
                continue
            start = source.get("node_text_start")
            end = source.get("node_text_end")
            if not isinstance(start, int) or not isinstance(end, int) or not (0 <= start < end <= len(raw)):
                continue
            source_parts.append((raw[start:end], source))
        if not source_parts:
            source = next((item for item in provenance if isinstance(item, dict)
                           and isinstance(item.get("page_index"), int)), {})
            source_parts = [(raw.strip(), source)]
        page_continuation = previous_node is not None and continues_across_pages(previous_node, node)
        paragraph_break = bool(current) and not node.get("_join_previous_layout_node") and not page_continuation
        previous_node = node
        for source_text, source in source_parts:
            page_index = source.get("page_index")
            page = page_index + 1 if isinstance(page_index, int) else None
            bbox = source.get("bbox") if isinstance(source.get("bbox"), list) else None
            line = layout_lines.get((page, source.get("line_id")))
            line_text = line.get("text") if line else None
            line_range = source.get("text_offsets")
            line_offset = None
            if (isinstance(line_text, str) and line.get("bbox") == bbox
                    and isinstance(line_range, list) and len(line_range) == 2
                    and all(type(value) is int for value in line_range)
                    and 0 <= line_range[0] < line_range[1] <= len(line_text)
                    and line_text[slice(*line_range)] == source_text):
                line_offset = line_range[0]
            for piece in _split_piece(source_text, size):
                normalized_piece = _model_piece(piece).strip()
                previous_normalized = current_model[-1] if current_model else ""
                # Keep paragraph boundaries and rejoin CJK text split by layout.
                separator = ""
                if current and paragraph_break:
                    separator = "\n\n"
                elif current and not (_is_cjk(previous_normalized[-1:]) and _is_cjk(normalized_piece[:1])):
                    separator = "\n"
                if length and length + len(piece) + 1 > size:
                    # Include nearby text on both sides of a chunk cut within a
                    # paragraph. Only the main portion owns finding locations.
                    if paragraph_break:
                        flush()
                    else:
                        prefix = ("".join(current_model) + separator)[-_TYPO_CONTEXT_RADIUS:]
                        flush((separator + normalized_piece)[:_TYPO_CONTEXT_RADIUS])
                        leading_context = prefix
                    separator = ""
                model_length += len(separator)
                current.append(piece)
                current_model.append(separator + normalized_piece)
                paragraph_break = False
                page_width, page_height = page_sizes.get(page, (0.0, 0.0))
                segment = {"text": piece, "page": page, "bbox": bbox,
                           "page_width": page_width, "page_height": page_height,
                           "start": model_length, "end": model_length + len(normalized_piece)}
                if line_offset is not None:
                    segment["glyph_source"] = (line, line_offset)
                    line_offset += len(piece)
                segments.append(segment)
                model_length += len(normalized_piece)
                length += len(piece) + 1
    flush()
    return chunks


def typo_prompt(text: str, contrasts=None) -> str:
    return """角色

你是一名中文学术论文错别字检测器，不是论文润色助手，也不是语法修改助手。

你的唯一任务是识别输入文本中具有明确证据的中文错别字，并提出最小必要修改。

# 检测范围

仅允许报告以下错误：

1. 音近或同音字误用，例如“在接在厉”中的“接”。
2. 字形相近造成的错误，例如“未”与“末”误用。
3. 常见固定词语、成语中明显的用字错误，例如“按步就班”中的“步”。

# 严格禁止

以下情况一律不得报告：

- 语句不通顺、语法不规范、措辞不佳。
- 风格润色、学术表达优化、语义改写。
- 专业术语、算法名称、英文缩写、变量名称及公式符号。
- 合法的不同表达方式、同义词替换。
- 需要跨段落推理才能确定的问题。
- 仅凭语言习惯认为某个词“更常用”的情况。
- 无法在原文中精确定位的错误。

# 判断规则

1. 必须先判断原文是否确实存在错别字，再考虑如何修改。
2. 必须能够说明原字为什么不正确，而不只是解释新字为什么更常见。
3. 修改应当以单字替换为主，不得整句重写。
4. 如果原文表达本身成立，不得报告。
5. 如果两种用字均可能合理，不得报告。
6. 如果不能明确判断，直接忽略该候选。
7. 原文完全正确时，必须返回空数组，禁止为了完成任务而制造错误。
8. 结合候选字两侧原文判断词界。PDF 换行可能把一个词分到两行，行首或行尾不能单独作为词界。
9. 原有术语、引用作者姓名和其他专名需要独立证据。词形少见、读音相近、正文另有不同术语均不足以改字。

# 输出格式

仅输出 JSON：

{"errors":[{"original":"错误原字","corrected":"修改后字","context":"包含错误字的原文片段","reason":"指出具体的用字错误依据"}]}

没有明确错别字时，输出：

{"errors":[]}

只检查以下指定的目标段落。其他上下文仅用于理解，不得从上下文中提取告警。

""" + discovery_hint(text, contrasts) + """目标段落：
""" + text


def typo_verification_prompt(*, original: str, corrected: str, context: str,
                             target_offset: int, author_evidence=(), term_evidence=()) -> str:
    """Independently confirm one model-produced typo candidate.

    Discovery is deliberately permissive enough to find a candidate in a short
    academic-text chunk.  This second, isolated decision is deliberately
    conservative: it is an acceptance gate, never a source of new findings.
    """
    end = target_offset + len(original)
    before, after = context[:target_offset], context[end:]
    marked = f'{before}【{context[target_offset:end]}】{after}'
    revised = f'{before}【{corrected}】{after}'
    reference = ('\n此处引文编号对应参考文献中的原生作者姓名：'
                 + '；'.join(f'[{label}] {name}' for label, name in author_evidence)
                 if author_evidence else '')
    terms = ('\n本文其他位置的用字（仅核对是否为同一个概念）：'
             + '；'.join(f'「{quote}」' for quote in term_evidence)
             if term_evidence else '')
    return f'''角色

你是中文学术论文错别字候选复核器。你不是润色助手；只能确认或否决给定候选，绝不能提出新候选。

仅当以下条件全部满足时 accepted 才能为 true：
1. 原字确实出现在目标段落的给定上下文中；
2. 原字属于明确的音近、同音、形近误用，或固定词语中的明显用字错误；
3. corrected 是对该原字的单字最小替换；
4. 原文用字不成立，而不是仅仅存在更常见的表达。

先按原句独立判断标记字两侧的完整词语、词界和句法功能，再通读仅替换该字的句子。PDF 换行和相邻汉字都不能单独决定词界。如果原字属于一个正确词语，或在句中本身就是用法正确的助动词、副词或连词，必须否决。修改后碰巧出现的相邻词、不同的语法关系或更常用的表达都不能证明原字写错。若称音近或同音，须核对这两个字在此处用法对应的实际读音。

专业术语、算法名称、英文缩写、变量、公式、标点、空格、大小写、排版、语法或措辞问题一律否决。术语较少见、另一个术语更常见、或同文出现不同术语都不能说明用字有误。姓名必须根据此处所引的参考文献等独立证据核对全名，不得以常见姓名用字推断。若接受，理由须指出完整原词及仅修改该字后得到的完整词，并解释原词为什么不能成立。只要存在合理歧义或无法证明，accepted 必须为 false。{reference}{terms}

仅输出 JSON：
{{"accepted":true,"reason":"简短说明原字为何明确错误"}}
或
{{"accepted":false,"reason":"简短说明为何不能确认"}}

目标段落：{context}
候选原字：{original}
候选修改：{corrected}
目标原字是目标段落第 {target_offset + 1} 个字符（从 1 开始）。仅复核括号标记的位置：{marked}
仅替换标记字后（其余原文逐字不变）：{revised}
'''


def typo_field_repair_prompt(*, original: str, corrected: str, context: str,
                             reason: str, source_context: str | None = None) -> str:
    """Repair only malformed fields from an already surfaced model candidate."""
    surrounding_text = f'\n原文前后文（仅供理解本候选）：{source_context}' if source_context and source_context != context else ''
    return f'''角色

你是中文学术论文错别字候选字段复核器。第一阶段已经在下列目标段落中提出一个候选，但可能把错误字和修改后字填错。你只能核对这一条候选，不能从段落中寻找或新增其他错误。

“第一阶段原字字段”和“第一阶段修改字段”是不可信的元数据，绝不能因为它们相同或错误就沿用、否决或限制实际的单字定位。必须以目标段落和候选理由为准：若理由明确指出“某字应为某字”，且该替换能在目标段落中精确验证，就返回那一对实际汉字。

仅当候选理由能够在目标段落中明确证明存在唯一的、单个汉字替换时，返回 accepted=true，并给出原文中实际错误字 original 与修改后字 corrected。若原文正确、存在歧义、不能精确定位，或候选理由不足，必须返回 accepted=false。

不得修改标点、空格、大小写、排版、英文、专业术语、变量、公式或整句措辞。original 与 corrected 必须是不同的单个汉字，且 original 必须在目标段落中出现。

仅输出 JSON：
{{"accepted":true,"original":"错误原字","corrected":"修改后字","reason":"明确的单字误用依据"}}
或
{{"accepted":false,"reason":"不能确认的原因"}}

目标段落：{context}{surrounding_text}
第一阶段原字字段：{original}
第一阶段修改字段：{corrected}
第一阶段理由：{reason}
'''


def _single_cjk_replacement(original: str, corrected: str) -> tuple[str, str] | None:
    """Reduce a model's word-level rendering to its one actual CJK substitution.

    The public result is still always a one-character correction.  Some models
    return ``布署 -> 部署`` despite being instructed to name the erroneous
    character.  That is safe to accept only when the two returned surfaces have
    identical length and exactly one Chinese character differs; phrase rewrites
    and insertions/deletions remain rejected.
    """
    if (not original or not corrected or len(original) != len(corrected)
            or len(original) > 24):
        return None
    changes = [(before, after) for before, after in zip(original, corrected)
               if before != after]
    if len(changes) != 1:
        return None
    before, after = changes[0]
    if not (_is_cjk(before) and _is_cjk(after)):
        return None
    return before, after


def _native_typo_input(ir):
    source = next((a.get('path') for a in ir.get('source_artifacts', []) if a.get('kind') == 'pdf'), None)
    return filter_native_typo_ir(Path(source) if source else None, ir)


def _request_typo_json(messages, *, response_contract):
    partial = None

    def request():
        nonlocal partial
        try:
            result, usage = request_json(messages, response_contract=response_contract)
        except Exception as error:
            # A format-repair request can fail after its first answer supplied
            # complete candidates. Keep them available to the source verifier.
            previous = getattr(error, 'partial_typo_result', None)
            if previous is not None:
                partial = merge_typo_discoveries(partial, previous)
            if partial is not None:
                error.partial_typo_result = partial
            raise
        if partial is not None:
            result = merge_typo_discoveries(partial, result)
        return result, usage

    return retry_transient_operation(request)


def _exact_occurrences(text, quote, start=0, end=None):
    position = text.find(quote, start, end)
    while position >= 0:
        yield position
        position = text.find(quote, position + 1, end)


def _typo_occurrence_context(text, start, end):
    lower = max(0, start - _TYPO_CONTEXT_RADIUS)
    upper = min(len(text), end + _TYPO_CONTEXT_RADIUS)
    return text[lower:upper], start - lower


def _typo_discovery_text(chunk):
    return chunk.get("leading_context", "") + chunk["model_text"] + chunk.get("trailing_context", "")


def _typo_glyph_box(segment, offset, original):
    source = segment.get("glyph_source")
    if not source:
        return None
    line, line_offset = source
    raw = segment["text"]
    normalized = _model_piece(raw).strip()
    index = offset - segment["start"]
    if normalized[index:index + 1] != original:
        return None
    # Layout normalization only changes whitespace in source lines. Match all
    # retained characters before mapping the anchored offset back to the glyph.
    raw_offsets = [position for position, char in enumerate(raw) if not char.isspace()]
    if "".join(raw[position] for position in raw_offsets) != "".join(normalized.split()):
        return None
    character_index = sum(not char.isspace() for char in normalized[:index])
    source_offset = line_offset + raw_offsets[character_index]
    glyph = next((char for char in (line.get("chars") or []) if char.get("start") == source_offset
                  and char.get("end") == source_offset + 1 and char.get("text") == original), None)
    box = glyph.get("bbox") if glyph else None
    if (not isinstance(box, list) or len(box) != 4
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in box)
            or not (box[0] < box[2] and box[1] < box[3])):
        return None
    return box


def run_typo_rule_from_ir(ir: dict[str, Any], *, on_chunk_complete=None, max_workers=None) -> dict[str, Any]:
    if max_workers is not None and (type(max_workers) is not int or not 1 <= max_workers <= 8):
        raise ValueError('typo workers must be an integer between 1 and 8')
    ir, scope = _native_typo_input(ir)
    findings = []
    # The same Paper Model source span can be surfaced through more than one
    # layout node.  Never turn that extraction detail into duplicate findings.
    seen_findings: set[tuple[Any, ...]] = set()
    usage_total = {"input_tokens": 0, "output_tokens": 0}
    # A typo is decided from its sentence-level lexical context.  A 1200-char
    # technical aggregate diluted clear candidates (for example “分祈”) during
    # a full-paper run even though the same paragraph was detected in isolation.
    # _body_chunks still prefers punctuation, so this is not a blind character
    # split across a sentence.
    chunks = _body_chunks(ir, size=1200)
    contrasts = manuscript_contrasts(chunks)
    bibliography = ir.get("_typo_bibliography_authors", {})
    titles = ir.get("_typo_object_titles", ())
    manuscript = "\n\n".join(chunk["model_text"] for chunk in chunks)
    if not chunks and scope is not None:
        return {'rule_run_id': f'run_{TYPO_RULE}', 'rule_id': TYPO_RULE, 'severity':'warning',
                'params':{'chunk_count':0,'chunk_size':1200,'native_text_scope':scope},
                'execution_status':'completed','evidence_mode':'unsupported','outcome':'inconclusive',
                'message':None,
                'findings':[],'model_usage':usage_total}
    failure = None
    completed_chunks = 0
    failed_chunks=[];split_chunks=[]
    output_split_chunks = []
    coverage_limited = False
    def discover(chunk):
        return recover_typo_chunk(_typo_discovery_text(chunk), lambda text: _request_typo_json(
            [{'role':'user','content':typo_prompt(text, contrasts)}],response_contract='typo-discovery'))
    workers = max_workers if max_workers is not None else (8 if all(os.environ.get(name, '').strip() for name in
                       ('SJTU_API_KEY', 'SJTU_API_BASE_URL', 'SJTU_API_MODEL')) else 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(copy_context().run, discover, chunk) for chunk in chunks]
        for index, chunk in enumerate(chunks):
            model_text = _typo_discovery_text(chunk)
            owned_start = len(chunk.get("leading_context", ""))
            owned_end = owned_start + len(chunk["model_text"])
            chunk_failed = False
            ambiguous_review_count = 0
            bypassed_ambiguous_spans = set()
            reviewed_chunk_spans = set()
            seen_chunk_spans = set()
            try:
                payload, usage, discovery_failure, recovered = futures[index].result()
                if recovered:
                    (output_split_chunks if recovered == 'output_limit' else split_chunks).append(index)
                if discovery_failure is not None:
                    chunk_failed=True
                    failure=failure or (str(discovery_failure)[:300] or type(discovery_failure).__name__)
            except Exception as exc:
                # A transient API/cache failure must not discard findings from
                # other completed chunks.  Continue collecting them, but retain
                # the failed chunk in the run status for a retryable result.
                failure = failure or (str(exc)[:300] or type(exc).__name__)
                for key in usage_total:
                    usage_total[key] += getattr(exc, 'known_model_usage', {}).get(key, 0)
                failed_chunks.append(index)
                continue
            usage_total["input_tokens"] += usage["input_tokens"]
            usage_total["output_tokens"] += usage["output_tokens"]
            # Progress is stricter than the legacy report adapter: malformed
            # provider envelopes cannot prolong a task's execution budget.
            chunk_failed = chunk_failed or not (isinstance(payload, dict) and 'errors' in payload
                                and SemanticResponseCache.reusable(payload, 'typo-discovery'))
            rows = payload.get("errors") if isinstance(payload, dict) else []
            if not isinstance(rows, list):
                rows = []
            # A split can retain 20 parent candidates and 20 per child.
            for row in rows[:60 if recovered else 20]:
                if not isinstance(row, dict):
                    continue
                raw_original = str(row.get("original") or "").strip()
                raw_suggestion = str(row.get("corrected") or "").strip()
                context = _model_piece(str(row.get("context") or ""))
                replacement = _single_cjk_replacement(raw_original, raw_suggestion)
                # The public contract deliberately emits only one explicit
                # Chinese-character replacement.  A model may describe it as a
                # short word pair (e.g. 布署→部署), which we reduce only if it
                # contains exactly one same-length CJK substitution.
                if not context:
                    continue
                window = row.get('_recovery_span') if recovered else (0, len(model_text))
                if (not isinstance(window, (tuple, list)) or len(window) != 2
                        or any(type(value) is not int for value in window)
                        or not 0 <= window[0] < window[1] <= len(model_text)):
                    continue
                quote_starts = [position for position in _exact_occurrences(model_text, context, *window)
                                if position < owned_end and position + len(context) > owned_start]
                if not quote_starts:
                    continue
                repaired_reason = None
                if not replacement:
                    surrounding_text = None
                    if len(quote_starts) == 1:
                        start = quote_starts[0]
                        surrounding_text, _ = _typo_occurrence_context(model_text, start, start + len(context))
                    # The discovery model sometimes identifies the right word
                    # in its explanation but repeats the same character in both
                    # JSON fields (e.g. 表→表 while explaining 名→明).  A
                    # separate constrained call may repair only those fields;
                    # it cannot create a candidate outside this exact context.
                    try:
                        repaired, repaired_usage = _request_typo_json([{
                            "role": "user",
                            "content": typo_field_repair_prompt(
                                original=raw_original,
                                corrected=raw_suggestion,
                                context=context, source_context=surrounding_text,
                                reason=str(row.get("reason") or ""),
                            ),
                        }], response_contract='typo-fields')
                    except Exception as exc:
                        chunk_failed = True
                        failure = failure or (str(exc)[:300] or type(exc).__name__)
                        for key in usage_total:usage_total[key]+=getattr(exc,'known_model_usage',{}).get(key,0)
                        continue
                    chunk_failed = chunk_failed or not (isinstance(repaired, dict)
                        and type(repaired.get('accepted')) is bool and SemanticResponseCache.reusable(repaired, 'typo-fields'))
                    usage_total["input_tokens"] += repaired_usage["input_tokens"]
                    usage_total["output_tokens"] += repaired_usage["output_tokens"]
                    if not isinstance(repaired, dict) or repaired.get("accepted") is not True:
                        continue
                    replacement = _single_cjk_replacement(
                        str(repaired.get("original") or "").strip(),
                        str(repaired.get("corrected") or "").strip(),
                    )
                    repaired_reason = str(repaired.get("reason") or "")
                if not replacement:
                    continue
                original, suggestion = replacement
                if original not in context:
                    continue
                surface_normalize = lambda value: re.sub(r"[^\w\u3400-\u9fff]", "", value.casefold())
                if surface_normalize(original) == surface_normalize(suggestion):
                    continue
                # English-looking identifiers and mathematical symbols are common in papers.
                # They are not spelling candidates even when the model proposes a plausible replacement.
                if _looks_like_code_or_math(original) or _looks_like_code_or_math(suggestion):
                    continue
                # Ground the changed character via the full proposed word.
                # A reduced character may also appear in an unrelated word.
                surface = raw_original if repaired_reason is None else original
                difference = next((i for i, pair in enumerate(zip(raw_original, raw_suggestion))
                                   if pair[0] != pair[1]), 0) if repaired_reason is None else 0
                offsets = [offset + difference for offset in _exact_occurrences(context, surface)]
                match_starts = sorted({position + offset
                                       for position in quote_starts
                                       for offset in offsets
                                       if owned_start <= position + offset < owned_end})
                if recovered:
                    owned = row['_recovery_owned_span']
                    match_starts = [start for start in match_starts if owned[0] <= start < owned[1]] or match_starts
                ambiguous = len(match_starts) > 1
                match_starts = [start for start in match_starts
                                if not _looks_like_code_context(model_text, start, start + len(original))]
                spans = [(start, original, suggestion) for start in match_starts]
                if ambiguous:
                    spans = [span for span in spans if span not in reviewed_chunk_spans]
                    if ambiguous_review_count + len(spans) > _TYPO_AMBIGUOUS_REVIEW_LIMIT:
                        bypassed_ambiguous_spans.update(spans)
                        continue
                    ambiguous_review_count += len(spans)
                for span_key in spans:
                    match_start = span_key[0]
                    match_end = match_start + len(original)
                    if span_key in seen_chunk_spans:
                        continue
                    locally_grounded, target_offset = _typo_occurrence_context(model_text, match_start, match_end)
                    reason = repaired_reason or str(row.get("reason") or "")
                    if not typo_reason_matches_replacement(reason, locally_grounded, target_offset, suggestion):
                        continue
                    printed_author, revised_author = cited_author_evidence(
                        locally_grounded, target_offset, suggestion, bibliography)
                    if printed_author or (requires_author_evidence(reason) and not revised_author):
                        continue
                    term_examples, unsupported_term_change = disputed_term_evidence(
                        reason, locally_grounded, target_offset, suggestion, manuscript, titles)
                    if unsupported_term_change:
                        continue
                    # The verifier can accept or reject only this candidate at
                    # this source location and never invent a new correction.
                    try:
                        verification, verification_usage = _request_typo_json([{
                            "role": "user",
                            "content": typo_verification_prompt(
                                original=original, corrected=suggestion, context=locally_grounded,
                                target_offset=target_offset, author_evidence=revised_author, term_evidence=term_examples,
                            ),
                        }], response_contract='typo-review')
                    except Exception as exc:
                        chunk_failed = True
                        failure = failure or (str(exc)[:300] or type(exc).__name__)
                        for key in usage_total:usage_total[key]+=getattr(exc,'known_model_usage',{}).get(key,0)
                        continue
                    usage_total["input_tokens"] += verification_usage["input_tokens"]
                    usage_total["output_tokens"] += verification_usage["output_tokens"]
                    if not SemanticResponseCache.reusable(verification, 'typo-review'):
                        chunk_failed = True
                        continue
                    reviewed_chunk_spans.add(span_key)
                    if verification.get("accepted") is not True:
                        continue
                    verified_reason = verification["reason"]
                    if (not typo_reason_matches_replacement(verified_reason, locally_grounded, target_offset, suggestion)
                            or (requires_author_evidence(verified_reason) and not revised_author)
                            or disputed_term_evidence(
                                verified_reason, locally_grounded, target_offset, suggestion, manuscript, titles)[1]):
                        continue
                    seen_chunk_spans.add(span_key)
                    if ambiguous:
                        reason = verification['reason']
                    source_start = match_start - owned_start
                    source_end = match_end - owned_start
                    matched_segments = [item for item in chunk.get("segments", [])
                                        if item.get("end", 0) > source_start and item.get("start", 0) < source_end]
                    pages = [item.get("page") for item in matched_segments if item.get("page")]
                    rects = []
                    character_rects = []
                    for item in matched_segments:
                        bbox = item.get("bbox")
                        if bbox and len(bbox) == 4 and item.get("page"):
                            x1, y1, x2, y2 = [float(value) for value in bbox]
                            line_rect = {"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                                         "width": float(item.get("page_width") or 0),
                                         "height": float(item.get("page_height") or 0),
                                         "page_number": item["page"]}
                            rects.append(line_rect)
                            glyph_box = _typo_glyph_box(item, source_start, original)
                            if glyph_box:
                                character_rects.append({**line_rect, **dict(zip(("x1", "y1", "x2", "y2"), glyph_box))})
                    location = None
                    if pages and rects:
                        x1 = min(rect["x1"] for rect in rects); y1 = min(rect["y1"] for rect in rects)
                        x2 = max(rect["x2"] for rect in rects); y2 = max(rect["y2"] for rect in rects)
                        first_rect = rects[0]
                        bounding = {"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                                    "width": first_rect["width"], "height": first_rect["height"],
                                    "page_number": pages[0]}
                        location = {"type": "pdf_bbox", "page_number": pages[0], "bounding_rect": bounding, "rects": rects, "text_excerpt": original[:120]}
                        if character_rects:
                            location["character_rects"] = character_rects
                    elif pages:
                        location = {"type": "pdf_page", "page_number": pages[0], "text_excerpt": original[:120]}
                    # Use the concrete source rectangles where available.  A text
                    # key alone is insufficient: the same legitimate correction
                    # may occur at distinct places in a paper.
                    rect_key = tuple((rect["page_number"], round(rect["x1"], 1),
                                      round(rect["y1"], 1), round(rect["x2"], 1),
                                      round(rect["y2"], 1)) for rect in (character_rects or rects))
                    finding_key = (surface_normalize(original),
                                   surface_normalize(suggestion), rect_key or
                                   (pages[0] if pages else None, source_start),
                                   (index, source_start) if ambiguous else None)
                    if finding_key in seen_findings:
                        continue
                    seen_findings.add(finding_key)
                    findings.append({
                        "finding_id": f"{TYPO_RULE}_{len(findings) + 1}", "rule_id": TYPO_RULE,
                        "message": f"疑似错别字：{original[:120]}",
                        "suggestion": suggestion,
                        "location": location,
                        "anchors": ([{"anchor_id": f"typo-{len(findings) + 1}",
                                       "role": "source_span", "label": "疑似错别字",
                                       "description": original, "location": location}]
                                     if location else []),
                        "evidence": [{"id": f"typo-chunk-{index + 1}", "kind": "source_span",
                                      "provider": "repo-paper-model", "quote": (locally_grounded if ambiguous else context)[:120]}],
                        "reason": reason[:300],
                    })
            ambiguity_limited = bool(bypassed_ambiguous_spans - reviewed_chunk_spans)
            coverage_limited = coverage_limited or ambiguity_limited
            if chunk_failed or ambiguity_limited:
                failed_chunks.append(index)
                if chunk_failed:
                    failure=failure or '错别字分块返回结果不完整。'
            else:
                completed_chunks += 1
                if on_chunk_complete:on_chunk_complete({'chunk_index': index, 'completed_chunks': completed_chunks,
                                   'total_chunks': len(chunks)})
    return {"rule_run_id": f"run_{TYPO_RULE}", "rule_id": TYPO_RULE, "severity": "warning",
            "params": {"chunk_count": len(chunks), "chunk_size": 1200,
                       'completed_chunk_count':completed_chunks,'failed_chunk_indices':failed_chunks,
                       'timeout_split_chunk_indices':split_chunks,
                       **({'output_split_chunk_indices':output_split_chunks} if output_split_chunks else {}),
                       **({'native_text_scope':scope} if scope is not None else {}),
                       **({'incomplete_coverage': {'stage': 'typo-highlight',
                                                   'completed': completed_chunks, 'total': len(chunks)}}
                          if coverage_limited else {}),
                       **({"technical_failure": failure} if failure else {})},
            "execution_status": "error" if failure else "completed", "evidence_mode": "derived",
            "outcome": "inconclusive" if failure or coverage_limited else ("issues_found" if findings else "passed"),
            "message": (f"错别字分块检测未完成：{public_failure_message(failure)}" if failure else
                        '部分错别字候选的重复引文未完成逐处核实，已保留确认结果。' if coverage_limited else None),
            "findings": findings, "model_usage": usage_total}

def run_numeric_consistency_rule(ir: dict[str, Any], run_id=None) -> dict[str, Any]:
    from numeric_consistency import run_numeric
    from numeric_run_trace import NumericRunTrace
    from numeric_navigation import attach_navigation
    # Navigation adds a root key. Sibling rule workers must keep their shared
    # source dictionary stable while the native typo scope deep-copies it.
    ir = dict(ir)
    source = next((a.get('path') for a in ir.get('source_artifacts', []) if a.get('kind') == 'pdf'), None)
    if source and Path(source).is_file():
        attach_navigation(source, ir)
    trace = NumericRunTrace(ir, task_id=run_id)
    def request(messages, *, compact=False):
        transport = partial(request_json, _compact=True) if compact else request_json
        return trace.call(transport, messages)

    result = run_numeric(ir, extract_bilingual_facts(ir), request, trace=trace)
    return trace.finish(result)

def _has_cjk(value: Any) -> bool:
    return any("\u3400" <= char <= "\u9fff" for char in str(value or ""))


def _looks_like_code_or_math(value: Any) -> bool:
    """Reject identifiers/symbols before turning an LLM guess into a finding."""
    text = str(value or "").strip()
    if not text:
        return True
    # Non-ASCII characters outside CJK/whitespace are normally math glyphs or
    # styled variables in extracted PDF text (𝑓, 𝑟, subscripts, etc.).
    if any(ord(ch) > 127 and not ("\u3400" <= ch <= "\u9fff") and not ch.isspace()
               for ch in text):
        return True
    if any(ch.isdigit() for ch in text) or re.search(r"[_\/$=<>\[\]{}()^~|]", text):
        return True
    if re.search(r"[a-z][A-Z]|[A-Z][a-z].*[A-Z]", text):
        return True
    if text.isascii() and text.isalpha():
        if len(text) == 1 or (text.isupper() and len(text) <= 16):
            return True
    return False


def _looks_like_code_context(text: str, start: int, end: int) -> bool:
    """Ignore a candidate only when *itself* occurs in code-like syntax.

    A former 200-character window rejected ordinary Chinese prose whenever an
    unrelated identifier appeared later in the same technical paragraph (for
    example ``FPGA`` or ``PU3`` near ``布署``).  That was a false-negative
    filter, not protection against a code token.  Code syntax must therefore be
    local to the candidate.
    """
    window = text[max(0, start - 12):min(len(text), end + 12)]
    patterns = (
        r"\x60",
        r"\b(?:def|class|return|import|from|if|else|for|while|try|except)\b",
        r"[A-Za-z_]\w*\s*(?:\(|=|::)",
    )
    return any(re.search(pattern, window, flags=re.IGNORECASE) for pattern in patterns)


def _location(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    page = value.get("page_number")
    if not isinstance(page, int) or page < 1:
        return None
    return {"type": "pdf_page", "page_number": page,
            "text_excerpt": str(value.get("text_excerpt") or "")[:500]}


def _anchors_and_evidence(facts: dict[str, Any], kind: str, ir=None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    locations = facts.get("locations") or {}
    labels = (("chinese_abstract", "中文摘要"), ("english_abstract", "英文摘要")) if kind == "abstract" else (("chinese_keywords", "中文关键词"), ("english_keywords", "英文关键词"))
    anchors = []
    evidence = []
    source = next((a.get('path') for a in (ir or {}).get('source_artifacts', [])
                   if a.get('kind') == 'pdf'), None)
    with evidence_document(source) as doc:
        for index, (key, label) in enumerate(labels, 1):
            loc = _location(locations.get(key))
            if not loc:
                continue
            value = facts.get(key)
            quote = str(value.get("text") if isinstance(value, dict) else value or "").strip()
            if doc and quote:
                loc = quote_location(doc, loc['page_number'], quote,
                                     page_count=1 if kind == 'keywords' else 3) or loc
            anchors.append({"anchor_id": f"{kind}-{index}", "role": "source_span",
                            "label": label, "description": label, "location": loc})
            evidence.append({"id": f"{kind}-{index}", "kind": "source_span",
                             "provider": "repo-paper-model", "quote": quote[:2000]})
    return anchors, evidence


def _chinese_summary(value: Any, abstract: bool) -> str:
    text = str(value or "").strip()
    if _has_cjk(text):
        return text
    return ("中英文摘要在研究对象、方法、数据、主要结果或结论中的至少一项存在语义不一致，请结合两侧原文核对。"
            if abstract else
            "中英文关键词存在语义不对应，请结合两侧关键词原文逐项核对。")


def _abstract_issue_anchors(ir, facts, row):
    """Locate only quoted, existing text; a missing translation has no bbox."""
    anchors, evidence = [], []
    source = next((a.get('path') for a in ir.get('source_artifacts', [])
                   if a.get('kind') == 'pdf'), None)
    with evidence_document(source) as doc:
        for field, label in (("chinese_claim", "中文摘要原句"),
                             ("english_claim", "英文摘要原句")):
            quote = str(row.get(field) or '').strip()
            key = field.replace('_claim', '_abstract')
            full = str(facts.get(key) or '')
            if not quote or _compact_claim(quote) not in _compact_claim(full):
                continue
            loc = _location((facts.get('locations') or {}).get(key))
            if not loc:
                continue
            loc['text_excerpt'] = quote
            if doc:
                # The supplied page is the abstract start; the claim can occur
                # on its following pages, including reinserted text fragments.
                loc = quote_location(doc, loc['page_number'], quote) or loc
            anchors.append(dict(anchor_id=field, role='source_span', label=label,
                                description=label, location=loc))
            evidence.append(dict(id=field, kind='source_span',
                                 provider='repo-paper-model', quote=quote))
    return anchors, evidence


def _abstract_effect_focus(sentence, direction):
    if direction == 'from_chinese':
        effect = re.search(r'(?:可能|从而|进而|导致)[^，。；;]{2,90}(?=[，。；;]|$)', sentence)
        separator = r'并且|同时|并(?!行|发|联|集|置)|且'
    else:
        effect = re.search(r'\b(?:may|might|can lead to|thereby|resulting in)\s+[^.;]{3,240}(?=[.;]|$)', sentence, re.I)
        separator = r'\s+\b(?:and|while)\b\s+'
    if not effect:
        return {}
    phrases = [piece.strip(' ,，') for piece in re.split(separator, effect.group(), flags=re.I)]
    if len(phrases) < 2 or any(len(piece) < 2 for piece in phrases) or len(set(phrases)) != len(phrases):
        return {}
    return {'focus': effect.group(), 'focus_facts': phrases}


def _alignment_candidates(alignment, chinese, english, *, grounded_pairs=()):
    if not isinstance(alignment, dict):
        raise ValueError('abstract alignment must be an object')
    candidates = []
    for name, sources, targets in (('from_chinese', chinese, english), ('from_english', english, chinese)):
        rows = alignment.get(name)
        if not isinstance(rows, list):
            raise ValueError('abstract alignment missing direction: ' + name + '; keys=' + ','.join(alignment))
        ids = []
        for row in rows:
            if not isinstance(row, dict) or type(row.get('source_id')) is not int:
                raise ValueError('invalid abstract alignment source')
            sid, status, tids = row['source_id'], row.get('status'), row.get('target_ids')
            if tids is None and status in {'partial','missing'}:
                tids = []
                row = {**row, 'target_ids': []}
            if not 1 <= sid <= len(sources) or status not in {'matched','partial','missing','conflict'}:
                raise ValueError('invalid abstract alignment status or source')
            if not isinstance(tids, list) or any(type(i) is not int or not 1 <= i <= len(targets) for i in tids):
                raise ValueError('invalid abstract alignment target: ' + repr(row)[:200])
            if status in {'matched','conflict'} and not tids:
                raise ValueError('abstract alignment requires target')
            ids.append(sid)
            if status != 'matched':
                candidates.append({'candidate_id': f'{name}:{sid}', 'direction': name,
                                   'source_id': sid, 'target_ids': tids, 'status': status,
                                   'source_sentence': sources[sid-1],
                                   'target_sentences': [targets[i-1] for i in tids],
                                   **_abstract_effect_focus(sources[sid-1], name)})
        if sorted(ids) != list(range(1, len(sources)+1)):
            raise ValueError('abstract alignment has missing or duplicate sentence records: ' + name)
    # A legal sentence number does not necessarily identify its translation.
    # If following a matched edge back leads only to sources aligned elsewhere,
    # the directions disagree; do not trust the initial match without evidence.
    for direction, reverse, sources, targets in (
        ('from_chinese', 'from_english', chinese, english),
        ('from_english', 'from_chinese', english, chinese),
    ):
        forward = {row['source_id']: row for row in alignment[direction]}
        backward = {row['source_id']: row for row in alignment[reverse]}
        for sid, row in forward.items():
            if row['status'] != 'matched':
                continue
            tids = row['target_ids']
            displaced = all(
                backward[tid]['status'] == 'matched' and sid not in backward[tid]['target_ids']
                and all(forward[other]['status'] == 'matched' and tid not in forward[other]['target_ids']
                        for other in backward[tid]['target_ids'])
                for tid in tids)
            sentence = sources[sid - 1]
            # A matching high-level constraint can still omit one of its
            # qualified effects. Isolate the asserted consequence for review.
            focus = _abstract_effect_focus(sentence, direction)
            if (displaced and (direction, sid) not in grounded_pairs) or focus:
                candidates.append(dict(candidate_id=f'{direction}:{sid}', direction=direction,
                    source_id=sid, target_ids=tids, status='requires_review',
                    source_sentence=sentence, target_sentences=[targets[i-1] for i in tids],
                    **focus))
    return candidates


def _alignment_repair_diagnostics(alignment, chinese, english, initial_error):
    """Collect both directions without changing any mapping; bound private feedback."""
    errors = []
    directions = (('from_chinese', chinese, english), ('from_english', english, chinese))
    if not isinstance(alignment, dict):
        errors.append({'scope': 'root', 'issues': ['alignment_must_be_object']})
    else:
        for name, sources, targets in directions:
            records = alignment.get(name)
            if not isinstance(records, list):
                errors.append({'direction': name, 'issues': ['direction_must_be_array']})
                continue
            counts = {}
            for index, row in enumerate(records, 1):
                if not isinstance(row, dict):
                    errors.append({'direction': name, 'row': index, 'issues': ['row_must_be_object']})
                    continue
                issues = []
                sid, status, tids = row.get('source_id'), row.get('status'), row.get('target_ids')
                if type(sid) is not int:
                    issues.append('source_id_must_be_integer')
                elif not 1 <= sid <= len(sources):
                    issues.append('source_id_out_of_range')
                else:
                    counts[sid] = counts.get(sid, 0) + 1
                if status not in ('matched', 'partial', 'missing', 'conflict'):
                    issues.append('invalid_status')
                if tids is None and status in ('partial', 'missing'):
                    tids = []
                if not isinstance(tids, list):
                    issues.append('target_ids_must_be_array')
                elif any(type(i) is not int or not 1 <= i <= len(targets) for i in tids):
                    issues.append('target_id_out_of_range_or_noninteger')
                if status in ('matched', 'conflict') and not tids:
                    issues.append('status_requires_target')
                if issues:
                    errors.append({'direction': name, 'row': index, 'issues': issues})
            missing = [i for i in range(1, len(sources) + 1) if i not in counts]
            duplicate = [i for i, count in counts.items() if count > 1]
            if missing or duplicate:
                errors.append({'direction': name, 'scope': 'source_coverage',
                    'missing_source_ids': missing[:80], 'missing_count': len(missing),
                    'duplicate_source_ids': duplicate[:80], 'duplicate_count': len(duplicate)})
    feedback = {
        'task': '仅修复上一个双语alignment的结构或索引错误；必须依据原始两侧全文重新核对对应关系。',
        'initial_error': str(initial_error)[:300], 'index_base': 1,
        'directions': {name: {'source_id_range': [1, len(sources)], 'target_id_range': [1, len(targets)]}
                       for name, sources, targets in directions},
        'requirements': ['必须同时输出from_chinese与from_english；每侧真实source编号恰好各出现一次，不得丢弃原有效source。',
                         '每条仅含source_id、target_ids、status；status仍为matched|partial|missing|conflict。',
                         'matched与conflict必须有合法target；partial或missing可无target，但必须由原文事实支持。',
                         '不得直接截断或删除越界target、置空映射或改成missing以规避校验；只能依据原始全文重新判断。',
                         '仅返回完整修正JSON，不要解释。诊断未列尽时仍须检查原JSON的全部记录。'],
        'total_errors': len(errors), 'omitted_errors': len(errors), 'errors': [],
    }
    for error in errors:
        feedback['errors'].append(error)
        feedback['omitted_errors'] = len(errors) - len(feedback['errors'])
        if len(json.dumps(feedback, ensure_ascii=True, separators=(',', ':')).encode('utf-8')) > 6144:
            feedback['errors'].pop()
            feedback['omitted_errors'] = len(errors) - len(feedback['errors'])
            break
    return feedback


def _alignment_audit_error(error, audit, usage):
    if audit:
        error.alignment_repair = dict(audit)
    previous = getattr(error, 'known_model_usage', {})
    error.known_model_usage = {key: max(value, previous.get(key, 0)) for key, value in usage.items()}
    return error


def _alignment_target_repair_rows(alignment, chinese, english):
    """Narrow an index-only failure without repairing source coverage in code."""
    if not isinstance(alignment, dict):
        return None
    repair_rows = []
    for name, sources, targets in (('from_chinese', chinese, english), ('from_english', english, chinese)):
        rows = alignment.get(name)
        if not isinstance(rows, list):
            return None
        seen = []
        for row in rows:
            if not isinstance(row, dict):
                return None
            sid, status, tids = row.get('source_id'), row.get('status'), row.get('target_ids')
            if type(sid) is not int or not 1 <= sid <= len(sources):
                return None
            if not isinstance(status, str) or status not in {'matched', 'partial', 'missing', 'conflict'}:
                return None
            seen.append(sid)
            if tids is None and status in {'partial', 'missing'}:
                tids = []
            if not isinstance(tids, list) or (not tids and status in {'matched', 'conflict'}):
                return None
            if any(type(i) is not int or not 1 <= i <= len(targets) for i in tids):
                repair_rows.append({'direction': name, 'source_id': sid})
        if sorted(seen) != list(range(1, len(sources) + 1)):
            return None
    return repair_rows or None


def _abstract_quote_key(value):
    # Quotes can omit a native line break while retaining a literal hyphen,
    # including after a digit or a non-ASCII letter in a scientific term.
    value = re.sub(r'(?<=\w)-[ \t]*\r?\n[ \t]*(?=\w)', '-', value)
    # CJK PDF layout whitespace carries no word-boundary meaning. Latin and
    # numeric boundaries must survive: "not able" must not match "notable".
    collapsed = ' '.join(value.split())
    return re.sub(r'(?<=[\u3400-\u9fff，。！？；：、])\s+|\s+(?=[\u3400-\u9fff，。！？；：、])', '', collapsed)


def _grounded_abstract_quote(quote, sentences, wrap_aliases):
    key = _abstract_quote_key(quote)
    if not key:
        return False
    if key in _abstract_quote_key(' '.join(sentences)):
        return True
    if not wrap_aliases or _PDF_WRAP in key or any(_PDF_WRAP in sentence for sentence in sentences):
        return False
    marked = _abstract_quote_key(' '.join(wrap_aliases.get(sentence, sentence) for sentence in sentences))
    if _PDF_WRAP not in marked or len(key) > len(marked):
        return False
    # A quote may preserve one line-final hyphen and join the next one.
    # Only the marked original positions accept this choice.
    pattern = []
    for index, char in enumerate(key):
        if index and key[index-1].isascii() and key[index-1].isalpha() and 'a' <= char <= 'z':
            pattern.append(_PDF_WRAP + '?')
        pattern.append(f'[-{_PDF_WRAP}]' if char == '-' else re.escape(char))
    return re.search(''.join(pattern), marked) is not None


def _expanded_abstract_quote(quote, sentence):
    """Locate an abbreviated parenthesis only when the surrounding quote is unique."""
    short = r'[（(]([A-Z][A-Za-z0-9-]{1,12})[）)]'
    if not isinstance(quote, str) or len(re.sub(short, '', quote).strip()) < 2:
        return None
    forms = {}
    for match in re.finditer(r'[（(]([A-Za-z][A-Za-z \t\n-]{3,120})[,，]\s*([A-Z][A-Za-z0-9-]{1,12})[）)]', sentence):
        words = match[1].split()
        if len(words) >= 2 and all(w[0].isupper() or w in {'of','for','and','to','with','in','the','a','by','on'} for w in words):
            forms.setdefault(match[2], set()).add(match[0])
    def replace(match):
        options = forms.get(match[1], set())
        return next(iter(options)) if len(options) == 1 else match[0]
    restored = re.sub(short, replace, quote)
    if restored != quote and _abstract_quote_key(sentence).count(_abstract_quote_key(restored)) == 1:
        return restored
    return None


def _grounded_alignment_target_repair(response, alignment, repair_rows, chinese, english):
    """Resolve closed source-owned keys or complete quotes; never clamp an ID."""
    import copy
    requested = {(row['direction'], row['source_id']) for row in repair_rows}
    if isinstance(response, dict) and 'repairs' not in response:
        # A complete legacy response is still acceptable if independently valid
        # and no already-valid record has been rewritten in this narrow repair.
        _alignment_candidates(response, chinese, english)
        for direction in ('from_chinese', 'from_english'):
            by_id = {row['source_id']: row for row in response[direction]}
            for row in alignment[direction]:
                if (direction, row['source_id']) not in requested and by_id[row['source_id']] != row:
                    raise ValueError('abstract target quote repair changed an unaffected source')
        return response
    repairs = response.get('repairs') if isinstance(response, dict) else None
    if not isinstance(repairs, list):
        raise ValueError('abstract target quote repair requires records')
    result, seen = copy.deepcopy(alignment), set()
    for row in repairs:
        if not isinstance(row, dict):
            raise ValueError('invalid abstract target quote repair record')
        direction, sid = row.get('direction'), row.get('source_id')
        if not isinstance(direction, str) or type(sid) is not int:
            raise ValueError('invalid abstract target quote repair source')
        key = (direction, sid)
        if key not in requested or key in seen:
            raise ValueError('unexpected or duplicate abstract target quote repair source')
        seen.add(key)
        status = row.get('status')
        if not isinstance(status, str) or status not in {'matched', 'partial', 'missing', 'conflict'}:
            raise ValueError('invalid abstract target quote repair status')
        use_keys = 'target_keys' in row
        if use_keys and 'target_quotes' in row:
            raise ValueError('ambiguous abstract target key and quote repair')
        references = row.get('target_keys' if use_keys else 'target_quotes')
        if not isinstance(references, list) or (not references and status in {'matched', 'conflict'}):
            raise ValueError('abstract target key repair requires actual keys' if use_keys
                             else 'abstract target quote repair requires actual target quotes')
        targets = english if direction == 'from_chinese' else chinese
        ids = []
        if use_keys:
            known = {key: i for i, key in enumerate(_alignment_sentence_keys(
                targets, 'en' if direction == 'from_chinese' else 'zh'), 1)}
            for key in references:
                if not isinstance(key, str) or key not in known:
                    raise ValueError('abstract target key is not an existing target sentence')
                if known[key] not in ids:
                    ids.append(known[key])
        else:
            for quote in references:
                if not isinstance(quote, str) or not quote.strip():
                    raise ValueError('invalid abstract target quote')
                matches = [i for i, sentence in enumerate(targets, 1)
                           if _abstract_quote_key(sentence) == _abstract_quote_key(quote)]
                if not matches:
                    raise ValueError('abstract target quote is not an existing complete sentence')
                ids.extend(i for i in matches if i not in ids)
        index = next(i for i, old in enumerate(result[direction]) if old['source_id'] == sid)
        result[direction][index] = {**result[direction][index], 'status': status, 'target_ids': ids}
    if seen != requested:
        raise ValueError('abstract target quote repair omitted a source')
    return result


def _alignment_full_context_review(alignment, chinese, english):
    """Route unresolved metadata to real semantic checks, never to a match."""
    import copy
    result, unresolved = {}, []
    for direction, sources, targets in (('from_chinese', chinese, english), ('from_english', english, chinese)):
        rows = alignment.get(direction) if isinstance(alignment, dict) else None
        grouped = {}
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and type(row.get('source_id')) is int:
                grouped.setdefault(row['source_id'], []).append(row)
        result[direction] = []
        for sid in range(1, len(sources) + 1):
            options = grouped.get(sid, [])
            row = copy.deepcopy(options[0]) if len(options) == 1 else {}
            status, tids = row.get('status'), row.get('target_ids')
            if tids is None and status in ('partial', 'missing'):
                tids = []
                row['target_ids'] = tids
            valid = (isinstance(status, str) and status in {'matched','partial','missing','conflict'}
                     and isinstance(tids, list)
                     and all(type(i) is int and 1 <= i <= len(targets) for i in tids)
                     and (bool(tids) or status in {'partial','missing'}))
            if not valid:
                # These are provisional review candidates, not assertions that
                # the source is missing or matched. The following model call
                # must actually check this real source against the full target.
                row = dict(source_id=sid, target_ids=list(range(1,len(targets)+1)),
                           status='partial', needs_semantic_review=True)
                unresolved.append(f'{direction}:{sid}')
            result[direction].append(row)
    return result, unresolved


class _AbstractResponseError(ValueError):
    """The model response was received but could not be decoded."""


def _request_abstract_json(messages, usage, **request_options):
    """Count billed responses even when decoding or transport ultimately fails."""
    try:
        answer, used = retry_transient_operation(lambda: request_json(messages, **request_options))
    except Exception as error:
        known = getattr(error, 'known_model_usage', None)
        for key, value in (known or {}).items():
            usage[key] = usage.get(key, 0) + value
        if (isinstance(error, (json.JSONDecodeError, UnicodeDecodeError))
                or isinstance(error, ValueError) and known is not None):
            malformed = _AbstractResponseError(str(error))
            malformed.known_model_usage = dict(usage)
            raise malformed from error
        error.known_model_usage = dict(usage)
        raise
    for key, value in used.items():
        usage[key] = usage.get(key, 0) + value
    return answer


def _abstract_fact_problem(check, source, wrap_aliases):
    if not isinstance(check, dict):
        return 'invalid abstract fact check'
    quote = check.get('source_quote')
    if not isinstance(quote, str) or not (_grounded_abstract_quote(quote, [source], wrap_aliases)
            or _expanded_abstract_quote(quote, source)):
        return 'abstract fact check has invalid source evidence'
    if check.get('relation') not in ('covered', 'contradiction', 'missing', 'uncertain', 'partial', 'partial_omission'):
        return 'invalid abstract fact relation'
    if check.get('relation') == 'missing' and check.get('target_quote'):
        return 'missing abstract fact cannot have target evidence'
    return None


def _merge_owned_abstract_checks(existing, recovered, source, targets, wrap_aliases):
    """Keep independent facts by their original literal scope and relation."""
    merged = {}
    for check in [*existing, *recovered]:
        quote = check['source_quote']
        exact = quote if _grounded_abstract_quote(quote, [source], wrap_aliases) else _expanded_abstract_quote(quote, source)
        literal = _abstract_quote_key(exact).strip(' .。!?！？；;，,')
        # A source span can carry disagreeing or distinct checked relations.
        key = literal, check['relation']
        previous = merged.get(key)
        if previous is None or (
                isinstance(check.get('target_quote'), str)
                and _grounded_abstract_quote(check['target_quote'], targets, wrap_aliases)
                and (not isinstance(previous.get('target_quote'), str)
                     or not _grounded_abstract_quote(previous['target_quote'], targets, wrap_aliases))):
            merged[key] = check
    return list(merged.values())


def _abstract_review_problem(row, candidate, wrap_aliases, *, owned):
    if not isinstance(row, dict) or row.get('verdict') not in (
            'equivalent', 'detail_difference', 'uncertain', 'core_omission', 'partial_omission', 'contradiction'):
        return 'invalid abstract review verdict'
    verdict = row['verdict']
    checks = row.get('fact_checks')
    if checks is None and verdict != 'uncertain' and (owned or verdict in ('equivalent', 'detail_difference')):
        return 'abstract equivalence or recovered review requires fact-level coverage evidence'
    if checks is None:
        return None
    if not isinstance(checks, list) or not checks:
        return 'invalid abstract fact coverage'
    return next((problem for check in checks
                 if (problem := _abstract_fact_problem(check, candidate['source_sentence'], wrap_aliases))), None)


def _recover_abstract_reviews(review, candidates, terminology, chinese, english, unresolved_scope, usage,
                              wrap_aliases=None, batch_error=None):
    """Keep valid batch answers; verify missing jobs individually with owned IDs."""
    rows = review.get('reviews') if isinstance(review, dict) else None
    expected = {c['candidate_id'] for c in candidates}
    grouped = {}
    for row in rows if isinstance(rows, list) else []:
        cid = row.get('candidate_id') if isinstance(row, dict) else None
        if isinstance(cid,str) and cid in expected:
            grouped.setdefault(cid, []).append(row)
    accepted = {}
    recovery = dict(status='started',attempts=0,initial_record_count=len(rows) if isinstance(rows,list) else 0,
                    recovered_candidate_ids=[],failed_candidate_ids=[],unresolved_mixed_candidate_ids=[],raw_responses=[])
    for candidate in candidates:
        cid = candidate['candidate_id']
        from_chinese = candidate['direction'] == 'from_chinese'
        targets = english if from_chinese else chinese
        entries = grouped.get(cid, [])
        problem = 'missing or duplicate abstract review'
        mixed_row = None
        bound_checks = []
        if len(entries) == 1:
            row = entries[0]
            problem = _abstract_review_problem(row, candidate, wrap_aliases, owned=cid in unresolved_scope)
            tids = row.get('target_ids', candidate['target_ids'])
            if cid not in unresolved_scope and (not isinstance(tids, list)
                    or any(type(i) is not int or not 1 <= i <= len(targets) for i in tids)):
                problem = 'invalid reviewed abstract target'
            if not problem:
                accepted[cid] = row
                continue
            if problem in ('invalid abstract fact check', 'abstract fact check has invalid source evidence',
                           'invalid abstract fact relation', 'missing abstract fact cannot have target evidence'):
                bound_checks = [check for check in row['fact_checks'] if not
                                _abstract_fact_problem(check, candidate['source_sentence'], wrap_aliases)]
                if bound_checks:
                    mixed_row = row
        initial_problem = problem if len(entries) == 1 else None
        scope = {**candidate, 'source_language': 'chinese' if from_chinese else 'english',
                 'target_language': 'english' if from_chinese else 'chinese',
                 'target_ids': list(range(1, len(targets) + 1)), 'target_sentences': targets}
        # Keep one program-owned source sentence and every opposite sentence in
        # the retry. Quoting source and target in reverse cannot verify the task.
        prompt = (
            '本请求只核验下面这一条实际源句，对照完整目标摘要逐项检查事实。'
            'source_sentence 是唯一源句，source_quote 必须逐字摘自该字段并使用 source_language。'
            'target_sentences 是完整译文侧，target_quote 必须逐字摘自这些原句并使用 target_language。'
            '逐项核对同一对象、具体方法、条件、数值、度量和结论，允许一句拆成多句。'
            '同一事实的同义改写标covered，全文确无对应事实标missing且target_quote为空。'
            'contradiction须有两侧不兼容的原句；无法确认标uncertain。分别处理每项focus_facts。'
            '只有实际表达相同事实才算覆盖；术语依据只解释命名，不能补充摘要缺失信息。'
            '只返回一个JSON对象，不要reviews数组、candidate_id或target_ids。'
            '{"verdict":"equivalent|detail_difference|uncertain|core_omission|partial_omission|contradiction",'
            '"missing_in":"chinese|english|null","source_fact":"源事实","target_fact":"译文事实或空串",'
            '"fact_checks":[{"source_quote":"唯一源句中的逐字摘录",'
            '"relation":"covered|missing|contradiction|uncertain","target_quote":"译文侧原句摘录或空串"}],'
            '"reason":"中文依据"}。' + terminology)
        if mixed_row is not None:
            prompt += ('上轮有事实未能绑定到当前源句。请完整重核这一句的各项事实，'
                       '仅摘录当前源句中连续出现的文字，保留必要的限定词。')
        # A transport outage already used its retry budget on this batch. A
        # malformed answer, on the other hand, can be reduced to one real job.
        if batch_error and not isinstance(batch_error, _AbstractResponseError):
            problem = type(batch_error).__name__
        else:
            for attempt in range(2):
                correction = ('\n上次单项复核无效，请按约定重新输出并逐字引用原句。校验错误：' + problem
                              if attempt else '')
                packet = prompt + correction + '\n候选：\n' + json.dumps([scope], ensure_ascii=True)
                recovery['attempts'] += 1
                try:
                    answer = _request_abstract_json([{'role': 'user', 'content': packet}], usage)
                except Exception as error:
                    problem = type(error).__name__
                    if isinstance(error, _AbstractResponseError):
                        continue
                    if is_transient_failure(error) or isinstance(error, TimeoutError):
                        break
                    raise
                recovery['raw_responses'].append(dict(candidate_id=cid, response=answer))
                if isinstance(answer, dict) and 'reviews' in answer:
                    entries = answer['reviews']
                    answer = entries[0] if isinstance(entries, list) and len(entries) == 1 else None
                problem = _abstract_review_problem(answer, candidate, wrap_aliases, owned=True)
                if not problem and mixed_row is not None:
                    if answer['verdict'] == 'uncertain':
                        problem = 'mixed abstract fact review remained uncertain'
                    else:
                        checks = _merge_owned_abstract_checks(bound_checks, answer['fact_checks'],
                            candidate['source_sentence'], targets, wrap_aliases)
                        answer = {**answer, 'fact_checks': checks}
                if not problem:
                    accepted[cid] = {**answer, 'candidate_id': cid,
                                     'target_ids': [] if answer['verdict']=='core_omission' and not bound_checks
                                     else scope['target_ids']}
                    recovery['recovered_candidate_ids'].append(cid)
                    break
        if cid not in accepted:
            if mixed_row is not None:
                # Reviewable siblings still reach the usual fact validator.
                # The original unbound facts retain their diagnostics.
                recovery['unresolved_mixed_candidate_ids'].append(cid)
                accepted[cid] = mixed_row
            else:
                recovery['failed_candidate_ids'].append(cid)
                accepted[cid] = dict(candidate_id=cid, verdict='uncertain', recovery_error=initial_problem or problem)
    partial = recovery['failed_candidate_ids'] or recovery['unresolved_mixed_candidate_ids']
    if not partial and not recovery['attempts']:
        return list(accepted.values()), None
    recovery['status'] = 'partial' if partial else 'completed'
    return list(accepted.values()), recovery


def _bind_abstract_effects(checks, phrases):
    """Retain independent checks and assign missing effects to exact source spans."""
    seen = set()
    retained = []
    cores = {phrase: _abstract_quote_key(re.sub(r'^(?:可能|从而|进而|导致|(?:may|might|can lead to|thereby|resulting in)\s+)',
                                                '', phrase, flags=re.I)) for phrase in phrases}
    for check in checks:
        quote = check.get('source_quote') if isinstance(check, dict) else None
        key = _abstract_quote_key(quote) if isinstance(quote, str) else ''
        matches = [phrase for phrase, core in cores.items() if core and core in key]
        if len(matches) > 1:
            # A single verdict on multiple effects cannot say which one is covered.
            # The original compound answer remains in raw_candidate_reviews.
            continue
        if matches:
            seen.add(matches[0])
        retained.append(check)
    for phrase in phrases:
        if phrase not in seen:
            retained.append(dict(source_quote=phrase, relation='uncertain', target_quote=''))
    return retained


def _suggest_abstract_targets(candidate, source_count, key_map):
    """Prioritize shared technical names and their neighbors without deciding equivalence."""
    symbols = set(re.findall(r'(?<![A-Za-z])[A-Z][A-Za-z0-9-]{1,12}(?![A-Za-z])', candidate['source_sentence']))
    symbols = {s for s in symbols if sum(c.isupper() for c in s) >= 2}
    ranked = []
    for index, (key, sentence) in enumerate(key_map.items(),1):
        hits = sum(bool(re.search(r'(?<![A-Za-z])' + re.escape(s) + r'(?![A-Za-z])', sentence)) for s in symbols)
        distance = abs(index / max(1,len(key_map)) - candidate.get('source_id',1) / max(1,source_count))
        ranked.append((-hits, distance, index, key))
    return [r[-1] for r in sorted(ranked)[:5]]


def _reverse_abstract_evidence(reviews, lookup, key_maps):
    pairs = {'from_chinese': [], 'from_english': []}
    for review in reviews:
        candidate = lookup.get(review.get('candidate_id'))
        if not candidate or type(candidate.get('source_id')) is not int or not isinstance(review.get('fact_checks'), list):
            continue
        opposite = 'from_english' if candidate['direction']=='from_chinese' else 'from_chinese'
        keys = list(key_maps[opposite])
        sid = candidate['source_id']
        if not 1 <= sid <= len(keys):
            continue
        for check in review['fact_checks']:
            if not isinstance(check, dict) or check.get('relation') != 'covered':
                continue
            source, target = check.get('source_quote'), check.get('target_quote')
            if (isinstance(source,str) and isinstance(target,str) and len(target.strip()) >= 6
                    and _grounded_abstract_quote(source, [candidate['source_sentence']], None)):
                pairs[opposite].append((_abstract_quote_key(target), keys[sid-1]))
    return pairs


def _unverified_abstract_excerpt(excerpt, source, reverse_pairs):
    """Subtract exact, uniquely located reverse evidence from an alleged omission."""
    scope, source_key = _abstract_quote_key(excerpt), _abstract_quote_key(source)
    if not scope or source_key.count(scope) != 1:
        return None
    start = source_key.index(scope)
    intervals = [(source_key.index(quote), source_key.index(quote) + len(quote), key)
                 for quote, key in reverse_pairs if quote and source_key.count(quote) == 1]
    tokens = list(re.finditer(r"[\u3400-\u9fff]|[^\W\u3400-\u9fff]+(?:[’'-][^\W\u3400-\u9fff]+)*"
                              r"|[%±+−=<>≤≥]|-(?=\d)", scope))
    remaining = []
    keys = set()
    for index, token in enumerate(tokens):
        matching = {key for left, right, key in intervals if left <= start + token.start()
                    and start + token.end() <= right}
        if matching:
            keys.update(matching)
        else:
            remaining.append(index)
    if len(keys) != 1:
        return None
    key = next(iter(keys))
    if not remaining:
        return '', key
    if remaining != list(range(remaining[0], remaining[-1] + 1)):
        return None, key
    return scope[tokens[remaining[0]].start():tokens[remaining[-1]].end()], key


def _grounded_abstract_target_key(job, invalid_key, reason, sentences):
    """Repair a mistyped digest only with independent reverse evidence and a unique literal quote."""
    if (not isinstance(invalid_key,str) or not re.fullmatch(r'(?:en|zh)_[0-9a-f]+_[0-9a-f]{8}',invalid_key)
            or not isinstance(reason,str)):
        return None
    allowed = [key for key in job.get('reverse_evidence_keys',[]) if key in sentences
               and key.rsplit('_',1)[0]==invalid_key.rsplit('_',1)[0]]
    if len(allowed)!=1:
        return None
    target = _abstract_quote_key(sentences[allowed[0]])
    # Locate consecutive original characters. No similarity threshold or
    # edit-distance approximation can establish that a statement was quoted.
    match = difflib.SequenceMatcher(None, _abstract_quote_key(reason), target, autojunk=False).find_longest_match()
    excerpt = target[match.b:match.b+match.size].strip()
    if len(excerpt)<36 or sum(excerpt in _abstract_quote_key(s) for s in sentences.values())!=1:
        return None
    def percentages(value):
        return re.findall(r'\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?%',re.sub(r'\s+', '', value).translate(str.maketrans('–—−％','---%')))
    amounts = percentages(job['source_quote'])
    if not amounts or amounts!=percentages(excerpt):
        return None
    return allowed[0],excerpt


def _recover_abstract_target_evidence(reviews, candidates, chinese, english, owned_ids, usage, wrap_aliases=None):
    """Check alleged omissions against both abstracts, with bounded, source-owned requests."""
    lookup = {row['candidate_id']: row for row in candidates}
    targets_by_direction = {'from_chinese': english, 'from_english': chinese}
    key_maps = {
        direction: dict(zip(_alignment_sentence_keys(sentences, 'en' if direction == 'from_chinese' else 'zh'), sentences))
        for direction, sentences in targets_by_direction.items()
    }
    reverse = _reverse_abstract_evidence(reviews,lookup,key_maps)
    reviews = json.loads(json.dumps(reviews, ensure_ascii=True))
    pending = []
    topic_conflict_ids=set()
    for review_index, review in enumerate(reviews):
        cid = review.get('candidate_id')
        candidate = lookup.get(cid)
        if not candidate:
            continue
        phrases = candidate.get('focus_facts', [])
        if review.get('fact_checks') is None and review.get('verdict') in ('partial_omission','core_omission'):
            source = review.get('source_fact')
            if not isinstance(source,str) or not _grounded_abstract_quote(source, [candidate['source_sentence']],wrap_aliases):
                source = candidate['source_sentence']
            review['fact_checks'] = [dict(source_quote=source,relation='missing',target_quote='')]
        if phrases and (review.get('fact_checks') is None or isinstance(review.get('fact_checks'), list)):
            review['fact_checks'] = _bind_abstract_effects(review.get('fact_checks') or [], phrases)
        if not isinstance(review.get('fact_checks'), list):
            continue
        targets = targets_by_direction[candidate['direction']]
        checks = review['fact_checks']
        restored = {}
        for index, check in enumerate(checks):
            if not isinstance(check, dict):
                continue
            quote = check.get('source_quote')
            if isinstance(quote, str) and not _grounded_abstract_quote(quote, [candidate['source_sentence']], wrap_aliases):
                expanded = _expanded_abstract_quote(quote, candidate['source_sentence'])
                if expanded:
                    restored[index] = quote
                    check['source_quote'] = expanded
        partial = any(isinstance(c, dict) and c.get('relation') in ('partial','partial_omission') for c in checks)
        full_search = bool(restored or partial or phrases)
        for index, check in enumerate(review['fact_checks']):
            if not isinstance(check, dict):
                continue
            source_quote, target_quote = check.get('source_quote'), check.get('target_quote')
            unresolved_effect = check.get('relation') == 'uncertain' and source_quote in phrases
            source_ok = isinstance(source_quote,str) and _grounded_abstract_quote(source_quote, [candidate['source_sentence']], wrap_aliases)
            measure = metric_evidence(source_quote, targets, candidate['direction']) if source_ok else None
            semantic_recheck = source_ok and (
                measure or check.get('relation') == 'missing' or index in restored
                or (full_search and check.get('relation') in ('partial','partial_omission','contradiction','uncertain')))
            if check.get('relation') == 'missing' and target_quote:
                # Keep this self-contradictory answer for the evidence validator.
                semantic_recheck = False
            invalid_target = (cid in owned_ids and check.get('relation') in ('covered', 'contradiction')
                    and source_ok
                    and (not isinstance(target_quote, str) or not _abstract_quote_key(target_quote).strip()
                         or not _grounded_abstract_quote(target_quote, targets, wrap_aliases)))
            fact_id=f'{cid}:fact:{index+1}'
            topic_conflict = check.get('relation')=='contradiction' and _different_topics(review.get('reason'))
            if topic_conflict:
                topic_conflict_ids.add(fact_id)
                if source_ok and not invalid_target:
                    semantic_recheck=True
            if unresolved_effect or invalid_target or semantic_recheck:
                extra = {}
                if semantic_recheck:
                    direction = candidate['direction']
                    source_key = _abstract_quote_key(source_quote)
                    reverse_keys = list(dict.fromkeys(key for quote,key in reverse[direction]
                                      if len(source_key)>=6 and (source_key in quote or quote in source_key)
                                      and _grounded_abstract_quote(quote, [candidate['source_sentence']], wrap_aliases)))
                    extra.update(full_abstract_recheck=True, previous_relation=check.get('relation'),
                                 suggested_target_keys=_suggest_abstract_targets(candidate,
                                     len(chinese if candidate['direction']=='from_chinese' else english),
                                     key_maps[direction]),reverse_evidence_keys=reverse_keys)
                    if measure:
                        keys = list(key_maps[direction])
                        extra['metric_check'] = dict(metric=measure['metric'],direction=measure['direction'],
                            supporting_keys=[keys[i-1] for i in measure['supporting_indices']],
                            opposing_keys=[keys[i-1] for i in measure['opposing_indices']],
                            other_metric_keys=[keys[i-1] for i in measure.get('other_metric_indices',[])])
                    if index in restored:
                        extra['previous_source_quote'] = restored[index]
                    # Recovered text is a location only. A missing/covered verdict still
                    # needs independent full-target review, even on transport failure.
                    check.update(relation='uncertain',target_quote='')
                elif topic_conflict:
                    check.update(relation='uncertain',target_quote='')
                pending.append(dict(fact_id=fact_id, direction=candidate['direction'],
                                    source_sentence=candidate['source_sentence'], source_quote=source_quote,
                                    original_relation=checks[index]['relation'] if not semantic_recheck else extra['previous_relation'],
                                    previous_target_quote=target_quote, review_index=review_index, fact_index=index, **extra))
    if not pending:
        return reviews, None
    # Long abstracts may contain dozens of purported omissions; never duplicate
    # a fact between batches or turn an unverified overflow item into a finding.
    has_semantic_jobs = any(row.get('full_abstract_recheck') for row in pending)
    pending.sort(key=lambda row: not bool(row.get('metric_check')))
    batch_size = 24 if has_semantic_jobs else 32
    selected = pending[:batch_size * (2 if has_semantic_jobs else 1)]
    audit = dict(attempts=0, status='started', requested_fact_ids=[r['fact_id'] for r in selected],
                 omitted_count=len(pending)-len(selected), resolved_fact_ids=[])
    audit['semantic_candidate_ids'] = sorted({r['fact_id'].rsplit(':fact:',1)[0] for r in pending if r.get('full_abstract_recheck')})
    instruction = (
        '重新核实以下源事实在另一语言摘要中的实际表达。初次复核未单独核实该效果，或上次target_quote未能在原文定位。'
        '分别核实每个source_quote的具体对象和方向。即使同句的另一效果已表达，也不能由此推定本项covered。'
        '每个fact_id恰好返回一条repairs记录。只能重新核对所列source_quote，不能改变源事实或其他已核实事实。'
        'covered表示目标原句实际表达了该事实，contradiction表示有互不兼容的事实；两者必须选择对应方向真实目标句的target_key。'
        'from_chinese只能选择英文目标key，from_english只能选择中文目标key。不得编造key，不要重新抄写目标原句。'
        'missing表示全文没有该事实，uncertain表示无法确认；两者target_key为null。不能为满足格式而强行判covered。'
        '对于full_abstract_recheck，以完整目标摘要为依据，先检查reverse_evidence_keys中反向已有对应证据，再核对suggested_target_keys及相邻句。'
        '不要把不同贡献的方法互换。另一语言中已写出的实验平台、方法、机制或用途，不能因位置移位而称缺失。'
        '目标可能跨句、用术语隐含源事实或用等义改写。不能因为首次对齐选错句、措辞不同而断言该事实缺失。'
        '如果有metric_check，源事实明确断言一个具体度量及其增减。笼统的性能受限、并行受限、效率提高都不能证明某具体量的变化。'
        '逐句寻找明确量与方向的对应，包括同义、反向指标。只可选supporting_keys中的句作covered，opposing_keys中的句作contradiction。'
        '这些key只帮助定位，仍需确认同一对象与条件。两者均空须再通读目标全文；仅有推理推测时不能判covered。'
        '若确无该具体事实应返回missing；如果全文有词表外可能表达但难以可靠对应，给uncertain。'
        '如果并列事实部分涵盖，只能把确实未表达的具体部分标missing，逐字填写missing_source_quote。'
        'full_abstract_recheck判missing还须给出全文中最接近的closest_target_key和简短中文reason，说明该句已表达什么、仍缺哪个事实。'
        '若真的无法确定，返回uncertain，不要照搬上次结论。'
        '仅返回JSON：{"repairs":[{"fact_id":"...","relation":"covered|missing|contradiction|uncertain","target_key":"真实key或null",'
        '"missing_source_quote":"missing时逐字摘录","closest_target_key":"missing时最接近的真实key","reason":"判断依据"}]}。\n'
    )
    short_maps = {direction: {f'T{i}': key for i,key in enumerate(mapping,1)}
                  for direction,mapping in key_maps.items()}

    def request_batch(batch, prompt, field, responses):
        direction=batch[0]['direction']
        short=short_maps[direction]
        aliases={key:alias for alias,key in short.items()}
        ids = {row['fact_id'] for row in batch}
        jobs=[]
        for row in batch:
            job={k:v for k,v in row.items() if k not in ('review_index','fact_index','previous_target_quote','previous_source_quote','original_relation')}
            for name in ('suggested_target_keys','reverse_evidence_keys'):
                if name in job:
                    job[name]=[aliases[k] for k in job[name]]
            if 'metric_check' in job:
                job['metric_check']={k:([aliases[x] for x in v] if k.endswith('_keys') else v)
                                     for k,v in job['metric_check'].items()}
            jobs.append(job)
        targets={direction:{alias:key_maps[direction][key] for alias,key in short.items()}}
        messages = [{'role':'user','content': prompt + json.dumps(dict(jobs=jobs,target_sentences=targets),ensure_ascii=False)}]
        audit['attempts'] += 1
        try:
            answer = _request_abstract_json(messages, usage)
        except Exception as error:
            if not (isinstance(error, (_AbstractResponseError, TimeoutError)) or is_transient_failure(error)):
                raise
            audit['error_type'] = type(error).__name__
            responses.append(None)
            return {} if isinstance(error, _AbstractResponseError) else None
        responses.append(answer)
        rows = answer.get(field) if isinstance(answer, dict) else None
        grouped={}
        for row in rows if isinstance(rows,list) else []:
            if isinstance(row,dict) and isinstance(row.get('fact_id'),str) and row['fact_id'] in ids:
                grouped.setdefault(row['fact_id'],[]).append(row)
        return grouped

    def apply_row(job,row,absence_checked=False):
        relation, key = row.get('relation'), row.get('target_key')
        short=short_maps[job['direction']]
        if not isinstance(relation, str) or relation not in {'covered', 'missing', 'contradiction', 'uncertain'}:
            return False
        if relation=='contradiction' and job['fact_id'] in topic_conflict_ids:
            reason=row.get('reason')
            if not isinstance(reason,str) or not reason.strip() or _different_topics(reason):
                return False
        if relation in {'covered', 'contradiction'}:
            key=short.get(key,key) if isinstance(key,str) else None
            if not isinstance(key, str) or key not in key_maps[job['direction']]:
                grounded = _grounded_abstract_target_key(job,key,row.get('reason'),key_maps[job['direction']])
                if grounded is None:
                    return False
                key, excerpt = grounded
                audit.setdefault('grounded_target_keys',[]).append(dict(fact_id=job['fact_id'],target_key=key,target_quote=excerpt))
            if job.get('metric_check') and key not in job['metric_check'][
                    'supporting_keys' if relation == 'covered' else 'opposing_keys']:
                return False
            quote = key_maps[job['direction']][key]
        elif key not in (None, ''):
            return False
        else:
            quote = ''
        reviewed = reviews[job['review_index']]
        check = reviewed['fact_checks'][job['fact_index']]
        reverse_context = (relation == 'missing' and job['original_relation'] == 'covered'
                           and not job.get('metric_check') and _unverified_abstract_excerpt(
                               job['source_quote'], job['source_sentence'], reverse[job['direction']]))
        if relation == 'missing' and (job.get('full_abstract_recheck') or absence_checked or reverse_context):
            excerpt = row.get('missing_source_quote')
            closest = row.get('closest_target_key')
            closest = short.get(closest,closest) if isinstance(closest,str) else None
            reason = row.get('reason')
            # A provider may put the assigned source's key in the nearest-target
            # field while explicitly naming the only true target in its reason.
            # This repairs a supporting citation only, never a semantic judgment.
            if isinstance(closest,str) and closest not in key_maps[job['direction']] and isinstance(reason,str):
                candidate = lookup[reviewed['candidate_id']]
                other = 'from_english' if job['direction']=='from_chinese' else 'from_chinese'
                sid = candidate.get('source_id')
                sources = list(key_maps[other])
                mentions = set(re.findall(r'(?<![A-Za-z0-9_])(?:zh|en)_[0-9a-f]+_[0-9a-f]{8}(?![A-Za-z0-9_])',reason))
                cited = mentions.intersection(key_maps[job['direction']])
                if (type(sid) is int and 1 <= sid <= len(sources) and closest == sources[sid-1]
                        and len(cited)==1 and mentions==cited|{closest}):
                    closest = next(iter(cited))
                    audit.setdefault('closest_key_repairs',[]).append(dict(fact_id=job['fact_id'],target_key=closest))
            if (not isinstance(excerpt,str) or not excerpt.strip()
                    or not _grounded_abstract_quote(excerpt, [job['source_quote']],wrap_aliases)
                    or (not absence_checked and closest not in key_maps[job['direction']])
                    or not isinstance(reason,str) or not reason.strip()):
                return False
            if reverse_context:
                scope = _unverified_abstract_excerpt(excerpt, job['source_sentence'], reverse[job['direction']])
                if scope is not None:
                    remainder, covered_key = scope
                    if remainder:
                        job.update(source_quote=remainder, source_scope_narrowed=True,
                                   reverse_evidence_keys=[covered_key])
                        audit.setdefault('narrowed_omission_ids', []).append(job['fact_id'])
                        return False
                    if remainder is None:
                        return False
                    relation = 'covered'
                    quote = key_maps[job['direction']][covered_key]
            check['source_quote'] = excerpt
        elif job.get('source_scope_narrowed') and relation in ('covered', 'contradiction'):
            check['source_quote'] = job['source_quote']
        if job.get('full_abstract_recheck') and relation == 'contradiction':
            cid = reviewed['candidate_id']
            target_ids = reviewed.get('target_ids', lookup[cid].get('target_ids',[]))
            if isinstance(target_ids,list) and all(type(tid) is int for tid in target_ids):
                verified_index = list(key_maps[job['direction']]).index(key) + 1
                reviewed['target_ids'] = list(dict.fromkeys([*target_ids,verified_index]))
        check.update(relation=relation, target_quote=quote)
        audit['resolved_fact_ids'].append(job['fact_id'])
        return True

    responses=[]
    retry_by_direction={}
    first_covered_targets={}
    for direction in key_maps:
        direction_jobs=[job for job in selected if job['direction']==direction]
        retry=[]
        for start in range(0,len(direction_jobs),batch_size):
            batch=direction_jobs[start:start+batch_size]
            grouped=request_batch(batch,instruction,'repairs',responses)
            if grouped is None:
                continue
            for job in batch:
                rows=grouped.get(job['fact_id'],[])
                if len(rows)==1 and apply_row(job,rows[0]):
                    continue
                retry.append(job)
                if len(rows)==1:
                    target_key=rows[0].get('target_key')
                    if rows[0].get('relation')=='covered' and isinstance(target_key,str) and target_key in short_maps[direction]:
                        first_covered_targets[job['fact_id']]=target_key
        if retry:
            retry.sort(key=lambda job: not job.get('source_scope_narrowed'))
            retry_by_direction[direction]=retry[:8]
    audit['raw_response'] = responses[0] if len(responses)==1 else responses
    if retry_by_direction:
        selection_prompt=(
            '目标侧闭集复核。请独立通读 target_sentences 中的全部目标原句，逐项核查每个 source_quote。'
            'source_sentence 是待核查的源文，不能用来证明译文已经表达。每个 fact_id 必须返回唯一选择。'
            '确实表达了同一对象与变化方向，选择 T 编号并给 relation=covered；相互矛盾则选择 T 编号并给 contradiction。'
            '若有 metric_check，covered/contradiction 仅可分别选 supporting_keys/opposing_keys 中的原句；'
            '若发现未收录的可疑表达，用 UNCERTAIN。相同的主题、技术原理推测或笼统的效果不足以证明具体度量的变化。'
            '逐句核查后确实没有该事实，选 NOT_STATED，逐字摘录缺失事实为 missing_source_quote，说明目标文本实际覆盖了什么。'
            '无法可靠判断选 UNCERTAIN。后二者均不需要目标句编号或 relation。仅返回 JSON：'
            '{"choices":[{"fact_id":"...","choice":"T编号|NOT_STATED|UNCERTAIN","relation":"covered|contradiction",'
            '"missing_source_quote":"...","reason":"简短证据"}]}。\n')
        attempts=dict(requested_fact_ids=[],resolved_fact_ids=[],raw_responses=[])
        audit['target_only_recovery']=attempts
        for direction,batch in retry_by_direction.items():
            attempts['requested_fact_ids'].extend(job['fact_id'] for job in batch)
            grouped=request_batch(batch,selection_prompt,'choices',attempts['raw_responses']) or {}
            for job in batch:
                rows=grouped.get(job['fact_id'],[])
                if len(rows)!=1:
                    continue
                row=rows[0].copy()
                choice=row.get('choice')
                if not isinstance(choice,str) or row.get('target_key') or row.get('closest_target_key'):
                    continue
                absent=choice=='NOT_STATED'
                if absent or choice=='UNCERTAIN':
                    if row.get('relation') not in (None,'', 'missing' if absent else 'uncertain'):
                        continue
                    row.update(relation='missing' if absent else 'uncertain',target_key=None)
                elif choice in short_maps[direction] and row.get('relation') in ('covered','contradiction'):
                    row['target_key']=choice
                else:
                    continue
                if apply_row(job,row,absence_checked=absent):
                    attempts['resolved_fact_ids'].append(job['fact_id'])
                elif row.get('relation')=='covered' and choice==first_covered_targets.get(job['fact_id']):
                    metric=job.get('metric_check')
                    review=reviews[job['review_index']]
                    if (not metric or job.get('previous_relation')!='missing'
                            or review.get('verdict') not in ('partial_omission','core_omission')
                            or any(metric[k] for k in ('supporting_keys','opposing_keys','other_metric_keys'))):
                        continue
                    target=key_maps[direction][short_maps[direction][choice]]
                    if not generic_metric_context(metric['metric'],target):
                        continue
                    # Both reviews located this actual sentence. Only report its
                    # observable wording, never infer absence from the entire abstract.
                    audit.setdefault('localized_comparisons',[]).append(dict(
                        fact_id=job['fact_id'],candidate_id=review['candidate_id'],direction=direction,
                        source_quote=job['source_quote'],target_quote=target))
                    attempts['resolved_fact_ids'].append(job['fact_id'])
                    audit['resolved_fact_ids'].append(job['fact_id'])
    audit['status'] = ('completed' if len(audit['resolved_fact_ids']) == len(pending)
                       else 'partial' if audit['resolved_fact_ids'] else 'failed')
    return reviews, audit


def _verify_abstract_counterpart(source, targets, wrap_aliases, usage):
    """Locate the translation independently before publishing a potential conflict."""
    packet = dict(source_sentence=source, target_sentences=targets)
    hint_ids = counterpart_measurement_hints(source, targets)
    if hint_ids:
        packet['measurement_target_ids'] = hint_ids
    instruction = (
        '独立核对摘要原句。阅读 source_sentence 和另一语言的完整 target_sentences（编号从1开始）。'
        '先按主语、研究对象、条件和具体断言寻找最佳译文，再判断含义。顺序可变化，一句可以拆成多句，'
        '或多句合译；应检查相邻和远处的句子。同一主题下的另一项贡献不一定是对应句。'
        'covered 表示源句中的事实及限定条件都已表达；contradiction 仅限同一对象和条件下，'
        '两侧对同一事实的值、方向、方法或有无作出互不相容的断言。'
        '如果表面冲突只因为选错译句，而其他句子已经表达源意，选 covered。'
        '如果通读后有源事实确实缺失，选 missing 并在 source_quote 摘录缺失的部分、在 evidence 给最接近的译句。'
        '难以确认则选 uncertain。source_quote 和每个 evidence.quote 必须是对应原文的逐字摘录；'
        '不要翻译引文。若为 contradiction，reason 用中文说明同一对象的哪两个断言相互矛盾。'
        '返回 JSON：{"relation":"covered|contradiction|missing|uncertain","source_quote":"源文摘录",'
        '"evidence":[{"target_id":1,"quote":"目标原句摘录"}],"reason":"中文依据"}。')
    if hint_ids:
        instruction += ('measurement_target_ids 指出至少两项数值和单位相同的候选句，请逐一核对。'
                        '这些线索不能证明译文对应，仍须核查对象、条件和每项断言，也可使用其他目标句。')
    retry_hint = ''
    keyed_targets = set()
    for attempt in range(2):
        prompt = instruction + retry_hint + '\n' + json.dumps(packet, ensure_ascii=False)
        try:
            answer = _request_abstract_json([{'role': 'user', 'content': prompt}], usage,
                response_contract='abstract-counterpart', target_count=len(targets))
        except Exception as error:
            if isinstance(error, TimeoutError) or is_transient_failure(error):
                return None  # Transport already performed its bounded retries.
            if not isinstance(error, _AbstractResponseError):
                raise
            answer = None
        retry_hint = '请重新定位所有证据，每个原文摘录须来自所选编号，核实后再判断。'
        if not isinstance(answer, dict):
            continue
        relation, quote, reason = (answer.get(k) for k in ('relation', 'source_quote', 'reason'))
        evidence = answer.get('evidence')
        if (relation not in ('covered', 'contradiction', 'missing') or not isinstance(reason, str)
                or not reason.strip() or not isinstance(quote, str)
                or not _grounded_abstract_quote(quote, [source], wrap_aliases)
                or not isinstance(evidence, list) or not evidence
                or not all(isinstance(item, dict) and type(item.get('target_id')) is int
                           and 1 <= item['target_id'] <= len(targets) and isinstance(item.get('quote'), str)
                           and item['quote'].strip() for item in evidence)):
            continue
        if relation == 'contradiction' and (_different_topics(reason) or _dismisses_mismatch(reason)):
            continue
        ids = {item['target_id'] for item in evidence}
        literal = [_grounded_abstract_quote(item['quote'], [targets[item['target_id']-1]], wrap_aliases)
                   for item in evidence]
        if all(literal):
            return dict(relation=relation, source_quote=quote, evidence=evidence, reason=reason.strip())
        if keyed_targets:
            keys = packet['target_quote_keys']
            if relation != 'covered' or ids != keyed_targets or len(evidence) != len(ids):
                continue
            if not all(valid or item['quote'] == keys[item['target_id'] - 1]
                       for item, valid in zip(evidence, literal)):
                continue
            # The verifier selected an unchanged source sentence by its exact key.
            evidence = [dict(target_id=item['target_id'],
                             quote=item['quote'] if valid else targets[item['target_id'] - 1])
                        for item, valid in zip(evidence, literal)]
        else:
            # Key recovery requires one independently located measurement
            # counterpart. Ambiguous measurements and misattributed literal
            # quotes still need the ordinary literal-evidence verifier.
            if (attempt == 0 and relation == 'covered' and len(evidence) == len(hint_ids) == 1
                    and ids == set(hint_ids)
                    and not any(not valid and _grounded_abstract_quote(item['quote'], targets, wrap_aliases)
                                for valid, item in zip(literal, evidence))):
                keyed_targets = ids
                packet['target_quote_keys'] = _alignment_sentence_keys(targets, 'target')
                retry_hint = (
                    '本轮再次独立核对 source_sentence 与完整 target_sentences。'
                    'source_quote 仍须逐字摘自 source_sentence，分别核对研究对象、处理条件、数值与单位。'
                    '仅当原句实际表达该事实时返回covered，否则按事实返回其他关系。'
                    'evidence中的每个target_id须对应实际支持原句，'
                    'quote只填写与target_id同位置的target_quote_keys原样键值，由程序回填原句。'
                )
            continue
        return dict(relation=relation, source_quote=quote, evidence=evidence, reason=reason.strip())
    return None


def _run_aligned_abstract(ir, facts):
    rule_id = 'bilingual_abstract_consistency_check'
    chinese = _abstract_sentences(str(facts['chinese_abstract']))
    english = _abstract_sentences(str(facts['english_abstract']))
    terminology = _terminology_prompt(facts)
    context = ('中文摘要全文：\n' + _numbered_abstract(chinese)
               + '\n英文摘要全文：\n' + _numbered_abstract(english) + terminology)
    alignment_context = ('中文摘要全文：\n' + _numbered_abstract(chinese, _alignment_sentence_keys(chinese, 'zh'))
               + '\n英文摘要全文：\n' + _numbered_abstract(english, _alignment_sentence_keys(english, 'en'))
               + _terminology_prompt(facts))
    policy = (
        '按句级语义建立双向对应，允许一对多、多对一、拆句合句和跨顺序对应。'
        '只有两侧实际表达了相同事实、仅翻译措辞或语序不同，才筛除为等价。'
        '除明确矛盾、独立核心事实完全缺失外，也报告句组之间具体事实覆盖不完整。'
        '一侧概括、一侧列出具体的技术组成、操作、条件、作用机制、结果或应用范围时，'
        '若这些具体事实在概括侧全文中没有实际表达，应判partial_omission，不能仅按详略不同筛除。'
        '完整句子被删除且其独立事实在另一摘要全文均未表达时，属于实质缺失；'
        '同一事实的同义翻译不报警；概括表达不自动覆盖其未明确表达的具体事实。判断不清时不报警。'
        '但主题相近不等于事实对应：同一处具体方法名称、算法、数值或结论对象不同，必须单独核对，'
        '不得用整体主题相似掩盖局部方法替换。'
        '独立贡献总结中的方法属性、应用对象或适用范围属于研究结论；'
        '另一侧只说提出了系统或整体有效，不能据此认定这些属性或适用范围已经表达。')
    policy += ('方法名称或术语译法不同只构成待核对候选，不能直接证明事实矛盾。'
               '须依据操作、研究对象、条件、数值或方向的互不兼容断言确认contradiction；'
               '正文定义若证实为同一机制的不同命名，不得按词面差异判矛盾。'
               '正文仅可澄清术语，绝不能补齐摘要中真正缺少的独立事实。')
    alignment_messages = [{'role': 'user', 'content': (
        '你是双语句级对齐器，本阶段只核对句子的实际事实内容，不决定是否告警。'
        '允许一对多、多对一、跨顺序对应。matched要求事实内容对应，不能只看主题相似。'
        '同一主题中的方法名称或具体操作不相同时先核对实际含义，只有不兼容的事实断言才标conflict；任何未被对应句实际表达的独立事实标partial或missing，'
        '即使你认为差异不重要，也必须交给下一阶段复核，不得在此省略候选。'
        '\n为两侧每一个句子各返回一条记录，不得省略任何句子。'
        'status 为 matched|partial|missing|conflict。matched 也必须填写对应句编号。'
        '逐句检查具体方法名称和独立结论，不仅看句子主题；对应句组未覆盖独立事实时用partial。'
        '方法名称或技术操作被不同概念替换时用conflict，即使其余句意相同。'
        'partial、missing、conflict 仅是候选，不是最终告警。'
        '只输出一个JSON对象，必须同时含有from_chinese和from_english两个数组。'
        '每条记录只写source_id、target_ids、status，不写理由或原文。'
        f'编号范围：from_chinese的source_id为1到{len(chinese)}，target_ids仅可选1到{len(english)}；'
        f'from_english的source_id为1到{len(english)}，target_ids仅可选1到{len(chinese)}。不得用源侧编号范围代替目标侧范围。'
        '以下为结构示例，实际必须覆盖两侧所有编号：'
        '{"from_chinese":[{"source_id":1,"target_ids":[1],"status":"matched"}],'
        '"from_english":[{"source_id":1,"target_ids":[1],"status":"matched"}]}。\n' + alignment_context)}]
    alignment_options = {'alignment_counts': (len(chinese), len(english))}
    usage = {}
    try:
        alignment = _request_abstract_json(alignment_messages, usage, **alignment_options)
    except _AbstractResponseError:
        # The existing alignment repair can reconstruct both directions from
        # the original numbered sentences even if no JSON object was decoded.
        alignment = None
    raw_alignment = json.loads(json.dumps(alignment,ensure_ascii=True))
    alignment_repair = None
    try:
        candidates = _alignment_candidates(alignment, chinese, english)
    except (ValueError, TypeError) as initial_error:
        feedback = _alignment_repair_diagnostics(alignment, chinese, english, initial_error)
        repair_rows = _alignment_target_repair_rows(alignment, chinese, english)
        if repair_rows:
            feedback.update(
                repair_mode='grounded_target_selection', repair_rows=repair_rows,
                task='仅重新核对repair_rows列出的对应关系，从原始目标句旁的key选择对应句；其他记录由程序原样保留。',
                requirements=[
                    '仅返回repairs数组，每个repair_rows源句恰好一条记录；不得输出或修改其他源句。',
                    'target_keys只能从目标语言摘要中实际标注的key选择，程序据此换算真实编号；不要返回target_ids，也不要抄写或改写原句。',
                    'from_chinese的目标key以en_开头，from_english的目标key以zh_开头；可选多句，必须重新核对事实对应。不得编造key。',
                    'status仍为matched|partial|missing|conflict；matched或conflict必须提供实际对应句的key。',
                    '不得截断旧编号、删掉越界编号或用missing规避问题；partial或missing必须由原文事实支持，仍会交给后续语义复核。',
                ],
                response_schema={'repairs': [{'direction': 'from_english', 'source_id': 1,
                    'status': 'matched|partial|missing|conflict', 'target_keys': ['选择实际目标句旁的key']} ]})
            def feedback_size():
                return len(json.dumps(feedback, ensure_ascii=True, separators=(',', ':')).encode('utf-8'))
            if feedback_size() > 6144:
                grouped = {}
                for row in repair_rows:
                    grouped.setdefault(row['direction'], []).append(row['source_id'])
                feedback.pop('repair_rows')
                feedback['repair_rows_by_direction'] = grouped
                feedback['task'] = '仅修复repair_rows_by_direction中每个方向列出的source_id，从目标句旁的key选择对应句，返回同样的repairs格式。'
            while feedback['errors'] and feedback_size() > 6144:
                feedback['errors'].pop()
                feedback['omitted_errors'] = feedback['total_errors'] - len(feedback['errors'])
            if feedback_size() > 6144:
                # Extremely large source-ID sets retain the original full repair
                # contract rather than silently omitting requested repair rows.
                feedback = _alignment_repair_diagnostics(alignment, chinese, english, initial_error)
                repair_rows = None
        audit = {'attempts': 1, 'status': 'started', 'initial_error': str(initial_error)[:300],
                 'total_errors': feedback['total_errors'], 'omitted_errors': feedback['omitted_errors'],
                 'strategy': 'grounded_target_selection' if repair_rows else 'full_alignment'}
        repair_error = None
        try:
            repaired = _request_abstract_json(alignment_messages + [
                {'role': 'assistant', 'content': json.dumps(alignment, ensure_ascii=True)},
                {'role': 'user', 'content': json.dumps(feedback, ensure_ascii=True, separators=(',', ':'))},
            ], usage, **({} if repair_rows else alignment_options))
        except _AbstractResponseError as error:
            repair_error = error
        except Exception as error:
            _alignment_audit_error(error, {**audit, 'status':'failed'}, usage)
            raise
        else:
            try:
                grounded_pairs = ()
                if repair_rows:
                    # Content keys or complete target quotes independently
                    # verify the index displacement of these rows.
                    if isinstance(repaired, dict) and isinstance(repaired.get('repairs'), list):
                        grounded_pairs = {(r['direction'], r['source_id']) for r in repair_rows}
                    repaired = _grounded_alignment_target_repair(repaired, alignment, repair_rows, chinese, english)
                candidates = _alignment_candidates(repaired, chinese, english, grounded_pairs=grounded_pairs)
            except (ValueError, TypeError) as error:
                repair_error = error
        if repair_error is not None:
            repaired, unresolved = _alignment_full_context_review(alignment,chinese,english)
            candidates = _alignment_candidates(repaired,chinese,english)
            audit.update(fallback_mode='full_context_semantic_review',unresolved_sources=unresolved,
                         repair_error=str(repair_error)[:300])
        alignment = repaired
        alignment_repair = {**audit, 'status': 'requires_semantic_review' if audit.get('fallback_mode') else 'accepted'}
    reviews = []
    review_recovery = None
    raw_review_response = None
    unresolved_scope = set(alignment_repair.get('unresolved_sources',[])) if alignment_repair else set()
    wrap_aliases = {}
    if candidates:
        for language, sentences in (('chinese', chinese), ('english', english)):
            source_text = facts[language + '_abstract']
            if _PDF_WRAP in source_text:
                continue
            alternate = _abstract_sentences(source_text, mark_wraps=True)
            if len(alternate) == len(sentences):
                for sentence, other in zip(sentences, alternate):
                    if wrap_aliases.setdefault(sentence, other) != other:
                        # Identical displayed sentences can have different original
                        # line boundaries. Only use joins unambiguous in this PDF.
                        wrap_aliases[sentence] = sentence
        wrap_aliases = {sentence: other for sentence, other in wrap_aliases.items() if sentence != other}
        review_instructions = (
            policy + '\n复核以下每个候选，重新搜索另一摘要全文中的等价表达。不得补造新候选。'
            'requires_review表示对齐编号相互不符或句中含多个独立条件、效果，不能信任预选对应句。'
            '如有focus_facts，逐项以该完整源短语为source_quote填写独立fact_check，分别核实对象与方向。'
            '不要用含多个效果的整句合并作答，也不能由一项已涵盖推出另一项已涵盖。'
            'equivalent、detail_difference、uncertain 不报警；detail_difference仅限不损失事实的语言表达差异。'
            'partial_omission用于存在对应句组、但其中部分具体事实没有对应表达的情况。'
            'core_omission 必须是独立核心事实完全缺失；contradiction 必须有两侧不兼容原句。'
            '先检验目标摘要是否实际表达了待核对事实，禁止由系统整体贡献、主题相近或常识推断补出原文没有的结论。'
            '若独立总结句的研究属性或应用范围在目标全文都没有表达，不可称为已涵盖或单纯扩展性说明。'
            '每个候选恰好返回一条，用唯一verdict表达最终结论。'
            '作出verdict前，必须填写source_fact和target_fact：分别写出待核对的具体事实，'
            '包括相应的技术操作名称、方法属性、结果或适用范围；另一侧没有该事实时target_fact为空。'
            '逐一比较两侧技术操作的实际含义，不能因句子的其他部分一致就认定操作相同。'
            'source_fact和target_fact只写待比较的最小事实，不要整句重复所有背景。'
            '先核对技术操作，再判断详略。只有核心技术操作、结果和贡献事实都一致时，才能判detail_difference。'
            '若同一对句子既有表示层次的详略差异，又有技术操作被替换，必须判contradiction，'
            '不能用前者抵消后者。例如同一环节采用动态规划与采用贪心不是同一技术操作。'
            '目标只泛称某种约束时，不等于已经表达源句中的具体执行顺序、作用指标或因果机制；'
            '缺失的具体事实应判partial_omission。'
            '相反，两侧都明确表达了相同限制因素、因果关系和结果，仅用不同词语翻译时判equivalent。'
            '本次审核的是翻译信息覆盖，不是判断两篇摘要主题是否相同。'
            'equivalent必须满足句组事实双向覆盖，不能以核心意思相近替代完整对应。'
            '将source_fact和target_fact各列为具体事实短列表，并逐项核对；'
            'source_fact必须保留源句中的具体作用对象、执行关系、指标及变化方向，不能先概括掉差异。'
            '泛称受约束不蕴含某项具体指标增大，不能标equivalent。'
            '只要其中一个具体事实在另一侧没有明确表达，就保留为partial_omission，'
            '只有各事实都有实际对应表达时才允许筛除。'
            '必须返回fact_checks，逐项覆盖源句的全部事实；并列谓语或不同结果分别列一项，'
            '不要把执行关系、指标变化与其他结果揉成一个笼统事实。'
            '每项source_quote必须逐字摘自源句，不能先概括掉待核对的信息；'
            'covered必须给出目标摘要中明确表达该项事实的target_quote原文，'
            '不能用主题相近的泛称代替具体事实。不对应填missing且target_quote为空，不确定填uncertain。'
            '同一个方法环节在两侧列出了不同的具体操作时，必须标contradiction，'
            '即使其余操作和句意相同。对比同一环节的两项实际操作，分别摘录两侧术语，'
            '填入source_quote和target_quote，并在target_ids中标明目标术语所在句。'
            '明确的替换属于冲突，不能只说源术语在另一侧缺失。只有没有替代内容时才标missing。'
            '注意正常的语义改写仍算covered：同一语境中性能的泛称与吞吐表现可以对应；'
            '资源容量不足与需求超过可用容量是同一限制的两种说法，无法部署与设计不可行也可以对应。'
            '不可因措辞不同漏掉这些实际对应。相反，具体指标的变化不能被仅有泛泛约束的句子覆盖。'
            '只要一项missing，整句不得判equivalent；程序会据此保留部分缺失告警。'
            'reason 用一句简短中文只指出确实缺少的事实，不引用句子编号。'
            '仅输出JSON：{"reviews":[{"candidate_id":"from_chinese:1",'
            '"verdict":"equivalent|detail_difference|uncertain|core_omission|partial_omission|contradiction",'
            '"missing_in":"chinese|english|null，partial_omission必须指出实际缺失侧",'
            '"source_fact":"源句具体事实","target_fact":"目标实际对应事实或空串",'
            '"fact_checks":[{"source_quote":"源句中的一项事实",'
            '"relation":"covered|missing|contradiction|uncertain","target_quote":"目标原文或空串"}],'
            '"target_ids":[1],"reason":"依据"}]}。\n'
            + context + '\n候选：\n')
        try:
            # Long abstracts can contain whole runs of displaced mappings.
            # Each job needs several quoted facts; bound answer size per call.
            batches = [candidates[i:i+6] for i in range(0, len(candidates), 6)]
            raw_batches = []
            for batch in batches:
                review_messages = [{'role': 'user', 'content': review_instructions + json.dumps(batch, ensure_ascii=False)}]
                batch_error = None
                try:
                    review = _request_abstract_json(review_messages, usage)
                except Exception as error:
                    if not (isinstance(error, (_AbstractResponseError, TimeoutError)) or is_transient_failure(error)):
                        raise
                    review, batch_error = None, error
                raw_batches.append(json.loads(json.dumps(review, ensure_ascii=True)))
                raw_review_response = raw_batches[0] if len(batches) == 1 else raw_batches
                batch_reviews, recovery = _recover_abstract_reviews(review, batch, terminology,
                    chinese, english, unresolved_scope, usage, wrap_aliases, batch_error)
                reviews.extend(batch_reviews)
                if recovery and review_recovery:
                    for key in ('recovered_candidate_ids', 'failed_candidate_ids', 'unresolved_mixed_candidate_ids',
                                'raw_responses'):
                        review_recovery[key].extend(recovery[key])
                    if recovery['status'] == 'partial':
                        review_recovery['status'] = 'partial'
                    for key in ('attempts', 'initial_record_count'):
                        review_recovery[key] += recovery[key]
                elif recovery:
                    review_recovery = recovery
        except Exception as review_error:
            failed_audit = ({**alignment_repair,'status':'failed','fallback_status':'failed'}
                            if alignment_repair and alignment_repair.get('fallback_mode') else alignment_repair)
            _alignment_audit_error(review_error, failed_audit, usage)
            if alignment_repair and alignment_repair.get('fallback_mode'):
                review_error.raw_alignment = raw_alignment
            review_error.raw_review_batch = raw_review_response
            raise
    raw_reviews = json.loads(json.dumps(reviews, ensure_ascii=True))
    failed_scope = set(review_recovery['failed_candidate_ids']) if review_recovery else set()
    validation_diagnostics = [dict(candidate_id=r['candidate_id'], stage='review_recovery', reason=r['recovery_error'])
                              for r in reviews if r['candidate_id'] in failed_scope]
    lookup = {r['candidate_id']:r for r in candidates}
    recovered_scope = set(review_recovery['recovered_candidate_ids']) if review_recovery else set()
    strict_scope = unresolved_scope | recovered_scope | {r['candidate_id'] for r in candidates
                    if r['status'] == 'requires_review' or r.get('focus_facts')}
    topic_reviews={r['candidate_id'] for r in reviews
                   if r.get('verdict')=='contradiction' and _different_topics(r.get('reason'))}
    original_conflicts={}
    for review in reviews:
        cid=review['candidate_id']
        original=review.get('fact_checks')
        original_conflicts[cid]={f'{cid}:fact:{i}' for i,c in enumerate(original if isinstance(original,list) else [],1)
                                 if isinstance(c,dict) and c.get('relation')=='contradiction'}
    # Every accepted review is bound to an actual source sentence. Repair
    # untraceable target quotes for ordinary batch answers on that basis too.
    checked_candidates = [c for c in candidates if c['candidate_id'] not in failed_scope]
    reviews, fact_evidence_recovery = _recover_abstract_target_evidence(
        reviews, checked_candidates, chinese, english, lookup.keys() - failed_scope, usage, wrap_aliases)
    if fact_evidence_recovery:
        strict_scope.update(fact_evidence_recovery.get('semantic_candidate_ids', []))
        strict_scope.update(fid.rsplit(':fact:', 1)[0] for fid in fact_evidence_recovery['requested_fact_ids'])
    strict_scope.update(topic_reviews)
    resolved_ids=set((fact_evidence_recovery or {}).get('resolved_fact_ids',[]))
    mismatches, seen = [], {}
    local_comparisons={row['fact_id']:row for row in (fact_evidence_recovery or {}).get('localized_comparisons',[])}
    for row in local_comparisons.values():
        zh=row['direction']=='from_chinese'
        left,right=('中文','英文') if zh else ('英文','中文')
        source,target=row['source_quote'],row['target_quote']
        pair=(source,target) if zh else (target,source)
        signature=('comparison_needed',*pair)
        if signature not in seen:
            seen[signature]=len(mismatches)
            mismatches.append(dict(mismatch_type='comparison_needed',chinese_claim=pair[0],english_claim=pair[1],
                reason=f'{left}写到「{source}」，{right}对应句为「{target}」。该句未明确说明这一指标如何变化，请核对'))
    for review in reviews:
        try:
            candidate = lookup[review['candidate_id']]
            owned_scope = review['candidate_id'] in unresolved_scope | recovered_scope
            zh = candidate['direction'] == 'from_chinese'
            sources, targets = (chinese,english) if zh else (english,chinese)
            verdict = review.get('verdict')
            review['model_verdict'] = verdict
            if verdict not in {
                'equivalent','detail_difference','uncertain','core_omission','partial_omission','contradiction'
            }:
                raise ValueError('invalid abstract review verdict')
            if review['candidate_id'] in unresolved_scope:
                review['model_target_ids'] = review.get('target_ids')
                # This fresh review compared the real source with the complete
                # opposite abstract. The scope belongs to the task, not the LLM.
                review['target_ids'] = [] if verdict=='core_omission' else list(range(1,len(targets)+1))
            if review['candidate_id'] in unresolved_scope | recovered_scope and verdict!='uncertain':
                if not isinstance(review.get('fact_checks'),list) or not review['fact_checks']:
                    raise ValueError('recovered abstract review requires source-grounded fact evidence')
            tids = review.get('target_ids',candidate['target_ids'])
            if not isinstance(tids,list) or any(type(i) is not int or not 1 <= i <= len(targets) for i in tids):
                raise ValueError('invalid reviewed abstract target')
            target = ' '.join(targets[i-1] for i in tids)
            checks = review.get('fact_checks')
            previous_conflicts=original_conflicts[review['candidate_id']]
            rechecked_conflicts=bool(previous_conflicts) and previous_conflicts.issubset(resolved_ids)
            if not checks and review['candidate_id'] in topic_reviews:
                review['verdict']='uncertain'
                continue
            if verdict in {'equivalent','detail_difference'} and not checks:
                raise ValueError('abstract equivalence requires fact-level coverage evidence')
            if checks is not None:
                if not isinstance(checks,list) or not checks:
                    raise ValueError('invalid abstract fact coverage')
                missing = []
                conflicts = []
                uncertain_facts = []
                local_review=False
                invalid_checks = False
                for fact_index, check in enumerate(checks, 1):
                    try:
                        if not isinstance(check,dict):
                            raise ValueError('invalid abstract fact check')
                        quote = str(check.get('source_quote') or '').strip()
                        target_quote = str(check.get('target_quote') or '').strip()
                        relation = check.get('relation')
                        if not _grounded_abstract_quote(quote, [candidate['source_sentence']], wrap_aliases):
                            raise ValueError('abstract fact check has invalid source evidence: ' + repr(quote)[:200])
                        if relation not in ('covered','missing','contradiction','uncertain'):
                            raise ValueError('invalid abstract fact relation: ' + repr(relation)[:60])
                        if relation == 'covered' and not _grounded_abstract_quote(target_quote, targets, wrap_aliases):
                            raise ValueError('abstract fact check has untraceable target evidence')
                        if relation == 'contradiction':
                            if not _grounded_abstract_quote(target_quote, [targets[i-1] for i in tids], wrap_aliases):
                                raise ValueError('abstract conflict has no target evidence in aligned sentences')
                            conflicts.append((quote, target_quote) if zh else (target_quote, quote))
                        if relation == 'missing':
                            if target_quote:
                                raise ValueError('missing abstract fact cannot have target evidence')
                            missing.append(quote)
                        if relation == 'uncertain':
                            if f"{review['candidate_id']}:fact:{fact_index}" in local_comparisons:
                                local_review=True
                            else:
                                uncertain_facts.append(fact_index)
                    except (ValueError, TypeError, KeyError) as error:
                        invalid_checks = True
                        diagnostic = dict(candidate_id=review['candidate_id'], stage='fact_evidence', fact_index=fact_index, reason=str(error))
                        validation_diagnostics.append(diagnostic)
                        review.setdefault('validation_errors', []).append(diagnostic)
                if review['candidate_id'] in strict_scope and uncertain_facts:
                    validation_diagnostics.append(dict(candidate_id=review['candidate_id'],stage='fact_evidence',
                        fact_indices=uncertain_facts,reason='Some source facts remained uncertain after semantic review.'))
                if conflicts:
                    verdict = 'contradiction'
                    left, right = conflicts[0]
                    opposite_quote = right if zh else left
                    matching_targets = [i for i in tids if _grounded_abstract_quote(opposite_quote, [targets[i-1]], wrap_aliases)]
                    if len(matching_targets) == 1:
                        target = targets[matching_targets[0]-1]
                    review.update(verdict=verdict, missing_in=None,
                                  reason=f'中文写作「{left}」，英文写作「{right}」，对应事实表述不一致。')
                elif missing and (verdict != 'contradiction' or owned_scope or rechecked_conflicts):
                    verdict = 'partial_omission'
                    review.update(verdict=verdict,missing_in='english' if zh else 'chinese',
                                  reason=('英文摘要' if zh else '中文摘要')+'未对应说明：'+'；'.join(missing))
                elif invalid_checks or (review['candidate_id'] in strict_scope and uncertain_facts):
                    verdict = 'uncertain'
                    review['verdict'] = verdict
                elif local_review:
                    verdict='comparison_needed'
                    review.update(verdict=verdict,missing_in=None)
                elif (all(check['relation']=='covered' for check in checks)
                      and (verdict != 'contradiction' or owned_scope or rechecked_conflicts)
                      and (verdict != 'uncertain' or review['candidate_id'] not in strict_scope)):
                    verdict = 'equivalent'
                    review.update(verdict=verdict,missing_in=None)
                    if rechecked_conflicts:
                        review['model_target_ids']=tids
                        review['target_ids']=[i for i,s in enumerate(targets,1) if any(
                            _grounded_abstract_quote(c['target_quote'],[s],wrap_aliases) for c in checks)]
                        review['reason']='已在目标摘要中逐项找到对应的原文证据。'
                elif verdict=='contradiction' and review['candidate_id'] in topic_reviews:
                    verdict='uncertain'
                    review['verdict']=verdict
            if verdict not in {'core_omission','partial_omission','contradiction'}:
                continue
            reason = str(review.get('reason') or '').strip()
            if not reason or _dismisses_mismatch(reason):
                continue
            if verdict == 'contradiction' and not tids:
                continue
            source = sources[candidate['source_id']-1]
            kind = 'conflict' if verdict == 'contradiction' else ('missing_in_english' if zh else 'missing_in_chinese')
            if verdict == 'partial_omission':
                missing_in = review.get('missing_in')
                if missing_in not in {'chinese','english'}:
                    raise ValueError('partial abstract omission requires missing side')
                kind = 'missing_in_' + missing_in
            # A core omission cannot simultaneously be declared matched to target sentences.
            if verdict == 'core_omission' and tids:
                continue
            if kind == 'conflict':
                proof = _verify_abstract_counterpart(source, targets, wrap_aliases, usage)
                if not proof:
                    review['verdict'] = 'uncertain'
                    validation_diagnostics.append(dict(candidate_id=candidate['candidate_id'], stage='counterpart',
                        reason='Could not independently verify a corresponding translation for this conflict.'))
                    continue
                review['counterpart_verification'] = proof
                review['model_target_ids'] = tids
                ids = sorted({item['target_id'] for item in proof['evidence']})
                review['target_ids'] = ids
                target = ' '.join(targets[i-1] for i in ids)
                reason = review['reason'] = proof['reason']
                if proof['relation'] == 'covered':
                    review.update(verdict='equivalent', missing_in=None)
                    continue
                if proof['relation'] == 'missing':
                    kind = 'missing_in_english' if zh else 'missing_in_chinese'
                    review.update(verdict='partial_omission', missing_in='english' if zh else 'chinese')
                    reason = ('英文摘要' if zh else '中文摘要') + '未对应说明：' + proof['source_quote'] + '。' + reason
            row = dict(mismatch_type=kind, reason=reason,
                       chinese_claim=source if zh else target,
                       english_claim=target if zh else source)
            signature = (kind,row['chinese_claim'],row['english_claim'])
            if signature not in seen:
                seen[signature] = len(mismatches)
                mismatches.append(row)
            elif kind == 'conflict' and len(reason) < len(mismatches[seen[signature]]['reason']):
                mismatches[seen[signature]] = row
        except (ValueError, TypeError, KeyError) as error:
            diagnostic = dict(candidate_id=review.get('candidate_id'), stage='review_evidence', reason=str(error))
            validation_diagnostics.append(diagnostic)
            review['validation_status'] = 'unverified'
            review['validation_error'] = str(error)
            if review['candidate_id'] in unresolved_scope | recovered_scope:
                review['verdict'] = 'uncertain'
            continue
    mismatches.sort(key=lambda row: (row['mismatch_type']=='comparison_needed', row['mismatch_type']!='conflict'))
    for review in reviews:
        if review['candidate_id'] in strict_scope and review.get('verdict')=='uncertain':
            validation_diagnostics.append(dict(candidate_id=review['candidate_id'],stage='semantic_recovery',
                reason='The source-bound semantic check remained uncertain; no match was inferred.'))
    if alignment_repair and alignment_repair.get('fallback_mode'):
        alignment_repair['status'] = ('inconclusive_by_semantic_review' if validation_diagnostics
                                      else 'resolved_by_semantic_review')
    findings = []
    for index,row in enumerate(mismatches[:3],1):
        anchors,evidence = _abstract_issue_anchors(ir,facts,row)
        local_hint=row['mismatch_type']=='comparison_needed'
        findings.append(dict(finding_id=f'{rule_id}_{index}',rule_id=rule_id,
            **({'severity':'info'} if local_hint else {}),
            message=_abstract_mismatch_summary([row]),
            suggestion=('请核对两侧关于该指标的原句，确认是否需要在对应句中明确写出其变化。'
                        if local_hint else
                        '请结合正文核实该处差异，再调整对应摘要，使两种语言准确表达同一内容。'),
            anchors=anchors,evidence=evidence,location=anchors[0]['location'] if anchors else None))
    only_hints=bool(findings) and all(f.get('severity')=='info' for f in findings)
    return dict(rule_run_id=f'run_{rule_id}',rule_id=rule_id,severity='info' if only_hints else 'warning',
        execution_status='completed',evidence_mode='derived',
        outcome='issues_found' if findings else ('inconclusive' if validation_diagnostics else 'passed'),
        message=('中英文摘要有尚未核实的内容。报告仅列出已核实的结果。'
                 if validation_diagnostics else None),findings=findings,model_usage=usage,
        params=dict(comparison_mode='full_sentence_alignment_v5.5',alignment=alignment,
                    **({'alignment_repair': alignment_repair} if alignment_repair else {}),
                    **({'raw_alignment': raw_alignment} if alignment_repair and alignment_repair.get('fallback_mode') else {}),
                    **({'review_recovery': review_recovery} if review_recovery else {}),
                    **({'raw_review_batch': raw_review_response} if review_recovery else {}),
                    **({'fact_evidence_recovery': fact_evidence_recovery} if fact_evidence_recovery else {}),
                    candidate_reviews=reviews,raw_candidate_reviews=raw_reviews,
                    validation_incomplete=bool(validation_diagnostics),
                    validation_diagnostics=validation_diagnostics,mismatches=mismatches[:3]))


def _run_semantic_rule(ir, facts, rule_id, run_id=None, on_chunk_complete=None, typo_workers=None):
    with billing_rule(rule_id):
        return _run_semantic_rule_impl(ir, facts, rule_id, run_id, on_chunk_complete, typo_workers)


def _run_semantic_rule_impl(ir, facts, rule_id, run_id=None, on_chunk_complete=None, typo_workers=None):
    if rule_id == TYPO_RULE:
        options = {}
        if on_chunk_complete:
            options['on_chunk_complete'] = on_chunk_complete
        if typo_workers is not None:
            options['max_workers'] = typo_workers
        return run_typo_rule_from_ir(ir, **options)
    if rule_id == NUMERIC_RULE:
        return run_numeric_consistency_rule(ir, run_id=run_id)
    if rule_id == 'bilingual_abstract_consistency_check' and facts.get('chinese_abstract') and facts.get('english_abstract'):
        return _run_aligned_abstract(ir, facts)
    prompt = prompt_for(rule_id, facts)
    if prompt is None:
        return {
            "rule_run_id": f"run_{rule_id}",
            "rule_id": rule_id,
            "severity": "warning",
            "params": None,
            "execution_status": "completed",
            "evidence_mode": "derived",
            "outcome": "inconclusive",
            "message": "未能从 Paper Model 中同时识别中英文摘要或关键词。",
            "findings": [],
        }
    params = None
    usage = {}
    stage = 'keyword-comparison'
    try:
        payload, usage = _request_keyword_json(prompt, facts)
        outcome = str(payload.get("outcome", "inconclusive")).lower()
        if outcome == 'inconsistent':
            stage = 'keyword-review'
            initial = payload
            payload, used = _review_keyword_mismatch(facts)
            usage = _combined_usage(usage, used)
            params = {'comparison_mode':'keyword_evidence_review_v1','initial_assessment':initial,
                      'review':payload,'terminology_context':facts.get('terminology_context') or []}
            outcome = payload['outcome']
    except (ModelOutputTruncated, KeywordCoverageIncomplete) as error:
        return {
            'rule_run_id': f'run_{rule_id}', 'rule_id': rule_id, 'severity': 'warning',
            'params': {'incomplete_coverage': {'stage': stage, 'completed': 0, 'total': 1}},
            'execution_status': 'completed', 'evidence_mode': 'derived',
            'outcome': 'inconclusive', 'message': '中英文关键词未完成全部核对，暂无法确认对应关系。',
            'findings': [], 'model_usage': _combined_usage(usage, error.known_model_usage),
        }
    except Exception as error:
        if usage:
            error.known_model_usage = _combined_usage(usage, getattr(error, 'known_model_usage', {}))
        raise
    findings = []
    if outcome == "inconsistent":
        abstract = rule_id.endswith("abstract_consistency_check")
        anchors, evidence = _anchors_and_evidence(facts, "abstract" if abstract else "keywords", ir)
        primary_location = anchors[0]["location"] if anchors else None
        findings.append({
            "finding_id": f"{rule_id}_1",
            "rule_id": rule_id,
            "message": _chinese_summary(payload.get("summary"), abstract),
            "suggestion": (
                "请依据下方中文摘要和英文摘要原文，定位研究对象、方法、数据、结果或结论的具体差异，并只对不一致的一侧作最小修改。"
                if abstract else
                "请依据下方中英文关键词原文，逐项核对语义对应关系；对不对应项进行补齐、删除或修正，不要仅按数量调整。"
            ),
            "location": primary_location,
            "anchors": anchors,
            "evidence": evidence,
        })
    return {
        "rule_run_id": f"run_{rule_id}",
        "rule_id": rule_id,
        "severity": "warning",
        "params": params,
        "execution_status": "completed",
        "evidence_mode": "derived",
        "outcome": "issues_found" if findings else (
            "inconclusive" if outcome == "inconclusive" else "passed"
        ),
        "message": str(payload.get("summary")) if outcome == "inconclusive" else None,
        "findings": findings,
        "model_usage": usage,
    }


def run(pdf: Path, rule_ids: list[str], run_id=None, on_rule_complete=None,
        allow_incomplete_structure=False, on_work_progress=None, typo_workers=None) -> dict[str, Any]:
    ir = build_paper(pdf, include_citations=False,
                     allow_incomplete_structure=allow_incomplete_structure)
    facts = extract_bilingual_facts(ir) if any(rule in BILINGUAL_RULES for rule in rule_ids) else {}
    if facts:
        from bilingual_terminology_context import retrieve_terminology_context
        facts['terminology_context'] = retrieve_terminology_context(ir, facts)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_run_semantic_rule, ir, facts, rule, run_id,
                               *([on_work_progress, typo_workers] if rule == TYPO_RULE
                                 and (on_work_progress or typo_workers is not None) else [])): index
                   for index, rule in enumerate(rule_ids)}
        runs = [None] * len(rule_ids)
        for future in as_completed(futures):
            try:
                completed = future.result()
            except Exception as error:
                rule_id = rule_ids[futures[future]]
                completed = {
                    'rule_id': rule_id, 'rule_run_id': f'run_{rule_id}', 'severity': 'warning',
                    'execution_status': 'error', 'evidence_mode': 'unsupported',
                    'outcome': 'inconclusive', 'findings': [],
                    'params': {'technical_failure': str(error)[:300]},
                    'message': public_failure_message(error),
                }
                if hasattr(error, 'alignment_repair'):
                    completed['params']['alignment_repair'] = error.alignment_repair
                if hasattr(error, 'known_model_usage'):
                    completed['model_usage'] = error.known_model_usage
                if hasattr(error, 'review_recovery'):
                    completed['params']['review_recovery'] = error.review_recovery
                if hasattr(error, 'raw_alignment'):
                    completed['params']['raw_alignment'] = error.raw_alignment
                if hasattr(error, 'raw_review_batch'):
                    completed['params']['raw_review_batch'] = error.raw_review_batch
            runs[futures[future]] = completed
            if on_rule_complete:
                on_rule_complete(completed)
    finding_count = sum(len(item["findings"]) for item in runs)
    return {
        "type": "paper_lint",
        "paper_title": "上传论文",
        "ruleset": {
            "id": "repo-paper-model-bilingual",
            "name": "仓库 Paper Model 双语语义规则",
            "version_number": 1,
            "version_label": "repo paper_compiler",
        },
        "rule_runs": runs,
        "summary": {
            "rule_count": len(runs),
            "completed_rule_count": sum(item.get("execution_status") == "completed" for item in runs),
            "unsupported_rule_count": sum(item.get("execution_status") == "unsupported" for item in runs),
            "error_rule_count": sum(item.get("execution_status") == "error" for item in runs),
            "issue_rule_count": sum(bool(item["findings"]) for item in runs),
            "finding_count": finding_count,
            "error_finding_count": 0,
            "warning_finding_count": finding_count,
            "info_finding_count": 0,
            "derived_rule_count": len(runs),
        },
    }


def main() -> None:
    args = parse_args()
    unknown = [rule for rule in args.rule if rule not in BILINGUAL_RULES and rule not in {TYPO_RULE, NUMERIC_RULE}]
    if unknown:
        raise RuntimeError(f"未知双语语义规则：{unknown[0]}")
    progress_lock = Lock()
    def publish_event(event):
        with progress_lock:
            print(json.dumps(event, ensure_ascii=True), flush=True)
    def publish(completed):
        publish_event({'type': 'paper_lint_rule_complete', 'rule_run': completed})
    def work_progress(completed):
        publish_event({'type': 'paper_lint_chunk_complete', 'task_id': args.run_id,
                       'rule_id': TYPO_RULE, 'execution_status': 'completed', **completed})
    result = run(args.pdf, args.rule, run_id=args.run_id,
                 on_rule_complete=publish if args.progress_jsonl else None,
                 allow_incomplete_structure=args.allow_incomplete_structure,
                 on_work_progress=work_progress if args.progress_jsonl and args.run_id else None,
                 typo_workers=args.typo_workers)
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True))
        raise SystemExit(1)
