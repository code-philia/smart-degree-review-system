"""Verified size outcomes cannot be lost to an unrelated sibling mapping."""
import copy

import pytest

import numeric_consistency as numeric
from test_numeric_consistency import fixture


_OBSERVED = 'SP04-1 与SP00-17 的基因组均为单条环状DNA（图3-2），大小\n分别为4.82 Mb 与4.97 Mb。'


def _block(node, section, page, text, kind='Paragraph'):
    return {'block_id': node, 'source_node_id': node, 'section_id': section, 'page': page, 'block_type': kind,
            'text': text, 'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                                          'line_id': f'p{page - 1}-{node}', 'bbox': [20, 100, 450, 125]}]}


def _case(observed=_OBSERVED, condition='SP04-1'):
    ir, _, structure = fixture()
    model = numeric.source_model(ir)
    model['navigation'] = {'version': 'test'}
    for sid, parent, title, page in [
        ('results', 'ch', '3.2 结果与分析', 8),
        ('measurement', 'results', '3.2.2 两株样本的全基因组测定', 8),
        ('composition', 'results', '3.2.4 样本的基因组成分析', 9),
    ]:
        heading = _block(sid + '-heading', sid, page, title, 'Heading')
        line_id = heading['provenance'][0]['line_id']
        model['sections'][sid] = {'section_id': sid, 'title': title, 'page': page, 'parent_id': parent,
                                  'level': 2 if sid == 'results' else 3, 'heading_node_id': heading['source_node_id'],
                                  'heading_line_ids': [line_id], 'block_ids': [heading['block_id']]}
        model['blocks'].append(heading)
        model['pages'].setdefault(page, {'height': 800}).setdefault('lines', []).append({'id': line_id, 'text': title})
    measured = _block('native-sizes', 'measurement', 8, observed)
    irrelevant = _block('composition-summary', 'composition', 9, '两株样本的组成存在差异。')
    model['blocks'].extend([measured, irrelevant])
    abstract = '基因组分析表明，两株样本的基因组分别为4.82 Mb 和4.97 Mb 的单条环状DNA。'
    context = numeric.structure_context({'chinese_abstract': abstract}, model)
    structure['contributions'] = [{'id': 'c1', 'abstract_span_id': 'a1', 'text': abstract}]
    template = {'contribution_id': 'c1', 'abstract_span_id': 'a1', 'text': abstract, 'unit': 'Mb',
                'metric': '基因组大小', 'comparison': 'absolute', 'method': '', 'dataset': '', 'baseline': ''}
    structure['declarations'] = [
        {**template, 'id': 'd3', 'number': '4.82', 'condition': condition},
        {**template, 'id': 'd4', 'number': '4.97', 'condition': 'SP00-17'},
    ]
    structure['mappings'] = [
        {'declaration_id': d['id'], 'chapter_id': 'ch', 'experiment_section_ids': ['measurement', 'composition'],
         'evidence': [{'source_node_id': b['source_node_id'], 'page': b['page'], 'quote': b['text']}
                      for b in [measured, irrelevant]]}
        for d in structure['declarations']]
    return model, context, structure, measured, irrelevant


def test_authentic_size_report_supports_native_results_subsection():
    model, _, _, _, _ = _case()

    support = numeric.experimental_support(model, 'measurement')

    assert any(item.get('source_node_id') == 'native-sizes' for item in support)


def test_native_cost_comparison_keeps_the_explicit_before_and_after_measurement():
    model, _, _, measured, _ = _case()
    parent, section = model['sections']['results'], model['sections']['measurement']
    for node, title in [(parent, '4.3 单节点库存优化的效果对比与局限性分析'),
                        (section, '4.3.1 库存成本变化分析')]:
        node['title'] = title
        for line in model['pages'][node['page']]['lines']:
            if line['id'] in node['heading_line_ids']:
                line['text'] = title
    measured['text'] = '库存相关费用合计由39,939.00 元降至39,549.30 元，下降389.70 元，下降率为0.98%。'
    assert numeric.experimental_support(model, 'measurement')[-1]['source_node_id'] == 'native-sizes'
    measured['text'] = '预计' + measured['text']
    assert not numeric.experimental_support(model, 'measurement')


@pytest.mark.parametrize('observed', [_OBSERVED, _OBSERVED.replace('4.82 Mb', '4.91 Mb')])
def test_recovery_keeps_already_selected_result_scope_and_preserves_conflicting_values(observed):
    model, context, structure, measured, _ = _case(observed)
    original = copy.deepcopy(structure)
    resolved, recovered_model, pending, _ = numeric.recover_structure_subset([structure], context, model)

    assert not pending
    assert numeric.validate_structure(resolved, context, recovered_model)
    assert resolved['declarations'] == original['declarations'] and structure == original
    assert all(m['experiment_section_ids'] == ['measurement'] and
               [e['source_node_id'] for e in m['evidence']] == ['native-sizes'] for m in resolved['mappings'])
    candidates, _ = numeric.retrieve_candidates(resolved['declarations'], resolved['mappings'], recovered_model)
    assert {b['declaration_id'] for b in candidates if b['source_node_id'] == 'native-sizes' and b['is_primary']} == {'d3', 'd4'}
    assert any(b['text'] == measured['text'] for b in candidates)


@pytest.mark.parametrize('defect', ['planned', 'byte_unit', 'rate_unit', 'unbound_heading', 'unbound_body',
                                    'competing_sibling', 'split_competing_sibling', 'outside_result'])
def test_scope_recovery_does_not_guess_or_remove_competing_measures(defect):
    model, context, structure, measured, sibling = _case()
    if defect == 'planned':
        measured['text'] = '预计' + measured['text']
    elif defect == 'byte_unit':
        measured['text'] = measured['text'].replace(' Mb', ' MB')
    elif defect == 'rate_unit':
        measured['text'] = measured['text'].replace(' Mb', ' Mb/s')
    elif defect == 'unbound_heading':
        model['sections']['measurement']['heading_line_ids'] = []
    elif defect == 'unbound_body':
        measured['provenance'] = []
    elif defect == 'competing_sibling':
        sibling['text'] = '另一处记录显示，SP04-1 与SP00-17 的基因组大小分别为5.12 Mb 与4.97 Mb。'
    elif defect == 'split_competing_sibling':
        sibling['text'] = '另一处记录给出了两个样本的基因组大小。'
        model['blocks'].append(_block('size-cell', 'composition', 9, '5.12 Mb', 'Table'))
    else:
        model['sections']['measurement']['parent_id'] = 'ch'
    for m in structure['mappings']:
        m['evidence'][0]['quote'] = measured['text']
        m['evidence'][1]['quote'] = sibling['text']
    resolved, _, pending, _ = numeric.recover_structure_subset([structure], context, model)

    assert not resolved['declarations'] and len(pending) == 2


def test_wrong_sample_cannot_borrow_a_witness_for_other_samples():
    model, context, structure, _, _ = _case(condition='SP77-2')
    resolved, _, pending, _ = numeric.recover_structure_subset([structure], context, model)

    assert [d['id'] for d in resolved['declarations']] == ['d4']
    assert [item['declaration_id'] for item in pending] == ['d3']

@pytest.mark.parametrize('observed, native, expected', [
    ('通过显微镜的表征结果表明，所得颗粒平均尺寸约为200 nm。', True, True),
    ('预计表征结果显示所得颗粒平均尺寸约为200 nm。', True, False),
    ('前人研究的表征结果表明，所得颗粒平均尺寸约为200 nm。', True, False),
    ('通过显微镜的表征结果表明，所得颗粒平均尺寸约为200 nm。', False, False),
    ('该方法的设备型号为200 nm。', True, False),
])
def test_native_characterization_requires_direct_measurement(observed, native, expected):
    model, _, _, measured, _ = _case(observed)
    section = model['sections']['measurement']
    section['title'] = '3.2.2 搅拌法调控样本尺寸'
    section['parent_id'] = 'ch'
    for line in model['pages'][section['page']]['lines']:
        if line['id'] in section['heading_line_ids']:
            line['text'] = section['title']
    if not native:
        measured['provenance'] = []

    support = numeric.experimental_support(model, 'measurement')
    assert bool(support) is expected
    if expected:
        assert support[0]['source_node_id'] == measured['source_node_id']
