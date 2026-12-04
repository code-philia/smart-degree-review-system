"""Recover only a native, same-sample pair of measured coating percentages."""
import copy

import pytest

import numeric_consistency as numeric
from test_numeric_source_contract import source_structure


_PAIR = 'S4 的孔隙率和界面有效接触率分别\n为8.0%和96.6%。'
_WITNESS = '在已测试样品中，S4（A₂B₁C₂）具有最低孔隙率（8.0%）、最低分散系数（0.34）和最高界面有效接触率（96.6%）。'


def _case(witness=_WITNESS):
    _, model, context, structure = source_structure('本文提出涂层试验。准确率92.5%。' + _PAIR)
    model['navigation'] = {'version': 'native-test'}
    section = model['sections']['exp']
    section.update(page=8, heading_line_ids=['native-experiment'])
    model['pages'][8]['lines'] = [{'id': 'native-experiment', 'text': section['title']}]
    body = next(b for b in model['blocks'] if b['source_node_id'] == 'data')
    body['text'] = witness
    return model, context, numeric.resolve_structure(structure, context, model), body


def test_design_notation_and_thermal_failure_conditions_do_not_add_result_obligations():
    source = ('建立两步L₉ (3³)正交试验，通过力学测试评价结构可靠性。'
              '在500±10 ℃炉温的\n热循环条件下，以20%表面剥落为失效判据，'
              'P3 的寿命均值为183 次，较P6 提高43.0%。')
    candidates, excluded = numeric.numeric_candidates(source)

    assert any(item['value'] == '3' and item['reason'] == 'identifier_or_metric_index' for item in excluded)
    assert {'10', '20'} <= {item['value'] for item in candidates if item.get('role') == 'comparison_condition'}
    assert {item['value'] for item in candidates if item.get('role') != 'comparison_condition'} == {'183', '43'}


def test_measured_temperature_and_peeling_result_are_not_classified_as_test_settings():
    candidates, _ = numeric.numeric_candidates('实验测得平均室内温度为10 ℃。实验测得测试后的表面剥落率为20%。')

    assert {item['value'] for item in candidates if item.get('role') != 'comparison_condition'} == {'10', '20'}


@pytest.mark.parametrize('witness', [_WITNESS, _WITNESS.replace('96.6%', '95.2%')])
def test_omitted_pair_recovers_both_number_metric_bindings_without_deciding_verdict(witness):
    model, context, structure, body = _case(witness)
    original = copy.deepcopy(structure)
    recovered, resolved_model, pending, _ = numeric.recover_structure_subset([structure], context, model)

    assert not pending
    assert numeric.validate_structure(recovered, context, resolved_model)
    pair = [d for d in recovered['declarations'] if d.get('abstract_span_id') == 'a3']
    assert [(d['metric'], set(numeric.numeric_values(str(d['number']))), d['condition']) for d in pair] == [
        ('孔隙率', {'8'}, 'S4'), ('界面有效接触率', {'96.6'}, 'S4'),
    ]
    assert not any('status' in d for d in pair)
    mappings = [m for m in recovered['mappings'] if m['declaration_id'] in {d['id'] for d in pair}]
    candidates, _ = numeric.retrieve_candidates(pair, mappings, model)
    assert {c['declaration_id'] for c in candidates if c['source_node_id'] == body['source_node_id'] and c['is_primary']} == {
        d['id'] for d in pair}
    assert structure == original


@pytest.mark.parametrize('defect', [
    'wrong_sample', 'split_sample', 'single_measurement', 'unbound_body', 'unbound_heading', 'planned_values',
])
def test_unproven_source_never_creates_paired_declarations(defect):
    model, context, structure, body = _case()
    if defect == 'wrong_sample':
        body['text'] = _WITNESS.replace('S4', 'S5')
    elif defect == 'split_sample':
        body['text'] = 'S4 具有最低孔隙率（8.0%），S5 的界面有效接触率为96.6%。'
    elif defect == 'single_measurement':
        body['text'] = '在已测试样品中，S4 具有最低孔隙率（8.0%）。'
    elif defect == 'unbound_body':
        body['provenance'] = []
    elif defect == 'unbound_heading':
        model['pages'][8]['lines'] = []
    elif defect == 'planned_values':
        body['text'] = '拟通过测试确认，S4 的孔隙率为8.0%，界面有效接触率为96.6%。'
    recovered, _, _, _ = numeric.recover_structure_subset([structure], context, model)

    assert [d['id'] for d in recovered['declarations']] == ['d1']
    assert {item['value'] for item in numeric._uncovered_structure_candidates(recovered['declarations'], context)} == {'8', '96.6'}
