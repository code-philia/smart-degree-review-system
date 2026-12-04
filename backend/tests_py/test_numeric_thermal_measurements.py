"""Measured thermal results keep native values, units, and source offsets."""
import numeric_consistency as numeric


def test_ordered_rmse_results_share_the_trailing_celsius_unit():
    text = '偏冷、中性、偏热及\n动态环境组的平均RMSE 分别为0.34、0.38、0.17 和0.24℃，模型预测结果良好。'
    candidates, _ = numeric.numeric_candidates(text)

    assert [(row['value'], row['unit'], text[row['start']:row['end']]) for row in candidates] == [
        ('0.34', '℃', '0.34'), ('0.38', '℃', '0.38'), ('0.17', '℃', '0.17'), ('0.24', '℃', '0.24'),
    ]


def test_scientific_flux_and_power_density_are_grounded_atomic_values():
    text = ('典型偏热工况下模型计算的出汗质量通量峰值约为3.2×10-5\nkg/(m2·s)，'
            '典型偏冷工况下肌肉寒颤体积产热率峰值约为58 W/m³。')
    candidates, _ = numeric.numeric_candidates(text)

    assert [(row['value'], row['unit'], text[row['start']:row['end']]) for row in candidates] == [
        ('0.000032', 'kg/(m²·s)', '3.2×10-5'), ('58', 'W/m³', '58'),
    ]
    assert numeric.numeric_values('3.2e-05') == {'0.000032'}
    assert numeric.numeric_values(text) == {'0.000032', '58'}


def test_explicit_scientific_sign_is_preserved_in_the_value_and_source():
    text = '测得净质量通量为−3.2×10⁻⁵ kg/(m²·s)。'
    candidate, = numeric.numeric_candidates(text)[0]
    assert candidate['value'] == '-0.000032'
    assert text[candidate['start']:candidate['end']] == '−3.2×10⁻⁵'
    assert numeric.numeric_values(text) == {'-0.000032'}


def test_validation_temperature_and_cohort_count_are_comparison_context():
    text = ('采用22 组已发表的睡眠实验工况对模型进行验证，环境温度为10～32℃，'
            '床寝系统整体热阻为1.64～4.30clo。结果表明，模型预测平均皮肤温度的均方根误差'
            '\n（RMSE）为0.10～0.74℃，22 组工况的平均RMSE 为0.32℃。')
    candidates, _ = numeric.numeric_candidates(text)
    measured = {row['value'] for row in candidates if row.get('role') != 'comparison_condition'}
    context = {(row['abstract_span_id'], row['value']) for row in candidates if row.get('role') == 'comparison_condition'}

    assert {('a1', '10'), ('a1', '32'), ('a2', '22')} <= context
    assert {'0.1', '0.74', '0.32'} <= measured
    assert not {'10', '32', '22'} & measured


def test_metric_identifier_and_non_result_expression_do_not_gain_measurements():
    text = '型号RMSE20 的标记是A58，公式示例写成3.2×10-5；不报告实验结论。'
    candidates, _ = numeric.numeric_candidates(text)

    assert not {'20', '58', '0.000032'} & {row['value'] for row in candidates}
