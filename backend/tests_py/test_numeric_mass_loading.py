import pytest
import numeric_consistency as n


@pytest.mark.parametrize('spelling',['mg S·gcat-1','mg S/gcat','mg S·g_cat⁻¹'])
def test_mass_loading_is_one_quantity_and_not_a_formula_index(spelling):
    source = f'样品处理后，穿透容量达到4182.5 {spelling}。'
    candidates, _ = n.numeric_candidates(source)
    assert [(c['value'],c.get('unit')) for c in candidates] == [('4182.5','mg S/gcat')]
    assert n.numeric_values(f'4182.5 {spelling}') == {'4182.5'}


def test_observation_interval_stays_attached_to_the_assessed_outcome():
    source = '在120 °C连续运行239h，穿透容量达到4182.5 mg S·gcat-1。另一次测得稳定运行时长为274 h。'
    candidates,_=n.numeric_candidates(source)
    assert any(c['value']=='239' and c.get('role')=='comparison_condition' for c in candidates)
    assert any(c['value']=='274' and c.get('unit')=='h' and c.get('role')!='comparison_condition' for c in candidates)

def test_idle_clock_setting_does_not_become_a_duration_measurement():
    candidates, _ = n.numeric_candidates('静置设备，观察周期默认6 h。')
    assert not any(c['value']=='6' and c.get('unit')=='h' for c in candidates)


def test_observed_completion_time_is_a_result_under_the_stated_temperature():
    source = '以完整包装盒为底物，催化剂\n在50 ℃下反应30 h 即完成绝大部分材料的解聚。'
    candidates, _ = n.numeric_candidates(source)
    assert [(item['value'], item.get('role'), item.get('unit')) for item in candidates] == [
        ('50', 'comparison_condition', None), ('30', None, 'h'),
    ]
    context = {'abstract': source, 'abstract_spans': n.abstract_spans(source), 'numeric_candidates': candidates}
    assert n._uncovered_structure_candidates([], context) == [{'abstract_span_id': 'a1', 'value': '30', 'unit': 'h'}]


def test_scheduled_reading_does_not_become_an_observed_completion_time():
    source = '计划将试件在50 ℃下反应30 h 后进行离线测定。'
    candidates, _ = n.numeric_candidates(source)
    assert not any(item.get('unit') == 'h' and item.get('role') != 'comparison_condition' for item in candidates)
