"""Keep archive setup and a genuinely entailed bound out of result coverage."""
import pytest

import numeric_validation_scope as scope

from numeric_validation_scope import entailed_gray_bound_offsets, is_study_population_declaration, validation_scope_tokens


def test_archive_input_counts_and_identifier_keep_exact_roles_with_native_line_wrap():
    source = ('在研究一（8 名参与者、55 条6-DoF 自由探索回放、475,314\n'
              '对逐帧头眼记录）中完成了全档案系统验证：误差为0.956 cm，'
              '跨独立进程453 帧离线重渲染RGB 均方根误差均低于1 个灰度级（≤0.578），'
              '360 例\n双盲人工语义抽检评定一致率达81.67%。')

    roles = validation_scope_tokens(source)

    assert sorted((source[start:end], role) for (start, end), role in roles.items()) == sorted([
        ('8', 'setup'), ('55', 'setup'), ('6', 'identifier'), ('475,314', 'setup'),
        ('453', 'setup'), ('360', 'setup'),
    ])


def test_unrelated_counts_keep_existing_source_classification():
    assert validation_scope_tokens('完成8 名参与者的评定。系统共输出453 帧图像。实验识别360 例失配记录。') == {}


def test_locator_population_can_be_removed_only_as_an_explicit_setup_count():
    source = '在15 人次（先导批N=7 与正式批N=8，含6 人全模态132\n试次）中实施了研究二。'
    span = {'id': 'a6', 'text': source, 'start': 0}
    d = {'id': 'd8', 'abstract_span_id': 'a6', 'text': '在15 人次（先导批N=7 与正式批N=8',
         'metric': '人次', 'unit': '人次', 'number': '15', 'condition': '研究二'}

    assert validation_scope_tokens(source) == {(source.index('15'), source.index('15') + 2): 'setup'}
    assert is_study_population_declaration(d, span)
    assert not is_study_population_declaration({**d, 'number': '7'}, span)
    assert not is_study_population_declaration({**d, 'text': '含6 人全模态132\n试次'}, span)
    assert not is_study_population_declaration(d, {**span, 'text': source.replace('中实施了研究二', '获得正式结果')})


def test_tighter_same_claim_gray_bound_covers_only_the_exact_coarse_offsets():
    claim = '跨独立进程453 帧离线重渲染RGB 均方根误差均低于1 个灰度级（≤0.578）'
    source = claim + '，绝对误差中位数为1 ms。'
    span = {'id': 'a5', 'text': source, 'start': 250}
    declaration = {'abstract_span_id': 'a5', 'text': claim, 'metric': 'RGB均方根误差', 'unit': '灰度级', 'number': '0.578'}

    start = span['start'] + source.index('1 个灰度级')
    assert entailed_gray_bound_offsets(declaration, span) == {(start, start + 1)}


@pytest.mark.parametrize('unit', ['', '灰度级'])
def test_render_replay_keeps_native_parent_measurement_when_condition_matches(unit):
    source = '跨独立进程453帧离线重渲染RGB均方根误差均低于1个灰度级（≤0.578）。'
    claim = {'abstract_span_id': 'a5', 'text': source, 'metric': 'RGB均方根误差', 'unit': unit, 'number': '0.578'}
    sections = {
        'parent': {'title': '4.2 时空对齐与可复核回放验证'},
        'child': {'title': '4.2.1 跨独立进程离线回放像素级一致性验证', 'parent_id': 'parent'},
        'unrelated': {'title': '4.2.2 主观画质验证', 'parent_id': 'parent'},
    }
    native = {'text': '渲染RGB RMSE ≤ 0.611', 'block_type': 'Paragraph', 'page': 37,
              'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 36, 'bbox': [1, 2, 3, 4]}]}
    authenticate = lambda model, section: bool(section.get('title'))
    assert scope.gray_parent_result_sections(claim, {'sections': sections}, ['child'], authenticate) == {'parent'}
    assert not scope.gray_parent_result_sections(claim, {'sections': sections}, ['unrelated'], authenticate)
    assert scope.is_native_gray_bound(native)
    assert not scope.is_native_gray_bound({**native, 'text': '计划渲染RGB RMSE ≤ 0.578'})


@pytest.mark.parametrize('defect', ['wrong_metric', 'wrong_unit', 'wrong_span', 'wrong_value', 'equal_bound',
                                  'looser_bound', 'another_clause', 'unquoted_bound', 'approximation'])
def test_no_gray_bound_coverage_without_verified_strict_same_claim_entailment(defect):
    claim = 'RGB均方根误差低于1个灰度级（≤0.578）。'
    declaration = {'abstract_span_id': 'a5', 'text': claim, 'metric': 'RGB均方根误差', 'unit': '灰度级', 'number': '0.578'}
    span = {'id': 'a5', 'text': claim, 'start': 0}
    if defect == 'wrong_metric':
        declaration['metric'] = '绝对残差'
    elif defect == 'wrong_unit':
        declaration['unit'] = '%'
    elif defect == 'wrong_span':
        declaration['abstract_span_id'] = 'a6'
    elif defect == 'wrong_value':
        declaration['number'] = '1'
    elif defect == 'equal_bound':
        span['text'] = declaration['text'] = claim.replace('0.578', '1')
        declaration['number'] = '1'
    elif defect == 'looser_bound':
        span['text'] = declaration['text'] = claim.replace('0.578', '1.2')
        declaration['number'] = '1.2'
    elif defect == 'another_clause':
        span['text'] = declaration['text'] = claim.replace('（≤0.578）', '；另一个指标≤0.578')
    elif defect == 'unquoted_bound':
        declaration['text'] = '≤0.578'
    else:
        span['text'] = declaration['text'] = claim.replace('≤', '约')
    assert not entailed_gray_bound_offsets(declaration, span)



@pytest.mark.parametrize('source', [
    '采用旋转平台经5 次正反\n向回位，平面在0°姿态下的Z向偏差和90°姿态下的X向偏差均不超过0.01 mm。',
    '试件经过8次往复复位，机构于−15°倾角下与+45°倾角条件下的定位精度不超过0.01 mm。',
])
def test_repositioning_cycles_and_attitude_are_setup_but_error_still_requires_coverage(source):
    from numeric_consistency import _uncovered_structure_candidates, abstract_spans, numeric_candidates
    candidates, _ = numeric_candidates(source)

    roles = validation_scope_tokens(source)
    assert len(roles) == 3
    assert {role for role in roles.values()} == {'setup'}
    assert all(row.get('condition_kind') == 'validation_setup' for row in candidates[:-1])
    context = {'abstract': source, 'abstract_spans': abstract_spans(source), 'numeric_candidates': candidates}
    assert _uncovered_structure_candidates([], context) == [
        {'abstract_span_id': 'a1', 'value': '0.01', 'unit': 'mm'},
    ]


@pytest.mark.parametrize('source', [
    '测得转台的最大姿态角为90°，重复定位误差为0.01 mm。',
    '试件经5次往复复位后发生失效，记录了失效循环次数。',
    '装置发生故障前总共复位5次，最终俯仰偏差为0.01°。',
    '角度从0°变化到90°，负载为8 N。',
])
def test_observed_angles_and_failure_cycle_counts_are_not_setup(source):
    assert validation_scope_tokens(source) == {}



def test_angular_measurements_and_elapsed_minutes_keep_native_units_and_coverage():
    from numeric_consistency import _uncovered_structure_candidates, abstract_spans, numeric_candidates
    abstract = ('承载环带的拟合倾角为0.482″，加强基座为0.337角秒。'
                '工步串行累\n计135.104 min，单台最长24.5 min。'
                '合并光路的累计数据采集用时约20 min。')
    candidates, _ = numeric_candidates(abstract)

    assert [(item['value'], item.get('unit'), item.get('role')) for item in candidates] == [
        ('0.482', '″', None), ('0.337', '″', None), ('135.104', 'min', None),
        ('24.5', 'min', None), ('20', 'min', None),
    ]
    context = {'abstract': abstract, 'abstract_spans': abstract_spans(abstract), 'numeric_candidates': candidates}
    assert {(row['value'], row['unit']) for row in _uncovered_structure_candidates([], context)} == {
        ('0.482', '″'), ('0.337', '″'), ('135.104', 'min'), ('24.5', 'min'), ('20', 'min'),
    }


def test_native_unit_recognition_does_not_read_minutes_inside_a_code_name():
    from numeric_consistency import numeric_candidates
    candidates, _ = numeric_candidates('将8 minimum作为该依赖的名称。')
    assert candidates == []



@pytest.mark.parametrize(('abstract', 'comparison', 'expected'), [
    ('工步串行累\n计135.104 min，单台最长24.5 min。', None, 'absolute'),
    ('数据采集用时约24.5 min。', None, 'absolute'),
    ('相比基准的数据采集用时缩短24.5 min。', None, None),
    ('试验数据采集用时比基准少24.5 min。', None, None),
    ('工步单台最长24.5 min。', 'relative', 'relative'),
    ('实验开始前静置24.5 min，随后测量误差。', None, None),
])
def test_missing_minutes_comparison_is_completed_only_for_a_source_bound_elapsed_duration(
        abstract, comparison, expected):
    from numeric_consistency import abstract_spans, numeric_candidates, resolve_structure
    spans = abstract_spans(abstract)
    candidates, _ = numeric_candidates(abstract)
    declaration = {'id': 'd1', 'abstract_span_id': spans[0]['id'],
                   'number': '24.5', 'unit': 'min', 'metric': '时间', 'condition': ''}
    if comparison is not None:
        declaration['comparison'] = comparison
    context = {'abstract': abstract, 'abstract_spans': spans, 'numeric_candidates': candidates}
    row, = resolve_structure({'declarations': [declaration]}, context, {})['declarations']
    assert row.get('comparison') == expected



@pytest.mark.parametrize('extra_measurement', ['', '实测最大姿态偏差为2°。'])
def test_final_structure_contract_excludes_only_pose_settings_from_native_measurements(extra_measurement):
    import numeric_consistency as numeric
    from test_numeric_source_contract import source_structure

    abstract = '本文提出融合模型。在0°姿态下及90°姿态下，准确率92.5%。' + extra_measurement
    _, model, context, structure = source_structure(abstract)
    resolved = numeric.resolve_structure(structure, context, model)

    if extra_measurement:
        with pytest.raises(numeric.ContractError, match='missing abstract physical quantity declarations: a3=2 °'):
            numeric.validate_structure(resolved, context, model)
    else:
        assert numeric.validate_structure(resolved, context, model)
