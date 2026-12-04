import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


def ranged_source(case):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    paragraph = '融合模型实验实测皮肤电导下降2.90 µS。'
    if case == 'setup':
        paragraph = '融合模型实验设置皮肤电导2.23～3.66 µS。'
    if case == 'wrong_metric':
        paragraph = '融合模型实验实测器件电导下降2.23～3.66 µS。'
    if case == 'opposite_direction':
        paragraph = '融合模型实验实测皮肤电导升高2.23～3.66 µS。'
    source_sections = [
        ('target', 'ch', 15, '第三章生理信号', paragraph),
        ('other-source', 'other', 21, '第四章验证记录', '第二组实验测得皮肤电导下降2.23～3.66 µS。'),
    ]
    if case == 'ambiguous':
        source_sections.append(('also-target', 'ch', 22, '第三章验证记录', '实验实测皮肤电导下降4.30 µS。'))
    for sid, chapter, page, title, source in source_sections:
        model['sections'][sid] = {
            'section_id': sid, 'parent_id': chapter, 'heading_node_id': sid + '-title',
            'heading_line_ids': [sid + '-line'], 'title': title, 'page': page,
        }
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        model['blocks'].extend([
            {'block_id': sid + '-title', 'source_node_id': sid + '-title', 'section_id': sid,
             'block_type': 'Heading', 'page': page, 'text': title},
            {'block_id': sid + '-result', 'source_node_id': sid + '-result', 'section_id': sid,
             'block_type': 'Paragraph', 'page': page, 'text': source,
             'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                             'bbox': [5, 100, 240, 130]}]},
        ])
    context = n.structure_context({'chinese_abstract': '融合模型在对照实验中使皮肤电导平均下降2.23～3.66 μS。'}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': item, 'passed': True, 'reason': '可核验', 'suggestion': ''} for item in sorted(n.CONDITIONS)]}
    prior = {'declarations': [{'id': 'd1', 'abstract_span_id': 'a1', 'number': '2.23–3.66', 'unit': 'μS',
                               'metric': '皮肤电导', 'comparison': 'absolute', 'condition': ''}],
             'mappings': [{'declaration_id': 'd1', 'chapter_id': 'ch',
                           'experiment_section_ids': ['target', 'exp']}]}
    return structure, prior, model, context


@pytest.mark.parametrize('case', ['same_measure', 'setup', 'wrong_metric', 'opposite_direction', 'ambiguous'])
def test_native_locator_uses_same_metric_measurements_without_claiming_endpoints_match(case):
    structure, prior, model, context = ranged_source(case)

    recovered, diagnostics = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        lambda *_a, **_k: {'claims': []}, None, counterpart_abstract=None,
        whole_body=True, locator_proposals=[prior],
    )

    if case != 'same_measure':
        assert recovered['declarations'] == []
        return
    declaration, = recovered['declarations']
    mapping, = recovered['mappings']
    assert n.numeric_values(str(declaration['number'])) == {'2.23', '3.66'}
    assert declaration['unit'] == 'μS'
    assert mapping['chapter_id'] == 'ch'
    assert mapping['experiment_section_ids'] == ['target']
    assert mapping['evidence'][0]['page'] == 15
    assert '2.90' in mapping['evidence'][0]['quote']
    assert n.validate_structure(recovered, context, model)
    assert diagnostics[0]['kind'] == 'native_typed_range_scope'


@pytest.mark.parametrize('metric_label', ['比较各脑电频带的平均功率。', '比较各脑电频带的频率。'])
def test_native_range_metric_can_be_established_earlier_in_same_owned_subsection(metric_label):
    structure, _, model, _ = ranged_source('same_measure')
    title = '4.2 脑电频带变化'
    sid = 'eeg'
    page = 24
    model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'heading_node_id': 'eeg-title',
                             'heading_line_ids': ['eeg-line'], 'title': title, 'page': page}
    model['pages'][page] = {'lines': [{'id': 'eeg-line', 'text': title}]}
    model['blocks'].append({'block_id': 'eeg-title', 'source_node_id': 'eeg-title',
                            'section_id': sid, 'block_type': 'Heading', 'page': page, 'text': title})
    readings = [metric_label, '数据如图所示。', '各阶段数据依次排列。', '比较结果如下。', 'α 波实测下降 1.06 dB。']
    for index, text in enumerate(readings):
        node = f'eeg-{index}'
        model['blocks'].append({'block_id': node, 'source_node_id': node, 'section_id': sid, 'page': page,
                                'block_type': 'Paragraph', 'text': text, 'provenance': [
                                    {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                                     'bbox': [10, 80 + index, 300, 100 + index]},
                                ]})
    context = n.structure_context({'chinese_abstract': '脑电平均功率下降0.97～2.53 dB。'}, model)
    prior = {'declarations': [{'id': 'd1', 'abstract_span_id': 'a1', 'number': '0.97-2.53', 'unit': 'dB',
                               'metric': '脑电平均功率', 'comparison': 'absolute', 'condition': ''}],
             'mappings': [{'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': ['exp', sid]}]}

    recovered, _ = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        lambda *_a, **_k: {'claims': []}, None, counterpart_abstract=None,
        whole_body=True, locator_proposals=[prior],
    )

    if '平均功率' not in metric_label:
        assert not recovered['declarations']
        return
    declaration, = recovered['declarations']
    result, = recovered['mappings']
    assert declaration['number'] == '0.97～2.53'
    assert result['experiment_section_ids'] == [sid]
    assert {item['source_node_id'] for item in result['evidence']} == {'eeg-0', 'eeg-4'}
    assert n.validate_structure(recovered, context, model)


def test_scoped_typed_range_excludes_a_rounded_comparator_but_keeps_target_conflict():
    abstract_spans = n.abstract_spans(
        '与任务前相比，三个实验景观组的皮肤电导平均下降2.23–3.66 μS。'
        '两个城市绿地组的皮肤电导分别下降1.78–3.08 μS。'
    )
    span = abstract_spans[0]
    scope = n._adjacent_native_range_scope(abstract_spans, span, 'μS')
    assert scope['target_group'] == '实验景观组'
    assert scope['other_group'] == '城市绿地组'
    assert scope['other_range'] == ['1.78', '3.08']
    declaration = {'id': 'd1', 'number': '2.23–3.66', 'unit': 'μS', 'native_range_scope': scope}
    differing = {'section_id': 'result', 'block_type': 'Paragraph', 'source_node_id': 'p52',
                 'text': '各组选定的皮肤电导变化范围为1.779–3.660 μS，城市绿地组下降1.779 μS。'}
    competitor = {**differing, 'source_node_id': 'p53',
                  'text': '实验景观组的皮肤电导下降1.779 μS，城市绿地组下降3.1 μS。'}
    mapping = {'declaration_id': 'd1', 'experiment_section_ids': ['result']}
    evidence = [{'source_node_id': 'p52', 'quote': differing['text'], 'page': 52}]
    assert n._scope_restricted_range_conflict(declaration, evidence, mapping, {'blocks': [differing]})
    assert not n._scope_restricted_range_conflict(declaration, evidence, mapping, {'blocks': [differing, competitor]})


def test_scoped_typed_range_accepts_grouped_numbers_in_source_and_abstract():
    scope = {'target_group': '实验组', 'other_group': '对照组', 'other_range': ['1,200', '1,400']}
    declaration = {'number': '2,000–2,500', 'unit': 'μS', 'native_range_scope': scope}
    evidence = [{'quote': '对照组的皮肤电导下降1,400.2 μS。'}]
    assert n._scope_restricted_range_conflict(declaration, evidence, {}, {'blocks': []})
