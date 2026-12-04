import numeric_consistency as n
from test_numeric_consistency import fixture


def test_indexed_texture_retrieval_recalls_the_named_pair_and_retain_competing_measurements():
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    study_rows = [
        ('proved', '3.1 典型组织', '同批电沉积铜（111）RTC为97.68%，（220）RTC为99.78%。'),
        ('other-setting', '3.2 添加浓度结果', '未添加时（111）RTC为93.24%，（220）RTC为98.01%。'),
        ('quotation', '3.3 相关工作', '前人研究表明（111）RTC为97.68%，（220）RTC为99.78%。'),
    ]
    for offset, (sid, title, prose) in enumerate(study_rows):
        page = 17 + offset
        model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'page': page, 'title': title,
                                  'heading_line_ids': [sid + '-line'], 'heading_node_id': sid + '-heading'}
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        model['blocks'].append({
            'block_id': sid, 'source_node_id': sid, 'section_id': sid, 'page': page,
            'block_type': 'Paragraph', 'text': prose, 'provenance': [
                {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1, 'bbox': [10, 80, 250, 100]},
            ],
        })
    declaration = {'id': 'd1', 'number': '97.68', 'unit': '%', 'metric': '相对织构系数',
                   'text': '（111）和（220）薄膜的相对织构系数（RTC）分别是97.68%和99.78%。'}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': ['other-setting']}
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model)
    assert any(c['source_node_id'] == 'proved' and c['is_primary'] and c['miller_index_target'] == '(111)'
               for c in candidates)
    assert any(c['source_node_id'] == 'other-setting' and '93.24%' in c['text'] for c in candidates)
    assert not any(c['source_node_id'] == 'quotation' for c in candidates)

    wrong_metric = {**declaration, 'text': '（111）和（220）薄膜的硬度分别是97.68%和99.78%。', 'metric': '硬度'}
    candidates, _ = n.retrieve_candidates([wrong_metric], [mapping], model)
    assert not any(c['source_node_id'] == 'proved' for c in candidates)
