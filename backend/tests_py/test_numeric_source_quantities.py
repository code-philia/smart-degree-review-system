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
