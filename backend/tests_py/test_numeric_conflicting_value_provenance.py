import copy

import pytest

import numeric_consistency as numeric


def conflicting_row(reason, quote):
    return {
        'declaration_id': 'd1',
        'declaration': {'text': '该方法的计算开销至少增加一倍。', 'number': '1', 'unit': '倍'},
        'status': 'inconsistent',
        'reason': reason,
        'suggestion': '',
        'evidence': [{'quote': quote, 'page': 96}],
    }


def test_uncited_experimental_percentages_cannot_support_a_conflict():
    row = conflicting_row(
        '摘要的至少增加一倍相当于至少2倍。正文证据来自实验部分；与基线比较，'
        '增幅不足2倍；相对理论值扩大19.2%和26.9%，所以不一致。',
        '与基线相比开销约为1.7倍；与理论分析相比，实测差距有所扩大。',
    )
    before = copy.deepcopy(row)

    limits = numeric.conservative_evidence_guard([row])

    assert row['status'] == 'inconclusive'
    assert row['model_status'] == 'inconsistent'
    assert row['model_reason'] == before['reason']
    assert row['evidence'] == before['evidence']
    assert limits == [{'declaration_id': 'd1', 'model_status': 'inconsistent', 'reason': row['reason']}]


@pytest.mark.parametrize('quote', [
    '相对基线的实际增幅为19.20％和26.9%。',
    '方法 | 实验增幅 (%)\n方法A | 19.2\n方法B | 26.90',
])
def test_cited_experimental_percentages_keep_a_conflict(quote):
    row = conflicting_row('实测结果显示增幅分别为19.2%和26.9%，均低于声明值。', quote)

    assert numeric.conservative_evidence_guard([row]) == []
    assert row['status'] == 'inconsistent'


def test_supported_conflict_can_restate_the_abstract_percentage():
    row = conflicting_row('实验结果显示准确率89.3%，与摘要所称的92.5%不一致。', '准确率89.3%。')
    row['declaration'].update(text='摘要的准确率为92.5%。', number='92.5', unit='%')

    assert numeric.conservative_evidence_guard([row]) == []
    assert row['status'] == 'inconsistent'


def test_supported_conflict_can_explain_unit_conversion():
    row = conflicting_row('实验结果为0.893，换算为89.3%，与摘要不同。', '准确率为0.893。')

    assert numeric.conservative_evidence_guard([row]) == []
    assert row['status'] == 'inconsistent'


def test_a_longer_percent_literal_does_not_prove_the_asserted_value():
    row = conflicting_row('Actual experimental results show a 19.2% increase.', 'The recorded difference was 119.2%.')

    assert numeric.conservative_evidence_guard([row])
    assert row['status'] == 'inconclusive'
