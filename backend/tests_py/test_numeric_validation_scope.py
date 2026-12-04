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
