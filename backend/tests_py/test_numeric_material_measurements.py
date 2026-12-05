import pytest

import numeric_consistency as n


def measurement_rows(text):
    candidates, _ = n.numeric_candidates(text)
    return [(x['value'], x.get('unit'), x.get('role')) for x in candidates]


def test_reported_small_length_ranges_keep_their_units():
    abstract = '电子显微镜测得层的厚度为10–18 nm。位移为1.6～1.7pm。原子间距分别为1.57 Å、2.76 Å和3.92 Å。'
    assert measurement_rows(abstract) == [
        ('10', 'nm', None), ('18', 'nm', None), ('1.6', 'pm', None), ('1.7', 'pm', None),
        ('1.57', 'Å', None), ('2.76', 'Å', None), ('3.92', 'Å', None),
    ]


def test_labeled_angle_assignment_is_a_measurement():
    candidates, excluded = n.numeric_candidates('测得接触角θ=20.53°。公式编号X=45°。')
    assert [(x['value'], x.get('unit')) for x in candidates] == [('20.53', '°')]
    assert [x['value'] for x in excluded] == ['45']


def test_deposition_temperature_series_does_not_replace_measured_material_constants():
    abstract = ('测得300、350和400°C沉积样品的介电常数分别为3.02、3.70和4.43。'
                '另测得表面温度为400°C。')
    assert measurement_rows(abstract) == [
        ('300', None, 'comparison_condition'), ('350', None, 'comparison_condition'),
        ('400', None, 'comparison_condition'), ('3.02', None, None),
        ('3.7', None, None), ('4.43', None, None), ('400', None, None),
    ]


def test_parenthesized_film_conditions_do_not_become_length_results():
    abstract = '提高沉积温度时，间距分别为1.41Å（300°C）和1.52Å（400°C）。'
    assert measurement_rows(abstract) == [
        ('1.41', 'Å', None), ('300', None, 'comparison_condition'),
        ('1.52', 'Å', None), ('400', None, 'comparison_condition'),
    ]


def test_explicit_temperature_cases_can_share_a_picometer_result_range():
    text = '在300°C和350°C条件下制备的样品表面位移为1.6–1.7 pm，400°C的表面位移为3.1 pm，表明沉积温度影响位移。'
    assert measurement_rows(text) == [
        ('300', None, 'comparison_condition'), ('350', None, 'comparison_condition'),
        ('1.6', 'pm', None), ('1.7', 'pm', None),
        ('400', None, 'comparison_condition'), ('3.1', 'pm', None),
    ]

@pytest.mark.parametrize('literal', ['1.08–1.12', '（1.08~1.12）'])
def test_explicit_atomic_ratio_and_original_symbolic_nm_measurement_are_kept(literal):
    text = '测得复合层的原子\n比' + literal + '。利用断层法得到尺寸X=25.71 nm。'
    assert measurement_rows(text) == [
        ('1.08', None, None), ('1.12', None, None), ('25.71', 'nm', None),
    ]


def test_a_native_range_witness_keeps_the_shared_unit_for_the_first_endpoint():
    text = '观察到薄膜厚度为10–18 nm。'
    target = n.numeric_candidates(text)[0][0]
    context = {'abstract': text, 'abstract_spans': n.abstract_spans(text), 'section_aliases': {'S1': 's1', 'S2': 's2'}}
    model = {'blocks': [
        {'block_type': 'Paragraph', 'section_id': 's1', 'page': 6, 'text': '本组薄膜厚度为10–18 nm。',
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'bbox': [1, 2, 3, 4]}]},
        {'block_type': 'Paragraph', 'section_id': 's2', 'page': 11, 'text': '标记了10 nm 的另一个样品。',
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'bbox': [1, 2, 3, 4]}]},
    ]}
    found = n._numeric_locator_witnesses({'r1': target}, context, model, {'s1', 's2'}, require_native_unit=True)['r1']
    assert [item['page'] for item in found] == [6, 11]

def native_result_block(section, node, text, page):
    return {'block_type': 'Paragraph', 'section_id': section, 'source_node_id': node,
            'block_id': node, 'page': page, 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'bbox': [2, 3, 50, 24]}]}


def native_material_model(work, *extras):
    return {
        'sections': {'unsupported': {'title': '4.2 制备背景'},
                     'result': {'title': '4.6 研究结果'},
                     'alternative': {'title': '4.7 另一结果'},
                     'different': {'title': '5.1 比较结果'}},
        'blocks': [native_result_block('result', 'decisive', work, 77), *extras],
    }


def material_target(text, value):
    candidates, _ = n.numeric_candidates(text)
    context = {'abstract': text, 'abstract_spans': n.abstract_spans(text)}
    return context, next(row for row in candidates if row['value'] == value)


def test_native_scope_requires_the_whole_labeled_thickness_range():
    ctx, target = material_target('显微镜测得薄膜厚度为10–18 nm。', '10')
    model = native_material_model(
        '观察结果表明，薄层厚度为10–18 nm。',
        native_result_block('alternative', 'different-size', '测得不同样品的孔径10–18 nm。', 78),
        native_result_block('different', 'unrelated-chapter', '测得薄层厚度为10–18 nm。', 84),
    )
    d = {'metric': '薄膜厚度', 'unit': 'nm'}
    witness = n._native_material_locator_witness(d, target, ctx, model, ['unsupported'],
                                                {'result', 'alternative', 'different'})
    assert witness is not None and witness['source_node_id'] == 'decisive'


def test_native_scope_does_not_choose_between_two_comparable_readings():
    ctx, target = material_target('显微镜测得薄膜厚度为10–18 nm。', '10')
    model = native_material_model(
        '观察结果表明，薄层厚度为10–18 nm。',
        native_result_block('alternative', 'different-object', '测得另一组薄层厚度为10–18 nm。', 78),
    )
    d = {'metric': '薄膜厚度', 'unit': 'nm'}
    assert n._native_material_locator_witness(d, target, ctx, model, ['unsupported'],
                                              {'result', 'alternative'}) is None


def test_native_scope_retrieves_an_ordered_series_under_the_literal_metric():
    ctx, target = material_target('测得介电常数分别为3.02、3.70和4.43。', '3.02')
    model = native_material_model(
        '对比结果显示，介电常数对于三种样品分别为3.02、3.70和4.43。',
        native_result_block('alternative', 'different-property', '损耗比分别为3.02、3.70和4.43。', 78),
    )
    d = {'metric': '介电常数', 'unit': ''}
    witness = n._native_material_locator_witness(d, target, ctx, model, ['unsupported'],
                                                {'result', 'alternative'})
    assert witness is not None and witness['source_node_id'] == 'decisive'


@pytest.mark.parametrize(('method', 'native', 'expected'), [
    ('PED-EVAL mapping', '采用PED-EVAL从原实验图像中测量。', 'PED-EVAL'),
    ('PED-EVAL mapping', '使用OTHER得到原实验图像。', 'PED-EVAL mapping'),
    ('PED-EVAL calibration plus', '采用PED-EVAL从原实验图像中测量。', 'PED-EVAL calibration plus'),
])
def test_targeted_locator_short_method_name_requires_native_attestation(method, native, expected):
    model = native_material_model(native)
    assert n._native_locator_method_name(method, ['result'], model) == expected

def test_locator_validates_recovery_from_an_unsampled_native_result():
    draft, initial = '观察到薄膜厚度为10–18 nm。', {
        'contributions': [], 'declarations': [], 'mappings': [],
        'preconditions': [{'id': key, 'passed': True, 'reason': '摘要及正文可核验', 'suggestion': ''}
                          for key in sorted(n.CONDITIONS)],
    }
    model = native_material_model('实验记录显示，薄层厚度为10–18 nm。')
    model['sections'] = {
        'chapter': {'section_id': 'chapter', 'parent_id': None, 'title': '第4章 研究实验'},
        **{sid: {'section_id': sid, 'parent_id': 'chapter', **section}
           for sid, section in model['sections'].items()},
    }
    model.update(toc=[{'node_id': 'toc-result', 'text': '4.6 研究结果'}], pages={}, limitations=[])
    ctx = n.structure_context({'chinese_abstract': draft}, model)
    ctx['blocks'] = []
    alias = next(key for key, value in ctx['section_aliases'].items() if value == 'unsupported')

    def locator(prompt, *, compact):
        import json
        request = json.loads(prompt.rsplit('\n输入：\n', 1)[1])
        return {'claims': [{'candidate_id': target['candidate_id'], 'contribution_span_id': 'a1',
                            'unit': 'nm', 'metric': '膜厚', 'comparison': 'absolute',
                            'experiment_section_ids': [alias]} for target in request['targets']]}

    uncovered = n._uncovered_structure_candidates([], ctx)
    completed, _ = n._recover_uncovered_structure(initial, model, ctx, uncovered, locator, None,
                                                  counterpart_abstract=None)
    assert n.validate_structure(completed, ctx, model)
    assert [block['source_node_id'] for block in ctx['blocks']] == ['decisive']
    assert all(mapping['experiment_section_ids'] == ['result'] for mapping in completed['mappings'])


@pytest.mark.parametrize('unit', ['min⁻¹', 'min^-1', 'min−1', '分钟⁻¹'])
def test_an_inverse_minute_is_a_rate_and_its_power_is_not_a_claim(unit):
    text = f'实验测得吸附速率常数为0.0344 {unit}，过程用时40 min。'
    assert measurement_rows(text) == [('0.0344', 'min⁻¹', None), ('40', 'min', None)]
    assert n.numeric_values(f'0.0344 {unit}') == {'0.0344'}


@pytest.mark.parametrize('unit,canonical', [('ng/L', 'ng/L'), ('µg／l', 'μg/L')])
def test_source_reported_measurement_pair_inherits_its_concentration_unit(unit, canonical):
    text = f'出水浓度平均值为116.99 ± 28.39 {unit}。'
    assert measurement_rows(text) == [('116.99', canonical, None), ('28.39', canonical, None)]


def test_locator_recovers_a_reciprocal_unit_only_when_the_same_rate_is_written_in_source():
    from test_numeric_consistency import fixture
    ir, facts, structure = fixture()
    model = n.source_model(ir)
    facts['chinese_abstract'] = '拟合测得吸附速率常数为0.0344 min⁻¹。过程用时0.0344 min。'
    structure['declarations'][0].update(
        abstract_span_id='a1', text='拟合测得吸附速率常数为0.0344 min⁻¹。', number='0.0344',
        metric='吸附速率常数', unit='min')
    context = n.structure_context(facts, model)
    result = n.resolve_structure(structure, context, model)
    row, = result['declarations']
    assert row['unit'] == 'min⁻¹'


def test_mass_normalized_measurement_differs_from_a_matching_untyped_or_percentage_value():
    assert measurement_rows('实测平均饱和吸附量为0.61 mg/g，相应去除率为0.61%。') == [
        ('0.61', 'mg/g', None), ('0.61', None, None),
    ]
    assert n._locator_source_unit('平均饱和吸附量为0.61 mg/g。', len('平均饱和吸附量为0.61')) == 'mg/g'
    assert n._locator_source_unit('去除率为0.61%。', len('去除率为0.61')) != 'mg/g'

def test_material_experiment_inputs_and_uncertainty_are_not_independent_results():
    abstract = (
        '研究了纤维含量分别为12、18和24 wt.%时复合材料的阻尼性能；'
        '对合金进行540℃、0 h、2 h和4 h预时效处理。'
        '时效4 h后残余相转变为单相。'
        '随着纤维含量由12 wt.%增至24 wt.%，抗拉强度逐步提高。'
        '其中质量分数为24 wt.%的复合材料的均匀延伸率（5.0 ± 0.3 %）相较于纯铝提升了85%，'
        '强度基本不变（220.5 ± 3.1 MPa）。'
        '18 wt.% 复合材料在-60～15℃范围内呈现阻尼损耗因子约为0.06，较纯铝提高约42%。'
    )
    candidates, _ = n.numeric_candidates(abstract)
    assert [row['value'] for row in candidates if row.get('role') != 'comparison_condition'] == [
        '5', '85', '220.5', '0.06', '42',
    ]
    assert {row['value'] for row in n._percentage_obligations({
        'abstract': abstract, 'numeric_candidates': candidates,
    })} == {'5', '85', '42'}


def test_explicit_measured_composition_duration_and_temperature_remain_results():
    abstract = ('实测样品的纤维含量为23 wt.%，设备连续运行时间为5 h。'
                '表面温度降至-50～12℃。阻尼损耗因子为0.07。')
    assert [row[0] for row in measurement_rows(abstract) if row[2] is None] == ['23', '5', '50', '12', '0.07']


def test_percentage_units_bind_to_both_parts_of_an_uncertainty_pair():
    abstract = '均匀延伸率为5.0 ± 0.3 %，抗拉强度为240 MPa。'
    context = {'abstract': abstract, 'abstract_spans': n.abstract_spans(abstract)}
    declaration = {'text': '均匀延伸率为5.0 ± 0.3 %', 'abstract_span_id': 'a1', 'number': '5.0 ± 0.3'}
    assert n._grounded_percentage_values(declaration, context, '%') == {'5', '0.3'}
    assert n._grounded_percentage_values(declaration, context, 'wt%') == set()


def test_risk_analysis_counts_and_parenthesized_ratios_are_grounded():
    text = ('识别68条偏差并用6×6风险矩阵完成37条场景的后果分级；'
            '筛选七个高风险场景开展复核。风险削减比最高（1.69），风险增加比为4.35。')
    rows, _ = n.numeric_candidates(text)
    assert {(r['value'], r.get('unit')) for r in rows if r.get('role') != 'comparison_condition'} == {
        ('68', '条'), ('37', '条'), ('7', '个'), ('1.69', None), ('4.35', None),
    }
    assert '7' in n.numeric_values('筛选七个高风险场景开展复核。')
    assert not n.numeric_candidates('计划筛选七个高风险场景开展复核。沿用文献编号（1.69）。')[0]
