import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def setup(*, bands=2, disclaimer='', specific=True, duplicate=False, missing=False, wrong_table=False):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'native-fixture'}
    model['sections']['exp'].update(page=8, heading_line_ids=['exp-line'])
    model['pages'][8] = {'lines': [{'id': 'exp-line', 'text': model['sections']['exp']['title']}]}
    model['sections']['scene'] = {
        'section_id': 'scene', 'parent_id': 'exp', 'heading_node_id': 'scene', 'page': 10,
        'title': '3.4.1 场景得分排序', 'heading_line_ids': ['scene-line'],
    }
    model['pages'][10] = {'lines': [{'id': 'scene-line', 'text': '3.4.1 场景得分排序'}]}
    captions = [('scene-count', 10, 'Paragraph', '对4项场景进行逐项评分，见表4-2。'),
                ('scene-caption', 11, 'Caption', '表4-2 场景评分'),
                ('scene-distribution', 12, 'Paragraph',
                 ('表4-3' if wrong_table else '表4-2') +
                 ('列出了不同档位的实际得分。' if specific else '给出了预设等级的计分规则。'))]
    for node, page, kind, text in captions:
        model['blocks'].append({
            'section_id': 'scene', 'source_node_id': node, 'page': page, 'block_type': kind,
            'block_id': node, 'text': disclaimer + text if node == 'scene-distribution' else text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1, 'bbox': [50, 90, 480, 107]}],
        })
    matrix = [['名次', '编号', '场景', '得分'],
              ['1','A01','场景一','4.50'], ['1','A02','场景二','4.50'],
              ['3','A02' if duplicate else 'A03','场景三','1.25'], ['3','A04','场景四','1.25']]
    cells = [{'row_index': index, 'bbox': [55, 130+index*20, 480, 149+index*20], 'cells': [
        {'column_index': column, 'row_index': index, 'text': text,
         'bbox': [60+column*90, 130+index*20, 140+column*90, 149+index*20],
         'native_spans': [] if missing and index == 4 and column == 3 else [{'text': text}]}
        for column,text in enumerate(row)]} for index,row in enumerate(matrix)]
    model['tables'] = [{
        'section_id': 'scene', 'table_id': 'p11-t1', 'caption': '表4-2 场景评分',
        'source_node_ids': ['scene-caption'], 'page': 11, 'bbox': [55, 125, 480, 240],
        'rows': cells, 'matrix': matrix, 'row_count': 5, 'column_count': 4,
        'cross_page': False, 'reliability': 'limited', 'native_cells_grounded': True,
        'limitations': ['merged_or_multilevel_header_cells', 'ambiguous_native_header_relationships'],
    }]
    context = n.structure_context({
        'chinese_abstract': f'完成4项场景评价，得到{bands}个得分档位，得分范围为1.25～4.50分。'
    }, model)
    result = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '原文可复核', 'suggestion': ''} for key in sorted(n.CONDITIONS)
    ]}
    return model, context, result


def recover(model, context, result):
    return n._recover_uncovered_structure(result, model, context, n._uncovered_structure_candidates([], context),
        lambda prompt, *, compact: {'claims': []}, None, counterpart_abstract='', whole_body=True)


def test_scenario_rows_and_occupied_bands_are_independent_observed_counts():
    model, context, result = setup()
    actual, actions = recover(model, context, result)
    assert [(d['metric'], d['number']) for d in actual['declarations']] == [('场景数', '4'), ('得分档位数', '2'), ('得分范围', '1.25～4.50')]
    assert len(actions) == 3
    assert all(m['experiment_section_ids'] == ['scene'] for m in actual['mappings'])
    records, _ = n.retrieve_candidates(actual['declarations'], actual['mappings'], model)
    for did in {d['id'] for d in actual['declarations']}:
        table = next(row['table_structure'] for row in records
                     if row['declaration_id'] == did and row.get('table_structure', {}).get('reliability') == 'reliable')
        assert table['matrix'] == [['编号','得分'], ['A01','4.50'], ['A02','4.50'], ['A03','1.25'], ['A04','1.25']]


def test_a_conflicting_band_claim_keeps_the_observed_scores_as_competing_evidence():
    model, context, result = setup(bands=3)
    actual, _ = recover(model, context, result)
    assert next(d['number'] for d in actual['declarations'] if d['metric'] == '得分档位数') == '3'
    records, _ = n.retrieve_candidates(actual['declarations'], actual['mappings'], model)
    grounded = next(row['table_structure'] for row in records
                    if row.get('table_structure', {}).get('reliability') == 'reliable')
    assert {row[-1] for row in grounded['matrix'][1:]} == {'1.25','4.50'}


@pytest.mark.parametrize('invalid', [
    {'disclaimer':'计划采用此表。假设'}, {'specific':False}, {'duplicate':True}, {'missing':True}, {'wrong_table':True},
])
def test_no_score_distribution_is_inferred_from_unproved_row_scope(invalid):
    model, context, result = setup(**invalid)
    actual, actions = recover(model, context, result)
    assert not actual['declarations']
    assert not actions


def test_day_and_night_scores_keep_both_native_scenario_labels():
    model, _, result = setup()
    table = model['tables'][0]
    table['matrix'][0][2] = '场景问题需求名称'
    table['rows'][0]['cells'][2].update(text='场景问题需求名称', native_spans=[{'text': '场景问题需求名称'}])
    labels = ['近光灯夜间低速两轮车切入', '白天低速两轮车切入',
              '夜间低速小车切入', '白天低速小车切入']
    for index, label in enumerate(labels, 1):
        table['matrix'][index][2] = label
        table['rows'][index]['cells'][2].update(text=label, native_spans=[{'text': label}])
    context = n.structure_context({
        'chinese_abstract': '完成4项场景评价，得到2个得分档位，得分范围为1.25～4.50分。'
                            '其中，白天和夜间低速两轮车切入需求均获得4.50分。'
    }, model)
    actual, _ = recover(model, context, result)
    score = next(d for d in actual['declarations'] if d['abstract_span_id'] == 'a2')
    assert score['unit'] == '分'
    assert not n._uncovered_structure_candidates(actual['declarations'], context)
    candidates, _ = n.retrieve_candidates(actual['declarations'], actual['mappings'], model)
    proof = next(row['table_structure']['matrix'] for row in candidates
                 if row['declaration_id'] == score['id'] and row.get('table_structure', {}).get('reliability') == 'reliable')
    assert proof[0] == ['编号', '场景问题需求名称', '得分']
    assert {row[1] for row in proof[1:] if row[2] == '4.50'} == set(labels[:2])


def test_score_range_points_stay_attached_to_both_literals():
    values, _ = n.numeric_candidates('完成4项场景评价，得到2个实际得分档位，得分范围为1.25～4.50分。')
    assert {row['value'] for row in values if row.get('unit') == '分'} == {'1.25', '4.5'}
