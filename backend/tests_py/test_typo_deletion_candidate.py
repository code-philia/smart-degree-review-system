"""A real discovery deletion proposal must reach candidate review, not fail coverage."""
import io
import json
from types import SimpleNamespace

import pytest

from test_semantic_response_cache import semantic


# From the failed SiliconFlow r4-c32/task-10 discovery and its format retry.
DELETION = dict(original='的', corrected='',
                context='请求标识符的用于为每个业务请求分配全局唯一的身份标识。',
                reason='“请求标识符的用于”中“的”为多余助词，造成结构错误，应删除。')


def test_deletion_candidate_is_complete_discovery_but_not_a_publishable_replacement(semantic):
    module, calls, response, _ = semantic
    response['choices'][0]['message']['content'] = json.dumps({'errors': [DELETION]})
    result, used = module.request_json([{'role': 'user', 'content': DELETION['context']}],
                                      response_contract='typo-discovery')
    assert result == {'errors': [DELETION]}
    assert used == {'input_tokens': 12, 'output_tokens': 7}
    assert len(calls) == 1
    assert module._single_cjk_replacement('的', '') is None
    _, cached = module.request_json([{'role': 'user', 'content': DELETION['context']}],
                                    response_contract='typo-discovery')
    assert cached == {'input_tokens': 0, 'output_tokens': 0} and len(calls) == 1


@pytest.mark.parametrize('with_valid_candidate', [False, True])
def test_deletion_is_reviewed_and_rejected_without_losing_valid_candidate_or_chunk(semantic, monkeypatch,
                                                                                 with_valid_candidate):
    module, _, _, _ = semantic
    valid = dict(original='表名', corrected='表明', context='实验表名有效。', reason='“表名”应为“表明”。')
    rows = [DELETION] + ([valid] if with_valid_candidate else [])
    calls = []

    def opened(request, **kwargs):
        payload = json.loads(request.data)
        prompt = payload['messages'][0]['content']
        calls.append(prompt)
        if len(calls) == 1:
            content = {'errors': rows}
        elif '候选字段复核器' in prompt:
            assert DELETION['context'] in prompt
            content = {'accepted': False, 'reason': '删除助词不属于单汉字替换。'}
        else:
            assert with_valid_candidate and '候选复核器' in prompt and valid['context'] in prompt
            content = {'accepted': True, 'reason': '确认“名”应为“明”。'}
        return io.BytesIO(json.dumps({'choices': [{'finish_reason': 'stop',
            'message': {'content': json.dumps(content)}}],
            'usage': {'prompt_tokens': 12, 'completion_tokens': 7}}).encode())

    monkeypatch.setattr(module.urllib.request, 'build_opener', lambda *a: SimpleNamespace(open=opened))
    monkeypatch.setattr(module, '_native_typo_input', lambda ir: (ir, None))
    text = DELETION['context'] + valid['context']
    monkeypatch.setattr(module, '_body_chunks', lambda ir, size: [{'model_text': text,
        'segments': [dict(start=0, end=len(text), page=21, bbox=[10, 10, 50, 20])]}])
    progress = []
    result = module.run_typo_rule_from_ir({}, max_workers=1, on_chunk_complete=progress.append)
    assert result['execution_status'] == 'completed'
    assert result['params']['completed_chunk_count'] == 1
    assert result['params']['failed_chunk_indices'] == []
    assert 'technical_failure' not in result['params']
    assert len(progress) == 1
    assert len(calls) == 2 + int(with_valid_candidate)
    assert result['model_usage'] == {'input_tokens': 12 * len(calls), 'output_tokens': 7 * len(calls)}
    assert len(result['findings']) == int(with_valid_candidate)
    if with_valid_candidate:
        assert result['findings'][0]['suggestion'] == '明'
        assert result['findings'][0]['location']['page_number'] == 21


@pytest.mark.parametrize('field,value', [('original', ''), ('context', ''), ('reason', ''),
                                        ('corrected', None), ('corrected', 0), ('corrected', '  ')])
def test_other_malformed_discovery_fields_still_fail_schema(field, value):
    from paper_compiler.semantic_cache import SemanticResponseCache
    assert not SemanticResponseCache.reusable({'errors': [{**DELETION, field: value}]}, 'typo-discovery')


def test_empty_accepted_repair_is_still_invalid():
    from paper_compiler.semantic_cache import SemanticResponseCache
    assert not SemanticResponseCache.reusable({'accepted': True, 'original': '的', 'corrected': '',
                                               'reason': '删除'}, 'typo-fields')
