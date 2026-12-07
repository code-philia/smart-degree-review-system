import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def setup(parts, *, separate=False, gap=4, second_kind='Paragraph'):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'native-fixture'}
    experiment = model['sections']['exp']
    experiment['page'] = 8
    experiment['heading_line_ids'] = ['parent-line']
    model['pages'][experiment['page']] = {'lines': [
        {'id': 'parent-line', 'text': experiment['title']},
    ]}
    for sid, title in [('labor', '3.4.1 投入效率'), ('other-labor', '3.4.2 数据分组')]:
        model['sections'][sid] = {
            'section_id': sid, 'parent_id': 'exp', 'heading_node_id': sid + '-heading',
            'heading_line_ids': [sid + '-line'], 'page': 9, 'title': title,
        }
    model['pages'][9] = {'lines': [
        {'id': 'labor-line', 'text': '3.4.1 投入效率'},
        {'id': 'other-labor-line', 'text': '3.4.2 数据分组'},
    ]}
    for index, text in enumerate(parts):
        section = 'other-labor' if separate and index else 'labor'
        kind = second_kind if index else 'Paragraph'
        top = 104 + index * (16 + gap)
        node = 'labor-' + str(index)
        model['blocks'].append({
            'section_id': section, 'block_id': node, 'source_node_id': node,
            'block_type': kind, 'page': 9, 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 8,
                            'bbox': [90 if index else 114, top, 500 if not index else 220, top + 16]}],
        })
    context = n.structure_context({'chinese_abstract': '方案工作量投入由48 人时\n减少至24 人时。'}, model)
    result = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '原文可复核', 'suggestion': ''} for key in sorted(n.CONDITIONS)
    ]}
    return model, context, result


def recover(parts, **fixture_options):
    model, context, result = setup(parts, **fixture_options)
    recovered, actions = n._recover_uncovered_structure(
        result, model, context, n._uncovered_structure_candidates([], context),
        lambda prompt, *, compact: {'claims': []}, None, counterpart_abstract='', whole_body=True)
    return recovered, actions, context


@pytest.mark.parametrize('parts', [
    ['经统计，原方案投入48 人时，改进方案投入24 人时，降幅为50%。'],
    ['经统计，原方案投入48 人时，改进方案投入', '24 人时，降幅为50%。'],
])
def test_authored_labor_comparison_recovers_both_grounded_readings(parts):
    result, actions, context = recover(parts)
    assert not n._uncovered_structure_candidates(result['declarations'], context)
    assert [action['kind'] for action in actions] == ['native_labor_transition']
    assert result['mappings'][0]['experiment_section_ids'] == ['labor']
    assert [evidence['source_node_id'] for evidence in result['mappings'][0]['evidence']] == [
        f'labor-{index}' for index in range(len(parts))]


@pytest.mark.parametrize(('parts', 'fixture_options'), [
    (['统计原方案投入48 人时，改进方案投入', '24 人时。'], {'separate': True}),
    (['统计原方案投入48 人时，改进方案投入', '24 人时。'], {'gap': 80}),
    (['统计原方案投入48 人时，改进方案投入', '24 人时。'], {'second_kind': 'Caption'}),
    (['假设原方案投入48 人时，预计改进方案投入24 人时。'], {}),
    (['原方案投入24 人时，改进方案投入48 人时。'], {}),
    (['原方案投入48 人时，改进方案投入24 小时。'], {}),
    (['原方案投入48 人时，改进方案预算24 人时。'], {}),
    (['原方案投入48 人时。另一个项目观察到24 人时。'], {}),
    (['原方案投入48 人时，改进方案投入24 人时。原方案投入48 人时，改进方案投入25 人时。'], {}),
])
def test_labor_comparison_does_not_join_incompatible_readings(parts, fixture_options):
    result, actions, context = recover(parts, **fixture_options)
    assert not result['declarations']
    assert not actions


def test_person_count_followed_by_an_adverb_keeps_its_setup_exclusion():
    readings, _ = n.numeric_candidates('受访的30人时常迟到。')
    assert not readings


@pytest.mark.parametrize('setting', ['用工上限为900人时', '用工计划为900人时', '用工目标为900人时'])
def test_labor_planning_limits_are_not_observed_results(setting):
    readings, _ = n.numeric_candidates(f'{setting}，最终实测投入300人时。')
    assert [(row['value'], row.get('unit')) for row in readings] == [('300', '人时')]


def test_previously_declared_labor_numbers_keep_ids_but_use_the_exact_comparison_scope():
    model, context, before = setup(['实际统计原方案投入48 人时，改进方案投入', '24 人时，降幅为50%。'])
    text = context['abstract_spans'][0]['text']
    before['contributions'] = [{'id':'contrib','text':text,'abstract_span_id':'a1'}]
    for number in ('48','24'):
        before['declarations'].append({'id': 'old-'+number, 'contribution_id':'contrib', 'abstract_span_id':'a1',
            'metric':'工作量投入','unit':'人时','number':number,'comparison':'absolute','condition':'',
            'dataset':'','method':'','baseline':'','text':text})
        before['mappings'].append({'declaration_id':'old-'+number,'chapter_id':'ch',
                                   'experiment_section_ids':['exp'],'evidence':[]})
    actual, _ = n._recover_uncovered_structure(
        before, model, context, [], lambda prompt, *, compact:{'claims':[]}, None,
        counterpart_abstract='', whole_body=True)
    assert {d['id'] for d in actual['declarations']} == {'old-48','old-24'}
    assert all(m['experiment_section_ids'] == ['labor'] for m in actual['mappings'])
    assert all([e['source_node_id'] for e in m['evidence']] == ['labor-0','labor-1'] for m in actual['mappings'])
