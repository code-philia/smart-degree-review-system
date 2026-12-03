import io
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_semantic_response_cache import semantic


sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import run_bilingual_semantic_lint as lint


KEYWORD_RULE = 'bilingual_keywords_correspondence_check'
USAGE = {'input_tokens': 11, 'output_tokens': 7}
MATCHING_KEYWORDS = {
    'outcome': 'consistent', 'summary': '关键词语义对应', 'pairs': [[1, 1, True, '译名对应'], [2, 2, True, '概念对应']],
    'missing_english': [], 'missing_chinese': [],
}


def keyword_facts():
    return {
        'chinese_keywords': {'values': ['图数据库', '递归路径']},
        'english_keywords': {'values': ['Graph Database', 'Recursive Path']},
        'chinese_abstract': '本文研究递归路径。',
        'english_abstract': 'We study recursive paths.',
    }


def model_responses(module, monkeypatch, responses):
    calls = []

    def opened(request, *, timeout):
        calls.append(json.loads(request.data))
        finish_reason, content = next(responses)
        return io.BytesIO(json.dumps({
            'choices': [{'finish_reason': finish_reason, 'message': {'content': content}}],
            'usage': {'prompt_tokens': 11, 'completion_tokens': 7},
        }).encode())

    monkeypatch.setattr(module.urllib.request, 'build_opener', lambda *args: SimpleNamespace(open=opened))
    return calls


@pytest.mark.parametrize('first_content', ['{"outcome":"consistent"}', '{"outcome":"consist'])
def test_keyword_truncation_retries_with_grounded_indices(semantic, monkeypatch, first_content):
    module, _, _, _ = semantic
    calls = model_responses(module, monkeypatch, iter([('length', first_content), ('stop', MATCHING_KEYWORDS)]))

    result = module._run_semantic_rule({}, keyword_facts(), KEYWORD_RULE)

    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'passed'
    assert result['model_usage'] == {'input_tokens': 22, 'output_tokens': 14}
    assert len(calls) == 2
    retry_prompt = calls[1]['messages'][0]['content']
    assert '[1,1,true,' in retry_prompt
    assert all(term in retry_prompt for term in ('图数据库', '递归路径', 'Graph Database', 'Recursive Path'))


@pytest.mark.parametrize(('finish_reason', 'pairs'), [
    ('length', MATCHING_KEYWORDS['pairs']),
    ('stop', [[1, 1, True, '译名对应']]),
    ('stop', [[1, 1, True, '译名对应'], [1, 1, False, '概念不同'], [2, 2, True, '概念对应']]),
    ('stop', [[1, 1, True, '译名对应'], [2, 9, True, '编造索引']]),
    ('stop', [[True, 1, True, '无效索引'], [2, 2, True, '概念对应']]),
])
def test_keyword_exhausted_retry_reports_incomplete_coverage(semantic, monkeypatch, finish_reason, pairs):
    module, _, _, _ = semantic
    initial = {'outcome': 'inconsistent', 'summary': '初审发现差异'}
    truncated_review = {'outcome': 'consistent'}
    calls = model_responses(module, monkeypatch, iter([
        ('stop', initial), ('length', truncated_review), (finish_reason, {**MATCHING_KEYWORDS, 'pairs': pairs}),
    ]))

    result = module._run_semantic_rule({}, keyword_facts(), KEYWORD_RULE)

    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'inconclusive'
    assert result['findings'] == []
    assert result['params']['incomplete_coverage'] == {'stage': 'keyword-review', 'completed': 0, 'total': 1}
    assert result['model_usage'] == {'input_tokens': 33, 'output_tokens': 21}
    assert len(calls) == 3


def test_keyword_review_reconstructs_verified_mismatch(semantic, monkeypatch):
    module, _, _, _ = semantic
    initial = {'outcome': 'inconsistent', 'summary': '初审发现差异'}
    review = {
        **MATCHING_KEYWORDS,
        'outcome': 'inconsistent',
        'summary': '英文缺少递归路径',
        'pairs': [[1, 1, True, '图数据库术语对应'], [2, None, False, '英文未列递归路径']],
        'missing_english': [2],
        'missing_chinese': [2],
    }
    model_responses(module, monkeypatch, iter([('stop', initial), ('length', {}), ('stop', review)]))

    result = module._run_semantic_rule({}, keyword_facts(), KEYWORD_RULE)

    assert result['outcome'] == 'issues_found'
    assert result['params']['review']['missing_english'] == ['递归路径']
    assert result['params']['review']['pairs'][0]['english'] == 'Graph Database'
    assert result['model_usage'] == {'input_tokens': 33, 'output_tokens': 21}


@pytest.mark.parametrize('content', ['{"findings":[]}', '{"findings":['])
def test_observed_request_marks_all_truncated_outputs(semantic, content):
    module, _, response, _ = semantic
    response['choices'][0].update(finish_reason='length', message={'content': content})

    with pytest.raises(ValueError) as failure:
        module.request_json([{'role': 'user', 'content': '数字核对'}], observer=lambda *_: None)

    assert getattr(failure.value, 'output_truncated', False)
    assert failure.value.known_model_usage == {'input_tokens': 12, 'output_tokens': 7}


def test_compact_numeric_transport_keeps_observer_and_limits_thinking(semantic):
    module, calls, _, _ = semantic
    events = []
    result, usage = module.request_json([{'role': 'user', 'content': '简短数字定位'}],
                                       observer=lambda kind, _: events.append(kind), _compact=True)

    assert result == {'findings': []}
    assert usage == {'input_tokens': 12, 'output_tokens': 7}
    assert calls[0]['chat_template_kwargs'] == {'thinking': False}
    assert 'raw_response' in events


def typo_chunks(monkeypatch, *chunk_parts):
    def chunk(parts):
        segments = []
        start = 0
        for page, part in enumerate(parts, 1):
            end = start + len(part)
            segments.append({'start': start, 'end': end, 'page': page})
            start = end
        return {'model_text': ''.join(parts), 'segments': segments}

    monkeypatch.setattr(lint, '_native_typo_input', lambda ir: (ir, None))
    monkeypatch.setattr(lint, '_body_chunks', lambda ir, size: [chunk(parts) for parts in chunk_parts])


def test_repeated_typo_quote_is_verified_at_each_exact_occurrence(monkeypatch):
    typo_chunks(monkeypatch, ['确认数据库表名保持原称。', '对照实验表名机制有效。'])

    def request(messages, *, response_contract):
        if response_contract == 'typo-discovery':
            return {'errors': [{'original': '表名', 'corrected': '表明', 'context': '表名', 'reason': '同音误写'}]}, USAGE
        content = messages[0]['content']
        source = content.split('目标段落：', 1)[-1].split('\n候选原字：', 1)[0]
        offset = int(re.search(r'目标原字是目标段落第 (\d+) 个字符', content).group(1)) - 1
        assert source[offset] == '名'
        assert source[:offset] + '【名】' + source[offset + 1:] in content
        accepted = source[offset - 3:offset] == '实验表'
        return {'accepted': accepted, 'reason': '根据所标原字和句子判断'}, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    progress = []
    result = lint.run_typo_rule_from_ir({}, max_workers=1, on_chunk_complete=progress.append)

    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'issues_found'
    assert result['params']['completed_chunk_count'] == 1
    assert [finding['location']['page_number'] for finding in result['findings']] == [2]
    assert [event['chunk_index'] for event in progress] == [0]
    assert result['model_usage'] == {'input_tokens': 33, 'output_tokens': 21}


def test_ambiguous_typo_budget_preserves_verified_findings_and_reports_partial_coverage(monkeypatch):
    unique = '深度模形经过改进。'
    repeated = '表名。' * 31
    typo_chunks(monkeypatch, [repeated + unique], ['研究目标已经实现。'])

    def request(messages, *, response_contract):
        content = messages[0]['content']
        if response_contract == 'typo-discovery':
            return {'errors': [
                {'original': '名', 'corrected': '明', 'context': '表名', 'reason': '同音误写'},
                {'original': '形', 'corrected': '型', 'context': unique, 'reason': '模型误写'},
            ] if content.endswith(repeated + unique) else []}, USAGE
        assert unique in content
        return {'accepted': True, 'reason': '明确用字错误'}, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    progress = []
    result = lint.run_typo_rule_from_ir({}, max_workers=1, on_chunk_complete=progress.append)

    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'inconclusive'
    assert result['params']['incomplete_coverage'] == {'stage': 'typo-highlight', 'completed': 1, 'total': 2}
    assert result['params']['failed_chunk_indices'] == [0]
    assert [finding['suggestion'] for finding in result['findings']] == ['型']
    assert [event['chunk_index'] for event in progress] == [1]
    assert result['model_usage'] == {'input_tokens': 33, 'output_tokens': 21}



def test_keyword_retry_covers_duplicate_source_terms_by_position(semantic, monkeypatch):
    module, _, _, _ = semantic
    facts = keyword_facts()
    facts['chinese_keywords']['values'].append('图数据库')
    model_responses(module, monkeypatch, iter([('length', {}), ('stop', MATCHING_KEYWORDS)]))

    result = module._run_semantic_rule({}, facts, KEYWORD_RULE)

    assert result['outcome'] == 'inconclusive'
    assert result['params']['incomplete_coverage']['stage'] == 'keyword-comparison'


def test_duplicate_ambiguous_discoveries_do_not_spend_coverage_budget_again(monkeypatch):
    typo_chunks(monkeypatch, ['表名有待核对。', '重复的表名需要修正。'])
    reviews = 0

    def request(messages, *, response_contract):
        nonlocal reviews
        if response_contract == 'typo-discovery':
            return {'errors': [
                {'original': '表名', 'corrected': '表明', 'context': '表名', 'reason': f'候选 {index}'}
                for index in range(6)
            ]}, USAGE
        reviews += 1
        return {'accepted': False, 'reason': '数据库术语，保留原字'}, USAGE

    monkeypatch.setattr(lint, 'request_json', request)
    result = lint.run_typo_rule_from_ir({}, max_workers=1)

    assert result['outcome'] == 'passed'
    assert result['params']['completed_chunk_count'] == 1
    assert reviews == 2
