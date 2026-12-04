"""Ground capacity and cycling-duration claims in native electrochemical results."""
import pytest

import numeric_consistency as numeric


@pytest.mark.parametrize('unit', ['mAh g⁻¹', 'mAh g-1', 'mAh/g'])
def test_measured_specific_capacity_is_admitted_with_the_printed_value_offsets(unit):
    source = f'在2.0 C 高倍率下仍能保持约35 {unit}的容量，展现出优异的界面动力学。'
    candidates, _ = numeric.numeric_candidates(source)

    assert [(row['value'], row.get('unit'), source[row['start']:row['end']]) for row in candidates] == [
        ('35', 'mAh/g', '35'),
    ]
    assert numeric.numeric_values(source) == {'2', '35'}
    assert numeric.numeric_values(f'约35 {unit}') == {'35'}


def test_conversion_constant_and_chemical_identifier_are_not_specific_capacity_results():
    candidates, _ = numeric.numeric_candidates('电池以1.0 C（1 C = 128.8 mAh g-1）为倍率，配方标记为Mg(ONf)2。')

    assert not any(row.get('unit') == 'mAh/g' for row in candidates)


def _cycling_case(text):
    section = {'section_id': 'results', 'title': '3.3 结果与讨论', 'parent_id': 'chapter',
               'page': 52, 'heading_line_ids': ['result-heading'], 'block_ids': []}
    blocks = [
        {'block_id': f'figure-{i}', 'source_node_id': f'figure-{i}', 'section_id': 'results',
         'block_type': 'Caption', 'page': 51, 'text': f'图3-{i} Mg(ONf)₂ 电解液测试曲线。'}
        for i in range(1, 9)
    ]
    blocks.append({'block_id': 'cycle-experiment', 'source_node_id': 'cycle-experiment', 'section_id': 'results',
                   'block_type': 'Paragraph', 'page': 52, 'text': text,
                   'provenance': [{'page_index': 51, 'line_id': 'p51-b5-l0', 'bbox': [85, 150, 525, 172]}]})
    model = {'sections': {'chapter': {'section_id': 'chapter', 'title': '第三章 电解液',
                                      'parent_id': None, 'block_ids': []}, 'results': section},
             'pages': {52: {'lines': [{'id': 'result-heading', 'text': section['title']}]}},
             'blocks': blocks, 'navigation': {'version': 'test'}}
    declaration = {'id': 'd1', 'number': '1300', 'unit': 'h', 'metric': '稳定循环时间',
                   'comparison': 'absolute', 'condition': 'Mg||Mg对称电池，0.1 mA cm-2，0.05 mAh cm-2',
                   'text': 'Mg||Mg对称电池实现了超过1300 小时的稳定循环。'}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'chapter', 'experiment_section_ids': ['results']}
    return model, declaration, mapping


def test_cycling_duration_recalls_source_bound_result_over_unrelated_captions():
    source = ('在0.1 mA cm-2 和0.05 mAh cm-2 条件下组装了Mg||Mg 对称电池。'
              'Mg(ONf)2 体系可以稳定循环1300 h 以上，过电位维持在0.1 V 左右。')
    model, declaration, mapping = _cycling_case(source)
    candidates, _ = numeric.retrieve_candidates([declaration], [mapping], model, top_k=2)

    evidence, = [row for row in candidates if row['source_node_id'] == 'cycle-experiment']
    assert evidence['is_primary'] and evidence['text'] == source
    assert any(row['is_primary'] and row['block_type'] == 'Caption' for row in candidates)


@pytest.mark.parametrize('source', [
    '组装SS||Mg 不对称电池。Mg(ONf)2 体系可以稳定循环1300 h 以上。',
    '组装Mg||Mg 对称电池。设置1300 h为测试仪器的时间上限，尚未开展实验。',
    '组装Mg||Mg 对称电池；另有SS||Mg 不对称电池可以稳定循环1300 h 以上。',
])
def test_duration_recall_does_not_promote_unmatched_cell_or_test_setting(source):
    model, declaration, mapping = _cycling_case(source)
    candidates, _ = numeric.retrieve_candidates([declaration], [mapping], model, top_k=2)

    assert not any(row['source_node_id'] == 'cycle-experiment' and row['is_primary'] for row in candidates)
