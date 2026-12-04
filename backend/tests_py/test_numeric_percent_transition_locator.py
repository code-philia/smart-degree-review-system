import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def transition_case(source, *, scope_title='4.2 调度运行'):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    source_id = 'transition-source'
    scope = {'section_id': 'load', 'parent_id': 'ch', 'page': 17, 'title': scope_title,
             'heading_line_ids': ['load-line'], 'heading_node_id': 'load-heading'}
    model['sections']['load'] = scope
    model['pages'][17] = {'lines': [{'id': 'load-line', 'text': scope_title}]}
    for node, kind, text in [('load-heading', 'Heading', scope_title), (source_id, 'Paragraph', source)]:
        model['blocks'].append({
            'block_id': node, 'source_node_id': node, 'section_id': 'load', 'page': 17,
            'block_type': kind, 'text': text, 'provenance': [
                {'kind': 'source', 'source_id': 'pdf', 'page_index': 16, 'bbox': [10, 80, 250, 100]},
            ],
        })
    abstract = '在调度实验中，峰值负载率由112%降至92%，任务完成率达到99%。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    transition_span = next(span for span in context['abstract_spans'] if '112' in span['text'])
    declaration = {'id': 'original', 'abstract_span_id': transition_span['id'], 'contribution_id': 'c1',
                   'metric': '峰值负载率', 'unit': '%', 'number': '92', 'comparison': 'absolute'}
    contribution = {'id': 'c1', 'abstract_span_id': transition_span['id'], 'text': transition_span['text']}
    initial = {'contributions': [contribution], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '存在真实实验', 'suggestion': ''} for key in sorted(n.CONDITIONS)
    ]}
    proposals = [{'declarations': [declaration], 'mappings': [
        {'declaration_id': declaration['id'], 'chapter_id': 'ch', 'experiment_section_ids': ['load']},
    ]}]
    return model, context, initial, proposals


def test_native_percent_transition_preserves_the_two_readings_and_documented_competition():
    competing = '实测峰值负载率由112%降至94%，其余样本无异常。'
    source = '实测峰值负载率相较于改进前由112%降至92%。' + competing
    model, context, initial, proposals = transition_case(source)

    actions = n._recover_native_percent_transitions(initial, context, model, proposals, None)

    assert len(actions) == len(initial['declarations']) == 1
    declaration = initial['declarations'][0]
    mapping = initial['mappings'][0]
    assert n.numeric_values(declaration['number']) == {'112', '92'}
    assert declaration['text'] == '峰值负载率由112%降至92%'
    assert declaration['condition'] == '' and declaration['comparison'] == 'before_after'
    assert mapping['experiment_section_ids'] == ['load']
    assert mapping['evidence'][0]['source_node_id'] == 'transition-source'
    assert competing in mapping['evidence'][0]['quote']
    assert n.validate_structure(initial, context, model, check_coverage=False)


@pytest.mark.parametrize(('source', 'scope_title'), [
    ('计划将峰值负载率由112%降至92%。本节介绍系统参数。', '4.2 调度运行'),
    ('实测任务空驶率由112%降至92%。峰值负载率仍有波动。', '4.2 调度运行'),
    ('峰值负载率由112%降至92%。本节回顾前文。', '4.2 本章小结'),
    ('实测峰值负载率由112%升至92%。随后继续测试。', '4.2 调度运行'),
])
def test_native_percent_transition_rejects_targets_unrelated_metrics_and_orphan_recaps(source, scope_title):
    model, context, initial, proposals = transition_case(source, scope_title=scope_title)
    assert n._recover_native_percent_transitions(initial, context, model, proposals, None) == []
    assert initial['declarations'] == []


@pytest.mark.parametrize('independent', [False, True])
def test_transition_retires_only_an_unbound_scalar_projection(independent):
    model, context, initial, proposals = transition_case('实测峰值负载率由112%降至92%。')
    initial['declarations'].append({
        **proposals[0]['declarations'][0],
        'id': 'baseline', 'number': '112', 'text': '峰值负载率由112%降至92%',
        'condition': '实测基线' if independent else '',
    })
    initial['mappings'].append({'declaration_id': 'baseline', 'chapter_id': 'ch', 'experiment_section_ids': ['load']})

    actions = n._recover_native_percent_transitions(initial, context, model, proposals, None)

    assert any(row['kind'] == 'native_percent_transition_scope' for row in actions)
    assert any(row['kind'] == 'unbound_transition_scalar_retired' for row in actions) != independent
    assert any(row['id'] == 'baseline' for row in initial['declarations']) == independent
