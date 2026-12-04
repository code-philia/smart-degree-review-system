"""Native bounds and allowances retain their distinct quantity roles."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from numeric_consistency import conservative_evidence_guard


def specimen(declaration, number, unit, body, *, abstract=None, metric='最大偏差'):
    block = {'block_id': 'result', 'source_node_id': 'body-node', 'section_id': 'experiment',
             'block_type': 'Paragraph', 'page': 12, 'text': body,
             'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 11, 'bbox': [20, 40, 200, 60]}]}
    sections = {'chapter': {'parent_id': None}, 'experiment': {'parent_id': 'chapter'}}
    decl = {'id': 'd', 'text': declaration, 'abstract_span_id': 'a12', 'comparison': 'absolute',
            'metric': metric, 'unit': unit, 'number': number}
    row = {'declaration_id': 'd', 'declaration': decl, 'status': 'inconsistent',
           'reason': '较小或较大的原文测量值与摘要设定的同一数值不同。', 'suggestion': '',
           'evidence': [{**block, 'quote': body, 'candidate_id': 'candidate'}]}
    model = {'blocks': [block], 'sections': sections}
    mappings = [{'declaration_id': 'd', 'chapter_id': 'chapter', 'experiment_section_ids': ['experiment']}]
    context = {'abstract_spans': [{'id': 'a12', 'text': abstract or declaration}]}
    return row, model, mappings, context


def test_native_axis_tolerance_does_not_compare_the_resultant():
    abstract = '经评估，最大单轴偏差为0.209 mm，满足导向组件±0.25 mm要求。'
    text = ('试验中的最大单轴偏差为0.209 mm，满足导向组件±0.25 mm要求。'
            '平面合成偏差的最大值为0.263 mm。')
    row, model, mappings, context = specimen('满足导向组件±0.25 mm要求', '0.25', 'mm', text,
                                             abstract=abstract, metric='最大单轴偏差')

    assert conservative_evidence_guard([row], model=model, mappings=mappings, context=context) == []
    assert row['status'] == 'consistent'
    assert row['tolerance_evidence']['observed_axis_maximum'] == '0.209'
    assert row['tolerance_evidence']['limit'] == '0.25'


@pytest.mark.parametrize('reading,scope,expected', [
    ('0.209', '坐标分量', 'consistent'),
    ('0.28', '坐标分量', 'inconsistent'),
    ('0.209', '平面距离', 'inconsistent'),
])
def test_adjacent_axis_limit_sentence_uses_only_the_native_axis_measurement(reading, scope, expected):
    abstract = '视觉纠正后最大单轴偏差为0.209 mm，满足±0.25 mm 要求。'
    body = (f'逐项比较表5-3 的22 个{scope}，最大绝对偏差为{reading} mm。'
            '11 次放置的X、Y 分量均满足逐轴允许偏差±0.25 mm。')
    row, model, mappings, context = specimen('满足±0.25 mm 要求', '0.25', 'mm', body, abstract=abstract)
    conservative_evidence_guard([row], model=model, mappings=mappings, context=context)
    assert row['status'] == expected
    if scope == '坐标分量':
        assert row['tolerance_evidence']['observed_axis_maximum'] == reading


@pytest.mark.parametrize('variant', ['exceeded', 'negative-exceeded', 'exact-measurement', 'resultant-only',
                                    'wrong-scope', 'untraceable-evidence'])
def test_axis_proof_preserves_real_exceedance_and_exact_maximum(variant):
    claim = '最大单轴偏差为0.209 mm，满足导向组件±0.25 mm要求。'
    valid = '试验中的最大单轴偏差为0.209 mm，满足导向组件±0.25 mm要求。'
    text = valid
    if variant in ('exceeded', 'negative-exceeded'):
        sign = '-' if variant == 'negative-exceeded' else ''
        text = f'试验中的最大单轴偏差为{sign}0.28 mm，超过导向组件±0.25 mm要求。'
    if variant == 'exact-measurement':
        claim = '实测最大单轴偏差为±0.25 mm，达到了规定精度。'
    if variant == 'resultant-only':
        text = '实测平面合成偏差的最大值为0.263 mm，单轴偏差要求为±0.25 mm。'
    row, model, mappings, _ = specimen(claim, '0.25', 'mm', text, metric='最大单轴偏差')
    if variant == 'wrong-scope':
        mappings[0]['experiment_section_ids'] = ['another-trial']
    if variant == 'untraceable-evidence':
        row['evidence'][0]['quote'] = valid.replace('0.209', '0.140')

    conservative_evidence_guard([row], model=model, mappings=mappings)
    assert row['status'] == 'inconsistent'


def test_native_machining_budget_is_additive_to_the_measured_offset():
    claim = '考虑镜面夹角2″的加工允差，测量值与允差合计为5.517″。'
    body = ('实测镜面夹角的最大偏差为3.517角秒，加上2角秒的加工允差，'
            '夹角测量误差为5.517角秒，满足6角秒的精度要求。')
    row, model, mappings, _ = specimen(claim, '2', '″', body)

    assert conservative_evidence_guard([row], model=model, mappings=mappings) == []
    assert row['status'] == 'consistent'
    assert row['tolerance_evidence']['allowance'] == '2'
    assert row['tolerance_evidence']['measured_offset'] == '3.517'
    assert row['tolerance_evidence']['combined_bound'] == '5.517'


@pytest.mark.parametrize('variant', ['only-offset', 'wrong-budget', 'bad-arithmetic', 'subtracted',
                                    'machining-exceedance', 'composite-exceedance', 'exact-measurement'])
def test_budget_proof_needs_the_same_native_allowance_and_appropriate_scope(variant):
    claim = '考虑镜面夹角2″的加工允差，测量值与允差合计为5.517″。'
    body = ('实测镜面夹角的最大偏差为3.517角秒，加上2角秒的加工允差，'
            '夹角测量误差为5.517角秒，满足6角秒的精度要求。')
    if variant == 'only-offset':
        body = '实测镜面夹角的最大偏差为3.517角秒。'
    if variant == 'wrong-budget':
        body = body.replace('2角秒', '2.1角秒').replace('5.517', '5.617')
    if variant == 'bad-arithmetic':
        body = body.replace('5.517', '5.617')
    if variant == 'subtracted':
        body = body.replace('加上', '减去').replace('5.517', '1.517')
    if variant == 'machining-exceedance':
        body += '实际加工偏差为2.2角秒，超过加工允差。'
    if variant == 'composite-exceedance':
        body = body.replace('满足6角秒的', '超过5角秒的')
    if variant == 'exact-measurement':
        claim = '实测镜面夹角最大偏差为2″。'
    row, model, mappings, _ = specimen(claim, '2', '″', body)

    conservative_evidence_guard([row], model=model, mappings=mappings)
    assert row['status'] == 'inconsistent'
