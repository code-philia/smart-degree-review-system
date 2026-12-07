import numeric_consistency as numeric


def test_mass_flow_outcomes_keep_their_native_unit_and_composition_conditions():
    measures, _ = numeric.numeric_candidates(
        '当两组样品的掺合\n比例由12%降至6%时，处理速率由4.5升至8.0 g/s。')
    assert [(row['value'], row.get('role'), row.get('unit')) for row in measures] == [
        ('12', 'comparison_condition', None), ('6', 'comparison_condition', None),
        ('4.5', None, 'g/s'), ('8', None, 'g/s'),
    ]
    assert [row[0] for row in numeric._locator_numeric_readings(
        '处理速率由\n4.5升至8.0 g/s。', 'g/s')] == ['4.5', '8']


def test_mass_flow_search_preserves_unit_and_distinguishes_later_unrelated_numbers():
    values = list(numeric._locator_numeric_readings(
        '浓度由 4.5 升至 8.0。处理速率为 4.5 kg/s，耗时 8 s。', 'g/s'))
    assert not values
    result = list(numeric._locator_numeric_readings('观察到出口质量流量为 4.5 kg·s⁻¹。', 'kg/s'))
    assert [row[0] for row in result] == ['4.5']


def test_observed_composition_change_can_still_be_a_result():
    measures, _ = numeric.numeric_candidates('测得最终产物含量由12%升至36%。')
    assert [(row['value'], row.get('role')) for row in measures] == [('12', None), ('36', None)]


def test_native_result_admission_uses_a_literal_rate_with_its_metric():
    assert numeric._authored_mass_flow_result('在这一组成下，处理速率由4.5增至8.0 g/s')
    assert numeric._authored_mass_flow_result('入口温度调整后，出口质量流量为8 kg/s')
    assert not numeric._authored_mass_flow_result('预设进样速率为8.0 g/s')
    assert not numeric._authored_mass_flow_result('如果能够使速率由4.5增至8.0 g/s，则容量可能足够')
    assert not numeric._authored_mass_flow_result('速度由4.5增至8.0，样品固体质量为 6 g')
