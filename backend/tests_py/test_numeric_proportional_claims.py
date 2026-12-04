import pytest

import numeric_consistency as numeric


def test_explicit_proof_length_comparison_admits_each_exact_ratio():
    text = '安全级别为128比特。方案的证明长度分别为Groth16 的1/2与1 / 3。'

    candidates, _ = numeric.numeric_candidates(text)

    assert [(row['abstract_span_id'], row['value'], row['source_text']) for row in candidates] == [
        ('a2', '1/2', '1/2'),
        ('a2', '1/3', '1 / 3'),
    ]
    assert all(text[row['start']:row['end']] == row['source_text'] for row in candidates)


@pytest.mark.parametrize('text', [
    '使用Pass@1/2评估模型C-16。',
    '实验日期为2026/12/4。',
    '计算开销为参考方案的2026/12/4。',
    '列出第1/2章和安全等级128比特。',
    '算法引用Groth16，第1/2项是转换方法。',
])
def test_identifiers_and_unasserted_fractions_do_not_create_proportional_results(text):
    candidates, _ = numeric.numeric_candidates(text)

    assert not any(row.get('normalization') == 'source-proportion/1.0' for row in candidates)


@pytest.mark.parametrize(('target', 'native_source', 'reason', 'expected'), [
    ('证明长度为基线方案的1/2', '其长度仅约为基线方案的一半。', '并非精确的1/2，数值量级相同。', 'inconclusive'),
    ('证明长度约为基线方案的1/2', '其长度仅约为基线方案的一半。', '并非精确的1/2，数值量级相同。', 'consistent'),
    ('证明长度为基线方案的1/2', '其长度为基线方案的1/2。', '结果直接支持1/2；另一实验条件下并非精确的1/3。', 'consistent'),
])
def test_relative_ratio_model_cannot_confirm_an_admittedly_inexact_fraction(target, native_source, reason, expected):
    row = {'declaration_id': 'd1', 'status': 'consistent', 'reason': reason, 'suggestion': '',
           'declaration': {'number': '1/2', 'unit': '比例', 'text': target, 'comparison': 'relative'},
           'evidence': [{'quote': native_source}]}
    numeric.conservative_evidence_guard([row])
    assert row['status'] == expected
