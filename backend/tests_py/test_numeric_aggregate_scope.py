import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


@pytest.mark.parametrize('summary_value', ['23.4', '30.5'])
def test_native_aggregate_evidence_recalled_for_a_percent_claim_mapped_to_individual_cases(summary_value):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    for index, (sid, title, paragraphs) in enumerate([
        ('total', '4.2 总体性能对比', ['所提方法的平均进度恢复率达到', summary_value + '%。']),
        ('samples', '4.3 分场景分析', ['场景A1的进度恢复率为88%。']),
        ('unrelated', '4.4 相关工作', ['另一项研究的平均进度恢复率达到23.4%。']),
    ]):
        page = 17 + index
        model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'page': page, 'title': title,
                                  'heading_line_ids': [sid + '-line'], 'heading_node_id': sid + '-heading'}
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        for par_index, paragraph in enumerate(paragraphs):
            node = f'{sid}-{par_index}'
            model['blocks'].append({
                'block_id': node, 'source_node_id': node, 'section_id': sid, 'page': page,
                'block_type': 'Paragraph', 'text': paragraph, 'provenance': [
                    {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1, 'bbox': [10, 80, 250, 100]},
                ],
            })
    declaration = {
        'id': 'd1', 'number': '23.4', 'unit': '%', 'metric': '进度恢复率',
        'text': '平均进度恢复率达到23.4%。',
        'source_context': '在全部场景中，平均进度恢复率达到23.4%。',
    }
    mapping = {'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': ['samples']}

    result, _ = n.retrieve_candidates([declaration], [mapping], model)

    assert any(c['text'] == summary_value + '%。' and c['is_primary']
               and c['aggregate_measurement_scope'] == 'study_summary' for c in result)
    assert any(c['source_node_id'] == 'samples-0' and c['aggregate_measurement_scope'] == 'individual_case' for c in result)
    assert not any(c['section_id'] == 'unrelated' for c in result)

    single_case = {**declaration, 'text': '场景A1的进度恢复率达到23.4%。',
                   'source_context': '场景A1的进度恢复率达到23.4%。'}
    case_candidates, _ = n.retrieve_candidates([single_case], [mapping], model)
    assert not any(c['section_id'] == 'total' for c in case_candidates)
