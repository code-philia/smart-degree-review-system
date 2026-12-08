import pytest

import numeric_consistency as numeric


@pytest.mark.parametrize(('text', 'wanted', 'excluded'), [
    ('负载功率峰值分别为 41.22、43.33、\n45.45 MW。',
     [('41.22', 'MW'), ('43.33', 'MW'), ('45.45', 'MW')], []),
    ('工期由31.0 天延长至42.4 天。', [('31', '天'), ('42.4', '天')], []),
    ('峰值温度分别相差 1.5 K 和 3 K。', [('1.5', 'K'), ('3', 'K')], []),
    ('温度差为 1.5～3 K。', [('1.5', 'K'), ('3', 'K')], []),
    ('本次采购方案的经济节约总计 730 万元。', [('730', '万元')], []),
    ('从记录中筛选到具有重复特征的记录 85 条，其中 32 条属于交付延误、53 条属于交付提前。',
     [('85', '条'), ('32', '条'), ('53', '条')], []),
    ('品牌熟悉度有显著预测作用（Beta=−0.217，p=0.006）。', [('0.217', None)], []),
    ('采用设备型号 X15MW 和第4章的设置。', [], ['15', '4']),
    ('用4K屏幕展示测试过程。', [], ['4']),
    ('预计筛选到符合条件的记录 85 条，其中 32 条属于缺失、53 条属于重复。', [], ['85', '32', '53']),
])
def test_source_quantities_keep_native_measurements_and_ignore_identifiers(text, wanted, excluded):
    accepted, rejected = numeric.numeric_candidates(text)
    assert [(item['value'], item.get('unit')) for item in accepted] == wanted
    assert {item['value'] for item in rejected} >= set(excluded)


def test_full_text_uses_the_same_shared_terminal_unit_as_abstract():
    text = '功率峰值分别为 41.22、43.33、45.45 MW。'

    assert numeric._locator_source_unit(text, text.index('41.22') + len('41.22')) == 'MW'


def test_industry_forecasts_do_not_require_experimental_evidence():
    background = '地区服务市场从2025年的466亿元向2030年的1171亿元跨越，年复合增长率达20.24%。'
    result = '本研究的实测月度费用降低了18.6%。'
    accepted, _ = numeric.numeric_candidates(background + result)
    assert [item['value'] for item in accepted] == ['18.6']

    own_forecast = '本研究预测服务市场从2025年的466亿元向2030年的1171亿元跨越，年复合增长率达20.24%。'
    accepted, _ = numeric.numeric_candidates(own_forecast)
    assert {'466', '1171', '20.24'} <= {item['value'] for item in accepted}


def test_fixed_pressure_and_explicit_initial_reference_are_comparison_conditions():
    text = '取压固定在 0.6、0.7 MPa 时，输出较初始约 60 MW 分别提高 18% 和 20%。'
    accepted, _ = numeric.numeric_candidates(text)
    assert [item['value'] for item in accepted if item.get('role') == 'comparison_condition'] == ['0.6', '0.7', '60']
    assert [item['value'] for item in accepted if item.get('role') != 'comparison_condition'] == ['18', '20']


@pytest.mark.parametrize(('metric', 'number', 'expected'), [
    ('过渡时间', '40', '40～50'),
    ('过渡时间', '50', '40～50'),
    ('峰值时刻', '40', '40'),
])
def test_reported_duration_range_is_one_claim(metric, number, expected):
    quote = '载荷停止后经 40～50 s 过渡达到稳态。'
    declaration = {'text': quote, 'number': number, 'metric': metric, 'unit': 's', 'comparison': 'absolute'}

    numeric._bind_native_duration_interval(declaration, {'text': quote})

    assert declaration['number'] == expected


@pytest.mark.parametrize(('sentence', 'supported'), [
    ('投入已执行两轮，平均运营费用降低18.6%。', True),
    ('预计在下一周期平均运营费用降低18.6%。', False),
    ('已有研究表明平均运营费用降低18.6%。', False),
])
def test_native_outcome_evaluation_includes_measurements_under_child_headings(sentence, supported):
    titles = {'parent': '4.2 运营结果评价', 'child': '4.2.1 费用变化'}
    model = {
        'navigation': {'source': 'native_numbered_headings'},
        'pages': {7: {'lines': [{'id': key, 'text': title} for key, title in titles.items()]}},
        'sections': {
            key: {'title': title, 'page': 7, 'heading_line_ids': [key],
                  'parent_id': 'parent' if key == 'child' else None}
            for key, title in titles.items()
        },
        'blocks': [{
            'section_id': 'child', 'source_node_id': 'measurement', 'page': 7,
            'block_type': 'Paragraph', 'text': sentence,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 6, 'bbox': [70, 100, 400, 112]}],
        }],
    }

    assert bool(numeric.experimental_support(model, 'parent')) == supported
    assert bool(numeric.experimental_support(model, 'child')) == supported


@pytest.mark.parametrize(('source', 'values', 'conditions'), [
    ('对于𝐵> 0、0 ≤𝐴< 𝐵2 的常系数系统，确定最小泛函值。', [], []),
    ('用双(4-羟基苯基)二硫醚与甲烷-4,4′-二异氰酸酯反应，产率为96%。',
     [('96', None)], []),
    ('在3.5 W cm−2 条件下运行55 h，生成速率分别达到99.76 和773.32 µmol cm−2 h−1。',
     [('55', 'h'), ('99.76', 'μmol/cm²/h'), ('773.32', 'μmol/cm²/h')], [('3.5', 'W/cm²')]),
    ('在−70 °C 下压缩12 h，测得准确率为97%。', [('97', None)], [('70', None), ('12', None)]),
    ('投料\n质量比为0.50 时，实测产率为84%。', [('84', None)], [('0.5', None)]),
    ('5 W cm−2 时，测得产率为98%。', [('98', None)], [('5', 'W/cm²')]),
    ('275 和365 nm 的净表观量子效率分别约为21.35%和17.82%。',
     [('21.35', None), ('17.82', None)], [('275', 'nm'), ('365', 'nm')]),
    ('用365 nm 光激发，测得发射峰为420 nm。', [('420', 'nm')], [('365', 'nm')]),
    ('相对\n介电常数达到系列样品中的最高值12.09。', [('12.09', None)], []),
    ('相对介电常数由7.88 升至10.86，介电损耗角正切为0.014。',
     [('7.88', None), ('10.86', None), ('0.014', None)], []),
    ('分割Dice 为0.83、强支持子集为0.94。', [('0.83', None), ('0.94', None)], []),
    ('1 mm/1◦下达标率92.88%，解析轴误差0.90◦。',
     [('92.88', None), ('0.9', '°')], [('1', None), ('1', '°')]),
])
def test_native_quantity_roles_for_pdf_glyphs_and_shared_measurements(source, values, conditions):
    accepted, _ = numeric.numeric_candidates(source)
    assert [(x['value'], x.get('unit')) for x in accepted if x.get('role') != 'comparison_condition'] == values
    assert [(x['value'], x.get('unit')) for x in accepted if x.get('role') == 'comparison_condition'] == conditions


@pytest.mark.parametrize('unit', ['mmol cm−2 h−1', 'mmol·cm⁻²·h⁻¹', 'mmol/cm²/h'])
def test_areal_molar_rate_is_read_consistently_in_full_text(unit):
    text = f'CO生成速率达到57.89 {unit}'
    readings = list(numeric._locator_numeric_readings(text, 'mmol/cm²/h'))
    assert [value for value, _, _ in readings] == ['57.89']


@pytest.mark.parametrize(('text', 'supported'), [
    ('三种界面上的反应自由能增量分别为0.83、0.69和0.64 eV。', True),
    ('计划将反应自由能变化低于0.80 eV作为设计目标。', False),
    ('据已有研究，反应自由能变化约为0.80 eV。', False),
    ('在0.83 eV的能量截断值下构建初始模型。', False),
])
def test_provenanced_computational_outcomes_can_support_numeric_verification(text, supported):
    from test_numeric_historical_comparison import comparison_case

    _, _, model = comparison_case(text)
    title = '3.4.4 DFT 计算揭示的催化反应机理'
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title
    assert bool(numeric.experimental_support(model, 'exp')) == supported


@pytest.mark.parametrize('spelling', ['◦', '°', 'deg', 'degrees'])
def test_angle_declaration_units_can_be_bound_to_native_reading(spelling):
    assert numeric._canonical_result_unit(numeric._NATIVE_RESULT_UNIT.fullmatch(spelling)) == '°'
    assert numeric._locator_source_unit('轴偏差0.9◦', len('轴偏差0.9')) == '°'


@pytest.mark.parametrize(('text', 'supported'), [
    ('累计滑动距离达到51.89±6.68 mm，显著高于对照组。', True),
    ('已有研究指出累计滑动距离约为51.89 mm。', False),
    ('本节介绍测量方法，计划采集样本。', False),
])
def test_quantitative_result_comparison_section_can_supply_experiment_evidence(text, supported):
    from test_numeric_historical_comparison import comparison_case

    _, _, model = comparison_case(text)
    title = '4.2.2 在体运动学结果与驱动因子对照'
    model['sections']['exp']['title'] = title
    model['pages'][8]['lines'][0]['text'] = title
    assert bool(numeric.experimental_support(model, 'exp')) == supported
