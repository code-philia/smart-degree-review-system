"""Source-backed durations, scores, and plant density in numeric abstracts."""

import pytest

import numeric_consistency as n


@pytest.mark.parametrize(('text', 'admitted'), [
    ('返青所需时间分别\n为28.7、27.8 和18.0 d，比对照分别提早6.1、7.6 和8.9 d。',
     [('28.7', 'd'), ('27.8', 'd'), ('18.0', 'd'), ('6.1', 'd'), ('7.6', 'd'), ('8.9', 'd')]),
    ('试验组在11月22日进入休眠，比对照分别推迟25、20、16 天。',
     [('25', '天'), ('20', '天'), ('16', '天')]),
    ('该品种平均绿期为233 d，比两个对照品种分别长9 和13 d。',
     [('233', 'd'), ('9', 'd'), ('13', 'd')]),
    ('处理组恢复期在8月14日结束，比甲组晚7 d、但较乙组早21 d。',
     [('7', 'd'), ('21', 'd')]),
    ('冬季景观质量最高，达4.23 分，显著高于甲组（1.57 分）和乙组（3.13 分）。',
     [('4.23', '分'), ('1.57', '分'), ('3.13', '分')]),
    ('多年生幼苗密度达12.56 株·dm⁻ ²，显著高于甲组5.28 株·dm⁻ ²和乙组8.78 株/dm^2。',
     [('12.56', '株·dm⁻²'), ('5.28', '株·dm⁻²'), ('8.78', '株/dm^2')]),
])
def test_trailing_units_bind_only_to_literal_quantitative_results(text, admitted):
    candidates, _ = n.numeric_candidates(text)

    assert [(text[row['start']:row['end']], row.get('unit')) for row in candidates] == admitted
    assert [row['source_text'] for row in candidates] == [written for written, _ in admitted]
    assert all(row['abstract_span_id'] == 'a1' for row in candidates)


@pytest.mark.parametrize('text', [
    '实验处理持续30 d，在第3天采样。',
    '型号为21dB、A18d和12dModel。',
    '设定种植密度为12.56 株·dm⁻²。',
    '景观质量低于6分作为休眠判定标准。',
    '研究流程先进行6分记录。',
])
def test_setup_numbers_and_ambiguous_suffixes_do_not_supply_new_results(text):
    assert n.numeric_candidates(text)[0] == []


def test_dates_and_definition_thresholds_are_excluded_without_losing_nearby_results():
    text = ('3 月30 日，伸长率增加25.0%，差异显著（P＜0.05）。'
            '以春季80%植株返青至秋冬季80%植株枯黄之间的天数计算绿期，平均绿期为233 d。'
            '在8 月7 日测得盖度达到95%以上。')
    candidates, excluded = n.numeric_candidates(text)

    assert [(row['value'], row.get('unit')) for row in candidates] == [
        ('25', None), ('0.05', None), ('233', 'd'), ('95', None)]
    assert [(row['value'], row['reason']) for row in excluded] == [
        ('3', 'calendar_date'), ('30', 'calendar_date'),
        ('80', 'measurement_definition'), ('80', 'measurement_definition'),
        ('8', 'calendar_date'), ('7', 'calendar_date')]


def test_scoring_criterion_is_not_an_observed_score():
    text = '以景观质量达到6 分时作为完全返青，实际测得评分为8.25 分。'
    candidates, excluded = n.numeric_candidates(text)

    assert [(row['source_text'], row['unit']) for row in candidates] == [('8.25', '分')]
    assert [(row['value'], row['reason']) for row in excluded] == [('6', 'measurement_definition')]


def test_adjacent_score_comparison_preserves_score_role_but_not_elapsed_minutes():
    text = '7 月甲组评分达到8.00 分；8 月乙组均为8.00 分，丙组为8.20 分，后续等待时间为2 分。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['source_text'], row['unit']) for row in candidates] == [
        ('8.00', '分'), ('8.00', '分'), ('8.20', '分')]
