import json

import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


def occurrence_fixture(thermal):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    occurrences = (
        ('在120 ℃下恢复率达到100%', '在120～140 ℃下伸长率达到100%') if thermal
        else ('实验一的准确率达到100%', '实验二的召回率达到100%')
    )
    metrics = ('恢复率', '伸长率') if thermal else ('准确率', '召回率')
    section_data = [
        ('prep', '4.1 试样制备测试', '在120 ℃下制备样品，配方中的原料纯度为100%。', 15),
        ('first-result', '4.2 比较试验', '在120 ℃下测得恢复率达到100%。' if thermal
         else '实验一测得准确率达到100%。', 17),
        ('second-result', '4.3 测试结果', '在120～140 ℃下测得伸长率达到100%。' if thermal
         else '实验二测得召回率达到100%。', 18),
    ]
    for sid, title, prose, page in section_data:
        model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'page': page, 'title': title,
                                  'heading_line_ids': [sid + '-line'], 'heading_node_id': sid + '-heading'}
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        for suffix, kind, text in [('heading', 'Heading', title), ('measure', 'Paragraph', prose)]:
            node = sid + '-' + suffix
            model['blocks'].append({'block_id': node, 'source_node_id': node, 'section_id': sid, 'page': page,
                                    'block_type': kind, 'text': text, 'provenance': [
                                        {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                                         'bbox': [10, 80, 250, 100]},
                                    ]})
    context = n.structure_context({'chinese_abstract': '，'.join(occurrences) + '。'}, model)
    initial = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': field, 'passed': True, 'reason': '存在真实实验', 'suggestion': ''} for field in sorted(n.CONDITIONS)]}
    return model, context, initial, occurrences, metrics


@pytest.mark.parametrize(('thermal', 'legacy'), [(False, False), (True, False), (False, True)])
def test_targeted_locator_keeps_each_repeated_percentage_in_its_own_clause(thermal, legacy):
    model, context, initial, occurrences, metrics = occurrence_fixture(thermal)
    ids = {section: alias for alias, section in context['section_aliases'].items()}
    by_start = {target['start']: index for index, target in enumerate(n._percentage_obligations(context))}
    if legacy:
        initial['contributions'].append({'id': 'old-c', 'abstract_span_id': 'a1', 'text': context['abstract']})
        initial['declarations'].append({'id': 'old-d', 'contribution_id': 'old-c', 'abstract_span_id': 'a1',
            'number': '100', 'unit': '%', 'metric': metrics[0], 'comparison': 'absolute',
            'condition': '', 'text': context['abstract']})
        initial['mappings'].append({'declaration_id': 'old-d', 'chapter_id': 'ch',
                                    'experiment_section_ids': ['first-result']})

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        rows = []
        for target in packet['targets']:
            if target['start'] not in by_start:
                continue
            index = by_start[target['start']]
            scope = ('first-result', 'second-result')[index]
            rows.append({'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
                         'metric': metrics[index], 'unit': '%', 'comparison': 'absolute',
                         'experiment_section_ids': [ids['prep'], ids['first-result'], ids['second-result']]
                         if thermal else [ids[scope]]})
        return {'claims': rows}

    recovered, _ = n._recover_uncovered_structure(
        initial, model, context, n._uncovered_structure_candidates([], context),
        call, None, counterpart_abstract=None, whole_body=True,
    )

    assert [d['text'].rstrip('。') for d in recovered['declarations']] == list(occurrences)
    assert all(d['source_context'].rstrip('。') == d['text'].rstrip('。') for d in recovered['declarations'])
    assert [row['experiment_section_ids'] for row in recovered['mappings']] == [['first-result'], ['second-result']]
    if thermal:
        assert [d['condition'] for d in recovered['declarations']] == ['120 ℃', '120～140 ℃']
    assert n.validate_structure(recovered, context, model)
