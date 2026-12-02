import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import run_bilingual_semantic_lint as lint


@pytest.mark.parametrize('case', ['shifted', 'reordered-conflict', 'unverified', 'split', 'missing'])
def test_report_checks_the_source_against_all_target_sentences(monkeypatch, case):
    zh = '响应时间限制了优化方法。'
    en = ['The network supports multipath routing.', 'Response time limits the optimization method.']
    if case == 'reordered-conflict':
        en[1] = 'Response time never limits the optimization method.'
    elif case == 'split':
        en[1:] = ['The optimization method has a constraint.', 'That constraint is response time.']
    elif case == 'missing':
        en[1] = 'Optimization methods are evaluated.'
    alignment = dict(from_chinese=[dict(source_id=1, target_ids=[1], status='conflict')],
                     from_english=[dict(source_id=i, target_ids=[1], status='matched') for i in range(1, len(en)+1)])
    independent = []

    def model(messages, **options):
        prompt = messages[0]['content']
        if prompt.startswith('独立核对摘要原句。'):
            assert options == dict(response_contract='abstract-counterpart', target_count=len(en))
            packet = json.loads(prompt.split('\n')[-1])
            independent.append(packet)
            assert packet == dict(source_sentence=zh, target_sentences=en)
            ids = [1] if case == 'unverified' else list(range(2, len(en)+1))
            relation = {'reordered-conflict': 'contradiction', 'missing': 'missing'}.get(case, 'covered')
            evidence = [dict(target_id=i, quote=en[i-1]) for i in ids]
            if case == 'unverified':
                evidence[0]['quote'] = en[1]  # genuine quote attached to the wrong ID
            return dict(relation=relation, source_quote=zh, evidence=evidence,
                        reason='在同一方法和响应时间条件下核查了约束是否存在。'), {}
        if '\n候选：\n' in prompt:
            jobs = json.loads(prompt.split('\n候选：\n')[-1])
            return {'reviews': [dict(candidate_id=j['candidate_id'], verdict='contradiction' if
                j['direction']=='from_chinese' else 'detail_difference', target_ids=[1],
                reason='具体表述有差异。', fact_checks=[dict(source_quote=j['source_sentence'],
                relation='contradiction' if j['direction']=='from_chinese' else 'covered',
                target_quote=en[0] if j['direction']=='from_chinese' else zh)]) for j in jobs]}, {}
        return alignment, {}

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=zh, english_abstract=' '.join(en)))
    if case == 'reordered-conflict':
        assert [(r['mismatch_type'], r['english_claim']) for r in result['params']['mismatches']] == [('conflict', en[1])]
    elif case == 'missing':
        assert [r['mismatch_type'] for r in result['params']['mismatches']] == ['missing_in_english']
    elif case == 'unverified':
        assert result['outcome'] == 'inconclusive' and not result['findings']
    else:
        assert result['outcome'] == 'passed' and not result['findings']
    assert len(independent) == (2 if case == 'unverified' else 1)
