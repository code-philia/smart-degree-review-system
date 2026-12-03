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


@pytest.mark.parametrize('relation', ['covered', 'uncertain'])
def test_independent_review_gets_same_unit_measurement_hints_without_inferred_verdict(monkeypatch, relation):
    source = 'Treatment B had the highest total biomass at 977.04 g tree⁻¹, 30.7% above the control.'
    targets = [
        '水湿土部分总生物量差异系基于固定根体积乘数得出。',
        '另一试验的生物量为977.04 kg/株，比对照高30.7%。',
        '处理B的总生物量最高，为977.04 g/株，比对照高30.7%。',
        '未处理样地共有977.04个单位，生物量下降30.7%。',
    ]
    calls = []

    def model(messages, **options):
        packet = json.loads(messages[0]['content'].split('\n')[-1])
        calls.append(packet)
        assert packet['target_sentences'] == targets
        if packet.get('measurement_target_ids') != [3] or relation == 'uncertain':
            return dict(relation='uncertain', source_quote=source, evidence=[], reason='需要进一步核实。'), {}
        return dict(relation='covered', source_quote=source, evidence=[dict(target_id=3, quote=targets[2])],
                    reason='同一处理的总生物量和相对对照的增幅均对应。'), {}

    monkeypatch.setattr(lint, 'request_json', model)
    proof = lint._verify_abstract_counterpart(source, targets, {}, {})
    if relation == 'covered':
        assert proof is not None and proof['evidence'] == [dict(target_id=3, quote=targets[2])]
    else:
        assert proof is None and len(calls) == 2
