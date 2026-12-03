"""A modal theory error maximum requires a complete, verified native comparison."""
from copy import deepcopy

import pytest

from numeric_statistical_evidence import conservative_guard


def _case():
    matrix = [
        ['模', '模态', '理论', '理论值', '仿真-模态'],
        ['态', '实验', '值', '-模态', '实验误差'],
        ['阶次', '(Hz)', '(Hz)', '实验误', None],
        [None, None, None, '差', None],
        ['1', '9232', '9017', '-2.33%', '-2.02%'],
        ['2', '12136', '12440', '2.50%', '-0.77%'],
        ['3', '19752', '20251', '2.53%', '-3.79%'],
        ['4', '23304', '-', '-', '4.40%'],
    ]
    table = {
        'table_id': 'p94-t1', 'page': 94, 'section_id': 'experiment', 'strategy': 'native_rules',
        'caption': '表2-6 固有频率的理论、仿真与实验对比', 'source_node_ids': ['caption'],
        'bbox': [50, 220, 490, 450], 'matrix': matrix, 'native_cells_grounded': True,
        'row_count': len(matrix), 'column_count': len(matrix[0]), 'limitations': ['merged_or_multilevel_header_cells'],
        'native_header_paths': [['模', '态', '阶次'], ['模态', '实验', '(Hz)'], ['理论', '值', '(Hz)'],
                                ['理论值', '-模态', '实验误', '差'], ['仿真-模态', '实验误差']],
    }
    source = {
        'sections': {'chapter': {'parent_id': None}, 'experiment': {'parent_id': 'chapter'}},
        'blocks': [{'block_id': 'caption-b', 'source_node_id': 'caption', 'section_id': 'experiment',
                    'page': 94, 'text': table['caption'], 'provenance': [{'bbox': [70, 195, 410, 210]}]}],
        'tables': [table],
    }
    mapping = {'declaration_id': 'd1', 'chapter_id': 'chapter', 'experiment_section_ids': ['experiment']}
    row = {
        'declaration_id': 'd1', 'status': 'consistent', 'reason': '表中比较结果吻合',
        'declaration': {'text': '所\n测模态的理论值与实验结果最大误差仅为2.53%',
                        'metric': '最大误差', 'unit': '%', 'number': '2.53', 'comparison': 'absolute',
                        'dataset': '', 'method': '', 'baseline': '', 'condition': ''},
        'evidence': [{'block_id': 'p94-t1', 'section_id': 'experiment', 'page': 94,
                      'quote': '3 | 19752 | 20251 | 2.53% | -3.79%'}],
    }
    return row, table, source, mapping


def test_complete_modal_column_proves_exact_maximum_despite_other_comparators():
    row, table, source, mapping = _case()
    original = deepcopy(table)

    assert conservative_guard([row], model=source, mappings=[mapping]) == []
    assert row['status'] == 'consistent'
    proof, = row['statistical_evidence']
    assert proof['maximum'] == '2.53'
    assert proof['comparison_count'] == 3
    assert table == original


@pytest.mark.parametrize('defect', [
    'wrong_claim', 'extra_condition', 'wrong_comparator', 'mismatched_operand_unit', 'same_number_wrong_sign',
    'wrong_denominator', 'zero_measured', 'missing_result', 'unpaired_dash', 'missing_other_cell',
    'missing_source', 'unselected', 'incomplete_rows', 'single_comparison',
])
def test_modal_maximum_does_not_bypass_source_or_scope_failures(defect):
    row, table, source, mapping = _case()
    if defect == 'wrong_claim':
        row['declaration']['text'] = '所测模态的仿真值与实验结果最大误差为2.53%'
    elif defect == 'extra_condition':
        row['declaration']['condition'] = '工况A'
    elif defect == 'wrong_comparator':
        table['native_header_paths'][3][0] = table['matrix'][0][3] = '仿真值'
    elif defect == 'mismatched_operand_unit':
        table['native_header_paths'][2][-1] = table['matrix'][2][2] = '(kHz)'
    elif defect == 'same_number_wrong_sign':
        table['matrix'][4][3] = '2.33%'
    elif defect == 'wrong_denominator':
        table['matrix'][4][3] = '-2.38%'
    elif defect == 'zero_measured':
        table['matrix'][4][1] = '0'
    elif defect == 'missing_result':
        table['matrix'][4][3] = None
    elif defect == 'unpaired_dash':
        table['matrix'][4][3] = '-'
    elif defect == 'missing_other_cell':
        table['matrix'][4][4] = None
    elif defect == 'missing_source':
        table['source_node_ids'] = []
    elif defect == 'unselected':
        row['evidence'][0]['block_id'] = 'other'
    elif defect == 'incomplete_rows':
        table['row_count'] += 1
    else:
        table['matrix'][4][2:4] = ['-', '-']
        table['matrix'][5][2:4] = ['-', '-']

    assert conservative_guard([row], model=source, mappings=[mapping])
    assert row['status'] == 'inconclusive'
    assert 'statistical_evidence' not in row


def test_larger_same_column_error_prevents_consistency_and_preserves_verifier_conflict():
    row, table, source, mapping = _case()
    table['matrix'].append(['5', '10000', '9650', '-3.50%', '1.00%'])
    table['row_count'] += 1
    purported_agreement = deepcopy(row)

    assert conservative_guard([purported_agreement], model=source, mappings=[mapping])
    assert purported_agreement['status'] == 'inconclusive'
    row.update(status='inconsistent', reason='实验结果中的有符号误差为-3.50%，其幅度超过摘要的2.53%。')
    row['evidence'][0]['quote'] = '5 | 10000 | 9650 | -3.50% | 1.00%'
    assert conservative_guard([row], model=source, mappings=[mapping]) == []
    assert row['status'] == 'inconsistent'
