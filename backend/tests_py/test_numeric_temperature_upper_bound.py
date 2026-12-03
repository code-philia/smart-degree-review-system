"""An air/water temperature error bound needs a joint summary and an independent measurement."""
import pytest

from numeric_statistical_evidence import conservative_guard


def _native(node, section, page, text):
    return {'block_id': node, 'source_node_id': node, 'section_id': section, 'page': page,
            'block_type': 'Paragraph', 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'bbox': [20, 30, 190, 60], 'line_id': f'p{page - 1}-b1-l0'}]}


def _case():
    measured = _native('water-measurement', 'water-comparison', 202,
                       '若以实测为基准，时间最大偏差为17.2%，温度值最大偏差为5.0%。'
                       '温升曲线的实测数据\n与仿真结果一致性较好，实时温度的最大误差为5.0%。')
    summary = _native('summary-results', 'summary', 214,
                      '实时温度的实测数\n据与仿真结果空气中最大误差为3.7%，水下最大误差为5.0%。')
    source = {'sections': {
        'chapter': {'title': '第6章 实验验证', 'parent_id': None},
        'air': {'title': '6.3 空气中温升实验', 'parent_id': 'chapter'},
        'water': {'title': '6.4 换能器水下温升实验', 'parent_id': 'chapter'},
        'water-comparison': {'title': '6.4.2 实测与计算结果对比分析', 'parent_id': 'water'},
        'summary': {'title': '6.6 本章小结', 'parent_id': 'chapter'},
        'other-chapter': {'title': '第7章 后续实验', 'parent_id': None},
    }, 'blocks': [measured, summary]}
    row = {'declaration_id': 'd2', 'status': 'consistent', 'reason': '水下与空气中的温升实测对比支持上限。',
           'declaration': {'text': '实测温升曲线与仿真结果最大误差不超过5%', 'metric': '最大误差',
                           'number': 5, 'unit': '%', 'comparison': 'absolute'},
           'evidence': [_cite(measured), _cite(summary)]}
    mapping = {'declaration_id': 'd2', 'chapter_id': 'chapter', 'experiment_section_ids': ['air']}
    return row, measured, summary, source, mapping


def _cite(block):
    return {**{key: block[key] for key in ('block_id', 'section_id', 'source_node_id', 'page')}, 'quote': block['text']}


def test_joint_summary_and_independent_worst_cohort_prove_temperature_upper_bound():
    row, _, _, source, mapping = _case()

    assert conservative_guard([row], model=source, mappings=[mapping]) == []
    assert row['status'] == 'consistent'
    evidence, = row['statistical_evidence']
    assert evidence['cohort_maxima'] == {'空气中': '3.7', '水下': '5.0'}
    assert evidence['summary']['page'] == 214
    assert [item['page'] for item in evidence['measurements']] == [202]


@pytest.mark.parametrize('defect', [
    'missing_body_citation', 'missing_summary_citation', 'single_summary_cohort', 'unrelated_summary_metric',
    'other_chapter', 'incorrect_body_cohort', 'missing_pdf_provenance', 'body_only_time', 'summary_above_bound',
    'body_below_cohort_maximum', 'truncated_body_quote', 'missing_temperature_mapping', 'specific_condition',
    'value_not_upper_bound', 'competing_higher_temperature', 'competing_higher_joint_summary',
    'higher_in_comparison_subsection', 'higher_in_native_temperature_table',
])
def test_unproven_temperature_upper_bounds_remain_inconclusive(defect):
    row, measured, summary, source, mapping = _case()
    if defect == 'single_summary_cohort':
        summary['text'] = summary['text'].replace('空气中最大误差为3.7%，', '')
    elif defect == 'unrelated_summary_metric':
        summary['text'] = summary['text'].replace('实时温度', '升温所需时间')
    elif defect == 'other_chapter':
        source['sections']['water']['parent_id'] = 'other-chapter'
    elif defect == 'incorrect_body_cohort':
        source['sections']['water']['title'] = '6.4 换能器空气中温升实验'
    elif defect == 'missing_pdf_provenance':
        measured['provenance'][0]['page_index'] = 30
    elif defect == 'body_only_time':
        measured['text'] = measured['text'].replace('温度值最大偏差', '时间最大偏差').replace('实时温度的', '时间的')
    elif defect == 'summary_above_bound':
        summary['text'] = summary['text'].replace('3.7%', '6.0%')
    elif defect == 'body_below_cohort_maximum':
        measured['text'] = measured['text'].replace('5.0%', '4.8%')
    elif defect == 'missing_temperature_mapping':
        source['sections']['air']['title'] = '6.3 声学实验'
    elif defect == 'specific_condition':
        row['declaration']['condition'] = '工况A'
    elif defect == 'value_not_upper_bound':
        row['declaration']['text'] = '实测温升曲线与仿真结果最大误差为5%'
    elif defect == 'competing_higher_temperature':
        source['blocks'].append(_native('another-result', 'air', 198,
                                        '实测数据与仿真结果比较，温度值最大偏差为6.4%。'))
    elif defect == 'competing_higher_joint_summary':
        source['blocks'].append(_native('another-summary', 'summary', 215,
                                        '实时温度的实测数据与仿真结果空气中最大误差为6.4%，水下最大误差为5.0%。'))
    elif defect == 'higher_in_comparison_subsection':
        source['blocks'].append(_native('comparison-maximum', 'water-comparison', 203, '温度值最大偏差为6.4%。'))
    elif defect == 'higher_in_native_temperature_table':
        caption = _native('extra-table-caption', 'water-comparison', 203, '表 6-4 温升曲线实测与仿真结果')
        source['blocks'].append(caption)
        source['tables'] = [{
            'table_id': 'extra-table', 'section_id': 'water-comparison', 'page': 203,
            'caption': caption['text'], 'source_node_ids': ['extra-table-caption'], 'bbox': [20, 70, 190, 150],
            'native_cells_grounded': True, 'native_header_paths': [['工况'], ['温度值最大偏差', '(%)']],
            'matrix': [['工况', '温度值最大偏差'], ['壳区', '6.4%']], 'row_count': 2, 'column_count': 2,
        }]

    row['evidence'] = [_cite(measured), _cite(summary)]
    if defect == 'missing_body_citation':
        row['evidence'].pop(0)
    elif defect == 'missing_summary_citation':
        row['evidence'].pop()
    elif defect == 'truncated_body_quote':
        row['evidence'][0]['quote'] = '实时温度的最大误差为5.0%'

    assert conservative_guard([row], model=source, mappings=[mapping])
    assert row['status'] == 'inconclusive'
