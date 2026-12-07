import pytest

import numeric_consistency as n


@pytest.mark.parametrize('phrase', [
    '350 ℃、20 MPa 键合后，剪切强度达到 65.1 MPa。',
    '在 350 ℃、20 MPa 下，剪切强度达到 65.1 MPa。',
    '350 ℃、20 MPa 条件下，剪切强度达到 65.1 MPa。',
])
def test_coordinated_bonding_settings_remain_context(phrase):
    values = {x['value']: x.get('role') for x in n.numeric_candidates(phrase)[0]}
    assert values == {'350': 'comparison_condition', '20': 'comparison_condition', '65.1': None}


def test_controlled_temperature_ramp_preserves_measured_strength_and_temperature():
    text = ('在对比试验中，保持\n压力为 20 MPa，将键合温度从 300 ℃ 提高至 350 ℃，'
            '剪切强度由 45.52 MPa 增至 65.13 MPa。压力实测为 30 MPa。峰温从 375 ℃ 升高至 410 ℃。')
    values = {x['value']: x.get('role') for x in n.numeric_candidates(text)[0]}
    assert values == {'20': 'comparison_condition', '300': 'comparison_condition', '350': 'comparison_condition',
                      '45.52': None, '65.13': None, '30': None, '375': None, '410': None}


def test_deposition_duration_before_measurement_remains_context():
    text = '沉积30 min 后，薄膜厚度达到120 nm。记录的沉积耗时为45 min。'
    values = {row['value']: row.get('role') for row in n.numeric_candidates(text)[0]}
    assert values == {'30': 'comparison_condition', '120': None, '45': None}


def test_thermal_dwell_recipe_before_measurement_remains_context():
    text = ('在惰性气氛中于380 ℃ 退火2 h 后，厚度达到80 nm。'
            '实际热处理耗时60 min，实测最高温为401 ℃。')
    values = {row['value']: row.get('role') for row in n.numeric_candidates(text)[0]}
    assert values == {'380': 'comparison_condition', '2': 'comparison_condition', '80': None, '60': None, '401': None}


def test_spaced_spectroscopy_orbital_number_is_not_a_peak_reading():
    text = 'Cu 2p 主峰面积比为 0.308，主峰面积比例提高为 0.618。测得 2 nm 厚的薄膜。'
    parsed, excluded = n.numeric_candidates(text)
    actual = [(r['value'], r.get('unit')) for r in parsed]
    assert actual == [('0.308', None), ('0.618', None), ('2', 'nm')]
    assert [(r['value'], r['reason']) for r in excluded] == [('2', 'identifier_or_metric_index')]


@pytest.mark.parametrize('operator', ['约为', '增加了', '增大为', '增量为'])
@pytest.mark.parametrize('lead,observed', [('', True), ('前人研究报告', False), ('预计', False)])
def test_spectral_peak_ratio_can_ground_a_native_subsection(lead, observed, operator):
    section = 'spec'
    title = '4.2.1 原子价态变化'
    text = f'{lead}Cu 2p 主峰面积比{operator} 0.308，变化明显。'
    section_info = {'title': title, 'page': 12, 'heading_line_ids': ['L12'], 'parent_id': 'chapter'}
    block = {'section_id': section, 'source_node_id': 'B12', 'page': 12, 'block_type': 'Paragraph',
             'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 11, 'bbox': [1, 1, 2, 2]}],
             'text': text}
    model = {'sections': {section: section_info}, 'navigation': True, 'blocks': [block],
             'pages': {12: {'lines': [{'id': 'L12', 'text': title}]}}}
    actual = n.experimental_support(model, section)
    assert bool(actual) is observed
    if observed:
        assert actual[0]['source_node_id'] == 'B12'


@pytest.mark.parametrize('lead,metric,observed', [
    ('', '剪切强度', True), ('预计', '剪切强度', False),
    ('前人研究报告', '剪切强度', False), ('', '工作压力', False),
])
def test_native_mechanical_transition_requires_the_measured_strength(lead, metric, observed):
    section = 'bond'
    title = '4.2.3 键合条件'
    text = f'{lead}这种接头的{metric}从45.52 MPa 增至65.13 MPa。'
    section_info = {'title': title, 'page': 12, 'heading_line_ids': ['L12'], 'parent_id': 'chapter'}
    block = {'section_id': section, 'source_node_id': 'B12', 'block_id': 'B12:p12', 'page': 12,
             'block_type': 'Paragraph', 'text': text,
             'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 11, 'bbox': [1, 1, 2, 2]}]}
    model = {'sections': {section: section_info}, 'navigation': True, 'blocks': [block],
             'pages': {12: {'lines': [{'id': 'L12', 'text': title}]}}}
    grounded = n.experimental_support(model, section)
    assert bool(grounded) is observed
    if observed:
        span = n.abstract_spans(text)[0]
        targets = {str(i): row for i, row in enumerate(n.numeric_candidates(text)[0])}
        context = {'abstract': text, 'abstract_spans': [span], 'section_aliases': {'S1': section},
                   'sections': [{'section_id': section, 'main_chapter_id': 'chapter'}],
                   'numeric_candidates': list(targets.values())}
        witnesses = n._full_text_locator_witnesses(targets, context, model, {section})
        assert len(witnesses) == 2
        assert all(any(row['exact_number'] and row['page'] == 12 for row in rows) for rows in witnesses.values())
