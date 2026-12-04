from collections import Counter
import io
import json
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

import run_bilingual_semantic_lint as lint
from paper_compiler.timeout_recovery import ReadTimeoutExhausted
from test_semantic_response_cache import semantic


FIRST = '实验表名有效。'
SECOND = '系统布署完成。'
FIRST_ROW = dict(original='表名', corrected='表明', context=FIRST, reason='用字错误')
SECOND_ROW = dict(original='布', corrected='布', context=SECOND, reason='部署的部误写为布')
USAGE = {'input_tokens': 10, 'output_tokens': 2}


def set_chunks(monkeypatch, *texts, module=lint):
    monkeypatch.setattr(module.time, 'sleep', lambda seconds: None)
    monkeypatch.delenv('SJTU_API_RESPONSE_CACHE_DIR', raising=False)
    monkeypatch.setattr(module, '_native_typo_input', lambda ir: (ir, None))
    monkeypatch.setattr(module, '_body_chunks', lambda ir, size: [
        {'model_text': text, 'segments': [{'start': 0, 'end': len(text), 'page': index + 1}]}
        for index, text in enumerate(texts)])


def temporary_failure():
    error = HTTPError('https://example.invalid', 503, 'Service Unavailable', {}, None)
    error.known_model_usage = {'input_tokens': 3, 'output_tokens': 1}
    return error


def test_recovers_only_unfinished_chunk_field_or_review_without_cached_answers(monkeypatch):
    clean = '正文说明。'
    set_chunks(monkeypatch, clean, FIRST + SECOND)
    calls = Counter()
    progress = []

    def request(messages, *, response_contract):
        prompt = messages[0]['content']
        if response_contract == 'typo-discovery':
            target = clean if prompt.endswith(clean) else FIRST + SECOND
            answer = {'errors': [] if target == clean else [FIRST_ROW, SECOND_ROW]}
        else:
            target = FIRST if '表【名】有效' in prompt else SECOND
            answer = {'accepted': True, 'reason': '核对原句确认该字误用'}
            if response_contract == 'typo-fields':
                answer.update(original='布', corrected='部')
        key = (response_contract, target)
        calls[key] += 1
        if calls[key] == 1 and target in (FIRST + SECOND, SECOND):
            raise temporary_failure()
        return answer, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    result = lint.run_typo_rule_from_ir({}, max_workers=1, on_chunk_complete=progress.append)

    assert result['execution_status'] == 'completed'
    assert [row['suggestion'] for row in result['findings']] == ['明', '部']
    assert [row['chunk_index'] for row in progress] == [0, 1]
    assert calls == {('typo-discovery', clean): 1, ('typo-discovery', FIRST + SECOND): 2,
                     ('typo-review', FIRST): 1, ('typo-fields', SECOND): 2, ('typo-review', SECOND): 2}
    assert result['model_usage'] == {'input_tokens': 59, 'output_tokens': 13}


@pytest.mark.parametrize('recovers', [True, False])
def test_transient_discovery_retains_partial_candidates_for_verification(monkeypatch, recovers):
    set_chunks(monkeypatch, FIRST)
    attempts = 0

    def request(messages, *, response_contract):
        nonlocal attempts
        if response_contract == 'typo-review':
            return {'accepted': True, 'reason': '确认用字错误'}, USAGE
        attempts += 1
        if attempts == 1 or not recovers:
            error = temporary_failure()
            if attempts == 1:
                error.partial_typo_result = {'errors': [FIRST_ROW]}
            raise error
        return {'errors': []}, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    result = lint.run_typo_rule_from_ir({}, max_workers=1)

    assert attempts == (2 if recovers else 3)
    assert [row['suggestion'] for row in result['findings']] == ['明']
    assert result['execution_status'] == ('completed' if recovers else 'error')
    assert result['params']['failed_chunk_indices'] == ([] if recovers else [0])
    assert result['model_usage'] == ({'input_tokens': 23, 'output_tokens': 5} if recovers
                                     else {'input_tokens': 19, 'output_tokens': 5})


def test_read_timeout_split_retries_only_interrupted_child(monkeypatch):
    set_chunks(monkeypatch, FIRST + SECOND)
    calls = Counter()

    def request(messages, *, response_contract):
        text = messages[0]['content'].split('目标段落：\n')[-1]
        calls[text] += 1
        if text == FIRST + SECOND:
            raise ReadTimeoutExhausted('read timed out')
        if text == SECOND and calls[text] == 1:
            raise temporary_failure()
        return {'errors': []}, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    result = lint.run_typo_rule_from_ir({}, max_workers=1)

    assert result['outcome'] == 'passed'
    assert result['params']['timeout_split_chunk_indices'] == [0]
    assert calls == {FIRST + SECOND: 1, FIRST: 1, SECOND: 2}
    assert result['model_usage'] == {'input_tokens': 23, 'output_tokens': 5}


@pytest.mark.parametrize('status, failed_attempts', [(503, 3), (401, 1)])
def test_failed_review_keeps_completed_chunk_and_confirmed_sibling(semantic, monkeypatch, status, failed_attempts):
    module, _, _, _ = semantic
    clean = '正文说明。'
    set_chunks(monkeypatch, clean, FIRST + SECOND, module=module)
    calls = Counter()
    progress = []

    def opened(request, **kwargs):
        prompt = json.loads(request.data)['messages'][0]['content']
        if '候选复核器' in prompt:
            target = FIRST if '表【名】有效' in prompt else SECOND
            calls[('review', target)] += 1
            if target == SECOND:
                raise HTTPError(request.full_url, status, 'model error', {}, io.BytesIO())
            answer = {'accepted': True, 'reason': '确认用字错误'}
        else:
            target = clean if prompt.endswith(clean) else FIRST + SECOND
            calls[('discovery', target)] += 1
            answer = {'errors': [] if target == clean else
                      [FIRST_ROW, {**SECOND_ROW, 'corrected': '部'}]}
        return io.BytesIO(json.dumps({
            'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(answer)}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 2}
        }).encode())

    monkeypatch.setattr(module.urllib.request, 'build_opener', lambda *args: SimpleNamespace(open=opened))
    result = module.run_typo_rule_from_ir({}, max_workers=1, on_chunk_complete=progress.append)

    assert result['execution_status'] == 'error' and result['outcome'] == 'inconclusive'
    assert result['params']['chunk_count'] == 2 and result['params']['completed_chunk_count'] == 1
    assert result['params']['failed_chunk_indices'] == [1]
    assert [row['chunk_index'] for row in progress] == [0]
    assert [row['suggestion'] for row in result['findings']] == ['明']
    assert calls == {('discovery', clean): 1, ('discovery', FIRST + SECOND): 1,
                     ('review', FIRST): 1, ('review', SECOND): failed_attempts}
    assert result['model_usage'] == {'input_tokens': 30, 'output_tokens': 6}
