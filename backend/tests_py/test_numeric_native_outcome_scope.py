import pytest

import numeric_consistency as n

from test_numeric_historical_comparison import comparison_case


def test_configuration_and_control_periods_remain_conditions():
    abstract = (
        '以智慧供能示范项目为对象（整线光伏 1.3MW，储能200kWh、充电桩1.1MW）开展综合评估：'
        '光伏自消纳率达88.2%，平准化度电成本0.13 元/kWh，内部收益率约12.8%。'
        '日前按15 分钟分辨率排全天计划；日内每15 分钟修正一次；实测调度耗时15 分钟。'
    )
    candidates, _ = n.numeric_candidates(abstract)
    by_value = {row['value']: row for row in candidates}
    assert all(by_value[value]['role'] == 'comparison_condition' for value in ('1.3', '1.1'))
    minutes = [row for row in candidates if row['value'] == '15']
    assert [row.get('role') for row in minutes] == ['comparison_condition', 'comparison_condition', None]
    assert by_value['0.13']['unit'] == '元/kWh'
    assert 'role' not in by_value['88.2']
    assert 'role' not in by_value['12.8']


@pytest.mark.parametrize(('title', 'text'), [
    ('3.3.1 沉积电压与元素相对含量', '因此，后续将沉积电 压固定为 2.5 V，尝试改进镀层。'),
    ('6.2.1 项目概况与总体目标',
     '佳县服务区自消纳率（SCR）达88.2%，平准化度电成本（LCOE）为0.13 元/kWh（仿真值）。'),
    ('6.3.4 全年运行数据分析', '投运后，项目内部收益率（IRR）约12.8%，具有良好的经济效益。'),
])
def test_native_subsection_with_explicit_outcomes_is_experimental_evidence(title, text):
    _, _, model = comparison_case(text)
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title
    assert n.experimental_support(model, 'exp')


@pytest.mark.parametrize('source', [
    '项目运行后预计光伏自消纳率显著提升，内部收益率达到12.8%。',
    '根据已有研究，内部收益率约12.8%。',
    '设备额定电压为 2.5 V，电流为20 A。',
])
def test_configuration_forecasts_and_prior_results_do_not_admit_sections(source):
    _, _, model = comparison_case(source)
    title = '3.4 设备规格与项目设想'
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title
    assert not n.experimental_support(model, 'exp')


@pytest.mark.parametrize(('title', 'text'), [
    ('3.3.1 员工规模与职称结构特征', '研发人员为375人，其中高级人员占比为23.5%。'),
    ('4.2.1 营业收入与盈利表现', '上年净利润为4820万元，本年净利润增幅达47.6%。'),
    ('4.3 初始组织', '原始组织的平均晶粒尺寸为12.8 μm，晶粒呈等轴状。'),
    ('6.3 退火后组织的力学性能', '样品的屈服强度为415 MPa，伸长率为12%。'),
    ('5.5 数值结果', '图9给出了两种工况的计算值，平均峰值降低21%。'),
    ('6.4.1 上轮问题的整改状况', '本轮完成整改12项，整改完成率为92%。'),
    ('5.2 两组患者在固定年龄的差异', '相对参照组，该组的平均距离差值为4.67 mm。'),
])
def test_native_statistical_and_measurement_sections_support_numeric_review(title, text):
    _, _, model = comparison_case(text)
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title

    assert n.experimental_support(model, 'exp')


@pytest.mark.parametrize(('title', 'text'), [
    ('4.3 初始组织', '已有研究指出平均晶粒尺寸为12.8 μm。'),
    ('4.2.1 营业收入与盈利表现', '预计下一年净利润增幅达到47.6%。'),
    ('6.3 退火后组织的力学性能', '预计样品的屈服强度为415 MPa。'),
    ('6.4.1 上轮问题的整改状况', '要求整改完成率为92%。'),
    ('5.2 两组患者在固定年龄的差异', '正常差异为3 mm。'),
])
def test_native_result_titles_require_observed_quantities(title, text):
    _, _, model = comparison_case(text)
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title

    assert not n.experimental_support(model, 'exp')


def test_named_outcomes_keep_reported_values_separate_from_specs_and_projections():
    from numeric_named_outcomes import named_outcomes

    text = (
        '预计自消纳率达90%。投运后自消纳率（SCR）达88.2%，内部收益率约12.8%。'
        '仿真结果LCOE为0.13 元/kWh。供电可靠性由独立供电的99.9%提高到99.99%。'
        '推荐的远期扩容配置方案为光伏2000kW、储能1800kWh。'
        '数据采集周期为200ms 级，切换时长同为200ms。'
    )
    assert {(row.metric, row.quantity, row.unit) for row in named_outcomes(text)} == {
        ('自消纳率', '88.2', '%'), ('内部收益率', '12.8', '%'), ('平准化度电成本', '0.13', '元/kWh'),
        ('供电可靠率', '99.99', '%'), ('远期优化光伏容量', '2000', 'kW'), ('数据采集周期', '200', 'ms'),
    }


@pytest.mark.parametrize(('abstract', 'expected'), [
    ('结果表明，选定 2.5 V 为沉积电压。', ('沉积电压', '2.5', 'V', False)),
    ('因此，后续将沉积电 压固定为 2.5 V，研究不同脉冲条件。', ('沉积电压', '2.5', 'V', False)),
    ('负荷突变时电压瞬变由60V 降至20V。', ('电压瞬变', '60 → 20', 'V', True)),
    ('变压器峰值负载率（典型日）从112%降至92%。', ('峰值负载率', '112 → 92', '%', True)),
])
def test_native_outcome_number_offsets_and_transition_order(abstract, expected):
    from numeric_named_outcomes import named_outcomes

    result, = named_outcomes(abstract)
    assert (result.metric, result.quantity, result.unit, result.before_after) == expected
    assert abstract[result.value_offset:].startswith(result.quantity.split()[0])


def test_explicit_fixed_parallel_parameters_are_not_numeric_claims():
    candidates, _ = n.numeric_candidates('将占空比和频率固定为 90% 和 10 kHz，比较不同沉积时间。')
    assert next(row for row in candidates if row['value'] == '90')['role'] == 'comparison_condition'



def test_fixed_treatments_and_per_atom_energy_keep_distinct_numeric_roles():
    from numeric_named_outcomes import named_outcomes

    abstract = (
        '缓冲层厚度分别为 6、10 和 20 μm 时，覆盖显著改善。'
        '沉积 10 min 时，粗糙度为6.48 nm。'
        '氧在表面近邻位点的吸附能比另一表面的FCC吸附位低 1.559 eV/O。'
    )
    candidates, _ = n.numeric_candidates(abstract)
    assert [row['value'] for row in candidates if row.get('role') == 'comparison_condition'] == ['6', '10', '20', '10']
    assert next(row for row in candidates if row['value'] == '1.559')['unit'] == 'eV/O'
    body = '图4.16给出氧吸附能。相对纯Cu FCC位，近位低1.559 eV/O。'
    output, = named_outcomes(body)
    assert (output.metric, output.quantity, output.unit) == ('吸附能差值', '1.559', 'eV/O')



def test_material_observations_remain_findings_when_experimental_settings_are_present():
    from numeric_named_outcomes import named_outcomes

    text = '在200℃、10MPa下试验。粗糙度为本组最低的6.48 nm。镀层电阻率从2.867 μΩ·cm升至21.377 μΩ·cm。'
    candidates, _ = n.numeric_candidates(text)
    assert [row['value'] for row in candidates if row.get('role') == 'comparison_condition'] == ['200', '10']
    assert {(r.metric, r.quantity, r.unit) for r in named_outcomes(text)} == {
        ('表面粗糙度', '6.48', 'nm'), ('电阻率', '2.867 → 21.377', 'μΩ·cm'),
    }
