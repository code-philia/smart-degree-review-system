import numeric_consistency as numeric


def classified(text):
    candidates, excluded = numeric.numeric_candidates(text)
    return [(row['value'], row.get('role')) for row in candidates], excluded


def test_simulation_input_effect_does_not_replace_reported_error_probability():
    text = '仿真结果显示，在真实相对效应为+0.5% 的小效应情景下，第二类错误概率为\n0.9402~0.9521。'
    candidates, _ = classified(text)
    assert candidates == [('0.5', 'comparison_condition'), ('0.9402', None), ('0.9521', None)]


def test_simulation_outcomes_are_retained():
    candidates, _ = classified('仿真结果显示，观测到的相对效应为0.5%，最高错误概率达到0.62。')
    assert candidates == [('0.5', None), ('0.62', None)]


def test_observation_year_ranges_do_not_replace_financial_outcomes():
    text = '以2014—2021年公告为案例，并对2011-2025年的绩效进行交叉检验，收益率提高54.2%。'
    candidates, excluded = classified(text)
    assert candidates == [('54.2', None)]
    assert {row['value'] for row in excluded if row['reason'] == 'year'} == {'2011', '2014', '2021', '2025'}


def test_aggregate_percentage_keeps_the_source_subject_and_both_endpoints():
    from numeric_literal_percent import bind_aggregate_percentage, literal_percent_witness

    declaration = {
        'text': '两类设备故障合计由25.0%降到5.7%', 'number': '25', 'unit': '%',
        'metric': '控制组故障率', 'condition': '对照组',
    }
    bind_aggregate_percentage(declaration)
    assert declaration['metric'] == '两类设备故障合计'
    assert declaration['condition'] == ''
    assert literal_percent_witness(declaration, '两类设备故障的发生率从25%逐渐降至约5.7%。')
    assert literal_percent_witness(declaration, '两类设备故障的发生率从26%下降至6.7%。')
    assert not literal_percent_witness(declaration, '对照组发生率25%；试验组发生率5.7%。')


def test_literal_percent_reads_the_action_or_the_share_in_its_own_clause():
    from numeric_literal_percent import literal_percent_witness

    action = {'text': '将投入资本压缩35.1%', 'metric': '投入资本压缩比例', 'number': '35.1', 'unit': '%'}
    assert literal_percent_witness(action, '利润不变时投入资本需压缩35.1%。')
    assert not literal_percent_witness(action, '投入资本为90亿元，而同期运营成本需压缩35.1%。')
    share = {'text': '商誉和无形资产减值占98.7%', 'metric': '商誉和无形资产减值占比',
             'number': '98.7', 'unit': '%'}
    assert literal_percent_witness(share, '商誉与无形资产减值合计19亿元，占披露税前亏损的98.7%。')
    assert not literal_percent_witness(share, '商誉与无形资产减值合计19亿元。负债占总资产的98.7%。')


def test_explicit_group_share_keeps_the_reported_denominator():
    from numeric_literal_percent import literal_percent_witness

    declaration = {'text': '两项故障占不合格品的83%', 'metric': '两项核心故障占不合格品比例',
                   'number': '83', 'unit': '%'}
    assert literal_percent_witness(declaration, '两项核心故障合计10套，占不合格品的83%。')
    assert not literal_percent_witness(declaration, '两项核心故障合计10套，占全部产品的83%。')
    assert not literal_percent_witness(declaration, '单项核心故障合计10套，占不合格品的83%。')


def test_decimal_multiplier_and_percentage_point_readings_keep_both_amounts():
    text = '零售平台的货币化率在各年均为前者的1.5-2.9倍。平均差距11.8个\n百分点。节庆季度比可比季度高出0.34个百分点。'
    candidates, _ = numeric.numeric_candidates(text)
    assert {row['value'] for row in candidates if row.get('role') is None} == {'1.5', '2.9', '11.8', '0.34'}


def test_coordinated_temperatures_all_belong_to_the_experimental_conditions():
    text = '在50 ℃、60 ℃和65 ℃下对结晶样品的降解活性分别较对照提高3倍、14倍和22倍。熔解温度达到90℃。'
    candidates, _ = numeric.numeric_candidates(text)
    assert {row['value'] for row in candidates if row.get('role') == 'comparison_condition'} == {'50', '60', '65'}
    assert {row['value'] for row in candidates if row.get('role') is None} == {'3', '14', '22', '90'}
