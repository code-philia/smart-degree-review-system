import copy

import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def source_structure(abstract):
    ir, _, structure = fixture()
    model = n.source_model(ir)
    context = n.structure_context({'chinese_abstract': abstract}, model)
    structure['contributions'] = [{'id': 'c1', 'abstract_span_id': 'a1'}]
    structure['declarations'] = [{**structure['declarations'][0], 'abstract_span_id': 'a2'}]
    structure['declarations'][0].pop('text')
    return ir, model, context, structure


@pytest.mark.parametrize('marker', ['1）', '1)'])
def test_bare_list_indexes_are_not_numeric_results(marker):
    text = '主要工作包括：' + marker + '提出模型，有效提升知识准确性。2）构建应用，降低调用成本。'
    candidates, excluded = n.numeric_candidates(text)
    assert candidates == []
    assert {row['value'] for row in excluded} == {'1', '2'}


def test_real_result_following_list_index_remains_in_scope():
    candidates, _ = n.numeric_candidates('主要工作包括：1）模型F1提升7.0%，Pass@1提升14.6%。2020年完成。')
    assert {row['value'] for row in candidates} == {'7', '14.6'}


@pytest.mark.parametrize('number,source', [('', '模型在F1和AUC上取得最优结果'), ('50', '模型降低通信带宽竞争')])
def test_only_proven_non_numeric_extra_rows_are_removed(number, source):
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。' + source + '。')
    extra = {**structure['declarations'][0], 'id': 'extra', 'abstract_span_id': 'a3', 'number': number}
    structure['declarations'].append(extra)
    structure['mappings'].append({**copy.deepcopy(structure['mappings'][0]), 'declaration_id': 'extra'})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert [row['id'] for row in cleaned['declarations']] == ['d1']
    assert [row['declaration_id'] for row in cleaned['mappings']] == ['d1']
    assert [row['declaration_id'] for row in audit] == ['extra']
    assert n.validate_structure(cleaned, context, model)
    assert len(resolved['declarations']) == 2


def test_all_rows_dropped_cannot_turn_missing_true_candidate_into_pass():
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。F1取得最优结果。')
    structure['declarations'][0].update(abstract_span_id='a3', number='')
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert not audit
    with pytest.raises(n.ContractError):
        n.validate_structure(cleaned, context, model)


@pytest.mark.parametrize('number,span', [('88', 'a2'), ('92.5', 'a3'), ('', 'a2')])
def test_wrong_or_missing_real_candidate_numbers_are_not_pruned(number, span):
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。F1取得最优结果。')
    structure['declarations'][0].update(number=number, abstract_span_id=span)
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert not audit
    with pytest.raises(n.ContractError):
        n.validate_structure(cleaned, context, model)


def test_wrong_number_in_same_source_span_is_contract_error():
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。')
    structure['declarations'][0]['number'] = '88'
    resolved = n.resolve_structure(structure, context, model)
    with pytest.raises(n.ContractError, match='numeric value.*source'):
        n.validate_structure(resolved, context, model)


def test_recognized_weighting_and_plan_scope_do_not_replace_a_measured_claim():
    abstract = '本文提出备件配置方案。准确率92.5%。对七项指标采用AHP 赋权，形成20 个前置仓的备件库存配置方案。'
    _, model, context, structure = source_structure(abstract)
    extra = {**structure['declarations'][0], 'id': 'weights', 'abstract_span_id': 'a3',
             'number': '7', 'metric': '分类指标数量', 'unit': '项'}
    structure['declarations'].append(extra)
    structure['mappings'].append({**structure['mappings'][0], 'declaration_id': 'weights'})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, actions = n.prune_non_numeric_declarations(resolved, context)
    assert [item['declaration_id'] for item in actions] == ['weights']
    assert [row['number'] for row in cleaned['declarations']] == ['92.5']
    assert n.validate_structure(cleaned, context, model)
    scope, _ = n.numeric_candidates('结合误差指标，形成20 个前置仓的备件库存配置方案。')
    assert [(row['value'], row['role']) for row in scope] == [('20', 'comparison_condition')]
    resolved['declarations'][-1]['number'] = '9'
    assert not n.prune_non_numeric_declarations(resolved, context)[1]


def test_missing_percentage_candidate_still_uses_original_coverage_guard():
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    resolved = n.resolve_structure(structure, context, model)
    cleaned, _ = n.prune_non_numeric_declarations(resolved, context)
    with pytest.raises(n.ContractError, match='missing abstract percentage'):
        n.validate_structure(cleaned, context, model)


def independent_experiment():
    ir, facts, structure = fixture()
    next(row for row in ir['nodes'] if row['id'] == 'body')['children'] = ['ch', 'exp', 'other']
    next(row for row in ir['nodes'] if row['id'] == 'ch')['children'].remove('exp')
    model = n.source_model(ir)
    context = n.structure_context(facts, model)
    condition = next(row for row in structure['preconditions'] if row['id'] == 'experiment_subsection')
    condition.update(passed=False, reason='原实验映射失败', suggestion='检查映射')
    return model, context, structure


def test_failed_fallback_keeps_original_conditions_and_mappings():
    model, context, structure = independent_experiment()
    structure['mappings'] = []
    original = copy.deepcopy(structure)
    assert n._single_contribution_fallback(structure, context, model) is False
    assert structure == original


def test_valid_fallback_is_published_only_after_full_contract_validation():
    model, context, structure = independent_experiment()
    # This independent experiment is the only fallback root and has source evidence.
    context['abstract'] = '本文提出融合模型，在数据集A准确率92.5%。'
    context['numeric_candidates'], context['excluded_numeric_tokens'] = n.numeric_candidates(context['abstract'])
    assert n._single_contribution_fallback(structure, context, model)
    assert n.validate_structure(structure, context, model)


def test_failed_fallback_result_does_not_publish_all_true_conditions():
    ir, facts, structure = fixture()
    next(row for row in ir['nodes'] if row['id'] == 'body')['children'].append('exp')
    next(row for row in ir['nodes'] if row['id'] == 'ch')['children'].remove('exp')
    next(row for row in structure['preconditions'] if row['id'] == 'experiment_subsection')['passed'] = False
    structure['mappings'] = []
    result = n.run_numeric(ir, facts, lambda _messages: (copy.deepcopy(structure), {}))
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'inconclusive'
    assert not all(row['passed'] for row in result['params']['preconditions'])
    assert result['params']['mapping_fallback_attempts'] == [{'status': 'rejected', 'reason': 'missing declaration mapping'}]


def test_extra_row_cannot_hide_missing_non_percentage_result_in_same_span():
    _, model, context, structure = source_structure('本文提出融合模型。平均误差3.57 m和3.69 m。F1取得最优结果。')
    structure['declarations'][0].update(number='3.57', metric='平均误差', unit='m')
    structure['declarations'].append({**structure['declarations'][0], 'id': 'extra',
                                      'abstract_span_id': 'a3', 'number': ''})
    structure['mappings'].append({**copy.deepcopy(structure['mappings'][0]), 'declaration_id': 'extra'})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert not audit
    with pytest.raises(n.ContractError):
        n.validate_structure(cleaned, context, model)


def test_explicit_source_context_numbers_allow_proven_extra_row_cleanup():
    _, model, context, structure = source_structure('本文提出融合模型。在26个应用和8节点上准确率92.5%。F1取得最优结果。')
    structure['declarations'][0]['condition'] = '26个应用和8节点'
    structure['declarations'].append({**structure['declarations'][0], 'id': 'extra',
                                      'abstract_span_id': 'a3', 'number': ''})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert audit
    assert n.validate_structure(cleaned, context, model)


def test_wrong_source_number_gets_one_repair_and_preserves_inconsistency():
    from test_numeric_consistency import valid_output
    ir, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。')
    structure = n.resolve_structure(structure, context, model)
    bad = copy.deepcopy(structure)
    bad['declarations'][0]['number'] = '88'
    candidates, _ = n.retrieve_candidates(structure['declarations'], structure['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    responses = iter([bad, structure, answer])
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, lambda _messages: (next(responses), {}))
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'issues_found'
    assert result['params']['contract_repairs'][0]['errors'] == ['numeric value not grounded in declaration source']
    assert len(result['params']['contract_repairs']) == 1
    assert result['params']['numeric_results'][0]['status'] == 'inconsistent'
    assert result['findings'][0]['severity'] == 'warning'


@pytest.mark.parametrize('condition', ['3.69 m', '26个应用和8节点'])
def test_condition_cannot_cover_a_missing_result_with_an_unrelated_number(condition):
    _, model, context, structure = source_structure('本文提出融合模型。平均误差3.57 m和3.69 m。F1取得最优结果。')
    structure['declarations'][0].update(number='3.57', metric='平均误差', unit='m', condition=condition)
    structure['declarations'].append({**structure['declarations'][0], 'id': 'extra',
                                      'abstract_span_id': 'a3', 'number': ''})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)
    assert not audit
    assert len(cleaned['declarations']) == 2


@pytest.mark.parametrize('text', ['平均误差分别为：1、2米。', '准确率分别为：1、2%。',
                                 '平均误差分别为：1、 2米。', '平均误差分别为：1.  2米。'])
def test_parallel_measurements_after_colon_are_not_list_indexes(text):
    candidates, excluded = n.numeric_candidates(text)
    assert {row['value'] for row in candidates} == {'1', '2'}
    assert not excluded



def test_scientific_result_units_are_source_candidates_without_formula_indexes():
    text = ('在405 nm光源下，发射峰波长为748.6–755.6 nm。'
            '24组的均值RMSE为0.87℃，另两组为0.18 °C和0.37 °C。'
            'P1硬度为851 HV0.2，压痕弹性模量为216 GPa。'
            '组合名称X-120nm型和2nm工艺节点。')
    candidates, _ = n.numeric_candidates(text)
    values = {row['value'] for row in candidates}
    assert {'748.6', '755.6', '0.87', '0.18', '0.37', '851', '216'} <= values
    assert not values & {'1', '24', '0.2', '120'}


def test_failed_structure_patch_preserves_valid_review_and_reports_missing_claim():
    from test_numeric_consistency import valid_output
    ir, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    structure['declarations'].append({**structure['declarations'][0], 'id': 'd2',
        'abstract_span_id': 'a3', 'metric': '召回率', 'number': '89'})
    structure['mappings'].append({**structure['mappings'][0], 'declaration_id': 'd2'})
    resolved = n.resolve_structure(structure, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    responses = iter([structure, {'patches': [{'op': 'remove', 'path': '/declarations/98'}]}, answer])
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, lambda _messages: (next(responses), {}))
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'inconclusive'
    assert result['params']['incomplete_coverage']['unresolved_declarations'] == 1
    assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
        {'abstract_span_id': 'a3', 'value': '88'}]
    assert result['params']['coverage']['complete'] is False
    assert [row['declaration_id'] for row in result['params']['numeric_results']] == ['d1']
    assert result['findings'][0]['severity'] == 'warning'


def test_native_numbered_experiment_recovers_from_intervening_false_parent():
    from test_numeric_consistency import valid_output
    ir, facts, structure = fixture()
    facts['chinese_abstract'] = '本文提出融合模型，在数据集A准确率92.5%。'
    nodes = {row['id']: row for row in ir['nodes']}
    nodes['body']['children'].insert(1, 'noise')
    nodes['ch']['children'].remove('exp')
    ir['nodes'].extend([
        {'id': 'noise', 'kind': 'Section', 'children': ['nh', 'exp']},
        {'id': 'nh', 'kind': 'Heading', 'text': '123条仿真记录',
         'provenance': [{'page_index': 6, 'node_text_start': 0, 'node_text_end': 8}]},
    ])
    structure['mappings'][0].pop('evidence')
    correct_model = n.source_model(fixture()[0])
    candidates, _ = n.retrieve_candidates(structure['declarations'], structure['mappings'], correct_model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    responses = iter([structure, structure, answer])
    result = n.run_numeric(ir, facts, lambda _messages: (next(responses), {}))
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'issues_found'
    assert 'incomplete_coverage' not in result['params']
    assert result['params']['mappings'][0]['chapter_id'] == 'ch'
    assert result['params']['mappings'][0]['experiment_section_ids'] == ['exp']
    assert result['params']['source_backed_experiment_recoveries'][0]['original_parent_id'] == 'noise'
    assert nodes['ch']['children'] == ['h', 'intro']


def numbered_chapter_with_misclassified_references(*, peer_top=550, next_chapter_on_same_page=False):
    ir, facts, structure = fixture()
    nodes = {row['id']: row for row in ir['nodes']}
    nodes['body']['children'] = ['peer', 'ch', 'noise', 'other']
    nodes['ch']['children'].remove('exp')
    nodes['h']['provenance'][0]['bbox'] = [80, 125, 280, 145]
    nodes['eh']['provenance'][0].update(page_index=4, bbox=[80, 610, 250, 630])
    if next_chapter_on_same_page:
        nodes['oh']['provenance'][0].update(page_index=4, bbox=[80, 580, 250, 600])
    for sid, title, page, y, children in (
        ('peer', '第三章将说明采用的算法，并报告评估结果', 1, peer_top, []),
        ('noise', '第二章中给出了详细方案，后文讨论其效果', 5, 490, ['exp']),
    ):
        hid = sid + '_title'
        ir['nodes'].extend([
            {'id': sid, 'kind': 'Section', 'children': [hid, *children]},
            {'id': hid, 'kind': 'Heading', 'text': title,
             'provenance': [{'page_index': page - 1, 'node_text_start': 0, 'node_text_end': len(title),
                             'bbox': [80, y, 300, y + 18]}]},
        ])
    structure['mappings'][0].pop('evidence')
    model = n.source_model(ir)
    context = n.structure_context(facts, model)
    return n.resolve_structure(structure, context, model), context, model


def test_recovery_uses_pdf_heading_order_when_an_earlier_chapter_reference_is_on_the_same_page():
    structure, context, model = numbered_chapter_with_misclassified_references()
    recovered, recovered_model, unresolved, actions = n.recover_structure_subset([structure], context, model)
    assert [row['id'] for row in recovered['declarations']] == ['d1']
    assert recovered_model['sections']['exp']['parent_id'] == 'ch'
    assert model['sections']['exp']['parent_id'] == 'noise'
    assert not unresolved
    assert actions[0]['original_parent_id'] == 'noise'
    assert recovered['mappings'][0]['evidence'][0]['source_node_id'] == 'eh'


@pytest.mark.parametrize('settings', [{'peer_top': 125}, {'next_chapter_on_same_page': True}])
def test_same_page_ancestry_recovery_preserves_competing_heading_and_next_chapter_boundaries(settings):
    structure, context, model = numbered_chapter_with_misclassified_references(**settings)
    recovered, recovered_model, unresolved, actions = n.recover_structure_subset([structure], context, model)
    assert recovered['declarations'] == []
    assert recovered_model['sections']['exp']['parent_id'] == 'noise'
    assert unresolved and not actions


def redundant_experiment_mapping(*, supported_parent=True):
    ir, facts, structure = fixture()
    nodes = {row['id']: row for row in ir['nodes']}
    if not supported_parent:
        nodes['eh']['text'] = '3.4 模型参数'
        nodes['eh']['provenance'][0]['node_text_end'] = len(nodes['eh']['text'])
    nodes['exp']['children'].append('nested')
    nodes['ch']['children'].append('peer')
    for sid, title in (
        ('nested', '3.4.1 模型配置' if supported_parent else '3.4.1 实验评估'),
        ('peer', '3.5 独立实验'),
    ):
        ir['nodes'].extend([
            {'id': sid, 'kind': 'Section', 'children': [sid + '_heading']},
            {'id': sid + '_heading', 'kind': 'Heading', 'text': title, 'children': [],
             'provenance': [{'page_index': 7, 'node_text_start': 0, 'node_text_end': len(title)}]},
        ])
    model = n.source_model(ir)
    context = n.structure_context(facts, model)
    structure['mappings'][0]['experiment_section_ids'] = ['peer', 'exp', 'nested']
    return structure, context, model


def test_scope_recovery_removes_only_descendants_covered_by_supported_selected_ancestors():
    structure, context, model = redundant_experiment_mapping()
    original = copy.deepcopy(structure)
    before, before_diagnostics = n.retrieve_candidates(structure['declarations'], structure['mappings'], model)
    recovered, final_model, unresolved, actions = n.recover_structure_subset([structure], context, model)
    assert not unresolved and final_model is model
    assert recovered['declarations'] == original['declarations']
    assert recovered['mappings'][0] == {**original['mappings'][0], 'experiment_section_ids': ['peer', 'exp']}
    assert actions and structure == original
    assert n.validate_structure(recovered, context, model)
    after, after_diagnostics = n.retrieve_candidates(recovered['declarations'], recovered['mappings'], model)
    assert before_diagnostics[0]['scope_block_ids'] == after_diagnostics[0]['scope_block_ids']
    assert before == after


def test_scope_recovery_does_not_prune_a_supported_child_under_an_unsupported_parent():
    structure, context, model = redundant_experiment_mapping(supported_parent=False)
    assert not n.experimental_support(model, 'exp')
    assert n.experimental_support(model, 'nested')
    recovered, final_model, unresolved, actions = n.recover_structure_subset([structure], context, model)
    assert not recovered['declarations'] and final_model is model
    assert unresolved and not actions


def test_scope_recovery_keeps_cross_chapter_mapping_invalid():
    structure, context, model = redundant_experiment_mapping()
    structure['mappings'][0]['experiment_section_ids'].append('other')
    recovered, _, unresolved, actions = n.recover_structure_subset([structure], context, model)
    assert not recovered['declarations'] and not actions
    assert 'experiment is not a descendant of chapter' in unresolved[0]['reason']


def test_truncated_locator_gets_one_compact_retry_and_keeps_token_usage():
    from test_numeric_consistency import valid_output
    class Truncation(ValueError):
        output_truncated = True
        known_model_usage = {'input_tokens': 22, 'output_tokens': 8192}
    ir, facts, structure = fixture()
    candidates, _ = n.retrieve_candidates(structure['declarations'], structure['mappings'], n.source_model(ir))
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    calls = []
    def request(messages, *, compact=False):
        calls.append((messages, compact))
        if len(calls) == 1:
            raise Truncation('output length')
        return [structure, answer][len(calls)-2], {'input_tokens': 3, 'output_tokens': 5}
    result = n.run_numeric(ir, facts, request)
    assert [compact for _, compact in calls] == [False, True, False]
    assert result['model_usage'] == {'input_tokens': 28, 'output_tokens': 8202}
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'issues_found'



def test_exhausted_locator_contract_returns_unverified_coverage():
    ir, _, context, structure = source_structure('本文提出融合模型。准确率92.5%。')
    structure['declarations'][0]['number'] = '89'
    calls = []
    def request(messages):
        calls.append(messages)
        return copy.deepcopy(structure), {}
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, request)
    assert len(calls) == 2
    assert result['outcome'] == 'inconclusive' and result['execution_status'] == 'completed'
    assert not result['findings']
    assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
        {'abstract_span_id': 'a2', 'value': '92.5'}]
    assert result['params']['incomplete_coverage']['unresolved_declarations'] == 1
    assert result['params']['coverage']['complete'] is False


def test_repeated_locator_truncation_reports_unverified_coverage():
    class Truncation(ValueError):
        output_truncated = True
    ir, _, context, _ = source_structure('本文提出融合模型。准确率92.5%。')
    calls = []
    def request(messages, *, compact=False):
        calls.append(compact)
        raise Truncation('output length')
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, request)
    assert calls == [False, True]
    assert result['outcome'] == 'inconclusive' and result['execution_status'] == 'completed'
    assert not result['findings']
    assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
        {'abstract_span_id': 'a2', 'value': '92.5'}]



def test_native_scope_recovery_keeps_an_omitted_scientific_claim_incomplete():
    from test_numeric_consistency import valid_output
    ir, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。波长达到1260 nm。')
    resolved = n.resolve_structure(structure, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    structure['mappings'][0]['experiment_section_ids'] = ['exp', 'exp']
    responses = iter([structure, structure, answer])
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, lambda _messages: (next(responses), {}))
    assert result['execution_status'] == 'completed' and result['outcome'] == 'inconclusive'
    assert result['params']['coverage']['complete'] is False
    assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
        {'abstract_span_id': 'a3', 'value': '1260', 'unit': 'nm'}]
    assert len(result['findings']) == 1 and result['findings'][0]['severity'] == 'warning'



def test_malformed_span_id_does_not_abort_other_grounded_declarations():
    from test_numeric_consistency import valid_output
    ir, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    resolved = n.resolve_structure(structure, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    structure['declarations'].append({**structure['declarations'][0], 'id': 'bad',
        'abstract_span_id': ['a3'], 'number': '88', 'metric': '召回率'})
    structure['mappings'].append({**structure['mappings'][0], 'declaration_id': 'bad'})
    responses = iter([structure, structure, answer])
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, lambda _messages: (next(responses), {}))
    assert result['execution_status'] == 'completed' and result['outcome'] == 'inconclusive'
    assert result['params']['incomplete_coverage']['unresolved'][0]['declaration_id'] == 'bad'
    assert [row['declaration_id'] for row in result['params']['numeric_results']] == ['d1']
    assert len(result['findings']) == 1



def test_fresh_compact_locator_rebuilds_structure_after_unusable_model_patch():
    from test_numeric_consistency import valid_output
    ir, model, context, structure = source_structure('本文提出融合模型。准确率92.5%。')
    resolved = n.resolve_structure(structure, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    bad = copy.deepcopy(structure)
    bad['declarations'][0]['number'] = '89'
    patch = {'patches': [{'op': 'remove', 'path': '/declarations/99'}]}
    responses = iter([bad, patch, structure, answer])
    calls = []
    def request(messages, *, compact=False):
        calls.append((messages[0]['content'], compact))
        return next(responses), {}
    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, request)
    assert [compact for _, compact in calls] == [False, False, True, False]
    assert 'previous_output' not in calls[2][0]
    assert '"numeric_candidates"' in calls[2][0] and '"section_id":"S1"' in calls[2][0]
    assert result['outcome'] == 'issues_found' and result['execution_status'] == 'completed'
    assert 'incomplete_coverage' not in result['params']
    assert result['findings'][0]['severity'] == 'warning'



def test_reparented_experiment_cannot_leave_an_earlier_mapping_outside_its_chapter():
    ir, _, _, structure = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    nodes = {row['id']: row for row in ir['nodes']}
    nodes['body']['children'].insert(1, 'noise')
    nodes['ch']['children'].remove('exp')
    ir['nodes'].extend([
        {'id': 'noise', 'kind': 'Section', 'children': ['nh', 'exp']},
        {'id': 'nh', 'kind': 'Heading', 'text': '123条仿真记录',
         'provenance': [{'page_index': 6, 'node_text_start': 0, 'node_text_end': 8}]},
    ])
    structure['declarations'].append({**structure['declarations'][0], 'id': 'd2',
        'abstract_span_id': 'a3', 'number': '88', 'metric': '召回率'})
    structure['mappings'] = [
        {'declaration_id': 'd1', 'chapter_id': 'noise', 'experiment_section_ids': ['exp']},
        {'declaration_id': 'd2', 'chapter_id': 'ch', 'experiment_section_ids': ['exp']},
    ]
    model = n.source_model(ir)
    context = n.structure_context({'chinese_abstract': '本文提出融合模型。准确率92.5%。召回率88%。'}, model)
    resolved = n.resolve_structure(structure, context, model)
    recovered, final_model, unresolved, _ = n.recover_structure_subset([resolved], context, model)
    assert final_model['sections']['exp']['parent_id'] == 'ch'
    assert [row['id'] for row in recovered['declarations']] == ['d2']
    assert [row['declaration_id'] for row in unresolved] == ['d1']
    assert n.validate_structure(recovered, context, final_model, check_coverage=False)


@pytest.mark.parametrize('candidate_id,chapter,experiment,complete', [
    ('r1', 'ch', 'exp', True),
    ('r1', 'other', 'exp', True),
    ('r1', 'other', 'missing', False),
    ('unlisted', 'ch', 'exp', False),
])
def test_locator_recovers_missing_source_candidate_and_keeps_verified_warning(candidate_id, chapter, experiment, complete):
    from test_numeric_consistency import valid_output

    ir, model, context, partial = source_structure(
        '本文提出融合模型。准确率92.5%。召回率88%。'
    )
    resolved = n.resolve_structure(partial, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    inconsistent = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    attempts = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        attempts.append(compact)
        if len(attempts) <= 2:
            return partial, {}
        if compact:
            assert '"candidate_id":"r1"' in prompt and '"value":"88"' in prompt
            assert 'previous_output' not in prompt
            return {'claims': [{'candidate_id': candidate_id, 'contribution_span_id': 'a1',
                'metric': '召回率', 'unit': '%', 'comparison': 'absolute', 'condition': '',
                'chapter_id': chapter, 'experiment_section_ids': [experiment]}]}, {}
        verifier = n.json.loads(prompt.split('输入：\n', 1)[1])
        if verifier['tasks'][0]['declaration']['id'] == 'd1':
            return inconsistent, {}
        declaration_id = verifier['tasks'][0]['declaration']['id']
        return {'results': [{'declaration_id': declaration_id, 'status': 'inconclusive',
            'reason': '正文证据未明确对应召回率', 'suggestion': '请复核召回率', 'evidence': []}]}, {}

    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, request)
    assert result['execution_status'] == 'completed'
    assert result['params']['coverage']['complete'] is complete
    assert ('incomplete_coverage' in result['params']) is not complete
    assert sum(f['severity'] == 'warning' for f in result['findings']) == 1
    if complete:
        assert {str(d['number']) for d in result['params']['declarations']} == {'92.5', '88'}
    else:
        assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
            {'abstract_span_id': 'a3', 'value': '88'}]


def test_source_complete_report_ignores_rejected_metric_index():
    from test_numeric_consistency import valid_output

    ir, model, context, valid = source_structure('本文提出融合模型。模型在F1评估中的准确率92.5%。')
    resolved = n.resolve_structure(valid, context, model)
    candidates, _ = n.retrieve_candidates(resolved['declarations'], resolved['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    noisy = copy.deepcopy(valid)
    noisy['declarations'].append({**noisy['declarations'][0], 'id': 'metric-index', 'number': '1'})
    noisy['mappings'].append({**noisy['mappings'][0], 'declaration_id': 'metric-index'})
    responses = iter([noisy, noisy, answer])

    result = n.run_numeric(ir, {'chinese_abstract': context['abstract']}, lambda _: (next(responses), {}))

    assert result['params']['coverage']['complete']
    assert 'incomplete_coverage' not in result['params']
    assert [d['id'] for d in result['params']['declarations']] == ['d1']
    assert result['findings'][0]['severity'] == 'warning'


def test_ordinal_and_explicit_test_protocol_do_not_mask_measured_duration():
    text = ('主要实验成果如下：1. 揭示该因素使误差下降7.5%。'
            '每次实验依次完成2分钟静息、4分钟压力任务和3分30秒视频观看。'
            '测得平均心率下降7.53～10.63次/分钟（校正后p≤0.041）。'
            '平均响应耗时下降至120秒。')
    accepted, excluded = n.numeric_candidates(text)
    assert ('1', 'citation_or_list_index') in {(t['value'], t['reason']) for t in excluded}
    rows = {(c['value'], c.get('role')) for c in accepted}
    assert {(v, 'comparison_condition') for v in ('2', '4', '3', '30')} <= rows
    assert ('0.041', None) not in rows
    significance, _ = n.numeric_candidates('平均误差降低5%（校正后p≤0.05）。')
    assert ('0.05', 'comparison_condition') in {(c['value'], c.get('role')) for c in significance}
    assert {('7.5', None), ('7.53', None), ('10.63', None), ('120', None)} <= rows


@pytest.mark.parametrize('bad_scope', ['background', 'ch'])
def test_locator_can_retry_inside_source_supported_experimental_sections(bad_scope):
    from test_numeric_consistency import valid_output

    ir, _, _, partial = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    next(node for node in ir['nodes'] if node['id'] == 'exp')['children'].append('background')
    ir['nodes'].append({'id': 'background', 'kind': 'Section', 'text': '',
                        'children': ['intro_heading'], 'attrs': {'level': 2}, 'provenance': []})
    ir['nodes'].append({'id': 'intro_heading', 'kind': 'Heading', 'text': '3.6 研究背景', 'children': [],
                        'attrs': {}, 'provenance': [{'page_index': 7, 'node_text_start': 0,
                                                    'node_text_end': 8, 'bbox': [10, 10, 150, 30]}]})
    facts = {'chinese_abstract': '本文提出融合模型。准确率92.5%。召回率88%。'}
    model = n.source_model(ir)
    ctx = n.structure_context(facts, model)
    grounded = n.resolve_structure(partial, ctx, model)
    candidates, _ = n.retrieve_candidates(grounded['declarations'], grounded['mappings'], model)
    answer = valid_output(next(row for row in candidates if row['source_node_id'] == 'data'))
    locator_rounds = []
    calls = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        calls.append(prompt)
        if len(calls) <= 2:
            return partial, {}
        if compact:
            retry = 'allowed_experiment_section_ids' in prompt
            locator_rounds.append(retry)
            return {'claims': [{'candidate_id': 'r1', 'contribution_span_id': 'a1',
                'metric': '召回率', 'unit': '%', 'comparison': 'absolute', 'condition': '',
                'chapter_id': 'ch', 'method': None if retry else '',
                'experiment_section_ids': ['exp', 'background'] if retry else [bad_scope]}]}, {}
        task = n.json.loads(prompt.split('输入：\n', 1)[1])['tasks'][0]
        if task['declaration']['id'] == 'd1':
            return answer, {}
        return {'results': [{'declaration_id': task['declaration']['id'], 'status': 'inconclusive',
            'reason': '正文证据未明确对应召回率', 'suggestion': '请复核召回率', 'evidence': []}]}, {}

    result = n.run_numeric(ir, facts, request)
    assert locator_rounds == [False, True]
    assert result['params']['coverage']['complete']
    assert result['findings'][0]['severity'] == 'warning'


def test_process_temperature_conditions_do_not_mask_measured_temperature_result():
    abstract = ('试样在160、180和200 ℃键合后，晶粒长大率降低了12%。'
                '键合温度由160 ℃升至200 ℃时，剪切强度增加18%。'
                '在180 °C 花生油中加热3 h 后，接触角滞后增加3.4°。'
                '实测最高表面温度为245 ℃。')
    accepted, _ = n.numeric_candidates(abstract)
    values = {(row['value'], row.get('role')) for row in accepted}
    assert {('160', 'comparison_condition'), ('180', 'comparison_condition'),
            ('200', 'comparison_condition')} <= values
    assert not ({('160', None), ('180', None), ('200', None)} & values)
    assert {('12', None), ('18', None), ('3.4', None), ('245', None)} <= values


def test_native_measurements_cover_shared_range_units_and_not_just_numeric_digits():
    text = ('平均心率下降7.53～10.63次/分钟，皮肤电导下降2.23～3.66 μS，'
            '脑电平均功率下降0.97～2.53 dB。')
    candidates, _ = n.numeric_candidates(text)
    assert {(c['value'], c.get('unit')) for c in candidates} == {
        ('7.53', 'bpm'), ('10.63', 'bpm'), ('2.23', 'μS'), ('3.66', 'μS'),
        ('0.97', 'dB'), ('2.53', 'dB'),
    }


def test_replaced_scope_counts_only_when_same_source_value_unit_and_metric_are_verified():
    _, _, context, structure = source_structure('本文提出融合模型。准确率92.5%。召回率88%。')
    rejected = {'declaration_id': 'd2', 'reason': 'mapped experiment classification lacks supporting source text'}
    extra = {**structure['declarations'][0], 'id': 'd2', 'abstract_span_id': 'a3', 'number': '88', 'metric': '召回率'}
    repaired = {**extra, 'id': 'source-r1', 'metric': '平均召回率'}
    output = {'declarations': [extra]}

    assert n._reject_ungrounded_proposals([rejected], [output], context, [repaired]) == ['d2']
    assert n._reject_ungrounded_proposals([rejected], [output], context, [{**repaired, 'metric': '准确率'}]) == []
    assert n._reject_ungrounded_proposals([rejected], [output], context, [{**repaired, 'unit': '百分点'}]) == []


def test_numbered_native_results_chapter_supports_quantitative_subsection():
    title = '第3 章 结果'
    model = {'navigation': {'version': 'native-test'}, 'pages': {9: {'lines': [{'id': 'title', 'text': title}]}},
             'sections': {'ch': {'title': title, 'parent_id': None, 'page': 9, 'heading_line_ids': ['title']},
                          'observations': {'title': '3.1 两组的季节差异', 'parent_id': 'ch'}},
             'blocks': [{'block_type': 'Paragraph', 'section_id': 'observations',
                         'source_node_id': 'observed', 'page': 11, 'text': '两组的相对丰度分别为2.194%和0.00015%。'}]}
    assert n.experimental_support(model, 'observations')[0]['source_node_id'] == 'observed'
    model['pages'][9]['lines'][0]['text'] = '仅有目录文字'
    assert not n.experimental_support(model, 'observations')


def test_fixed_observation_days_and_analysis_thresholds_are_conditions():
    abstract = ('于17 ℃液态保存7天，比较不同处理的结果。'
                '仅在按1.5倍四分位距筛除离群值后，平均活力提高6%。'
                '第5天与对照组相比，平均完整率降低9.43个百分点。')
    accepted, _ = n.numeric_candidates(abstract)
    values = {(row['value'], row.get('role')) for row in accepted}
    assert {('17', 'comparison_condition'), ('1.5', 'comparison_condition'),
            ('5', 'comparison_condition')} <= values
    assert {('6', None), ('9.43', None)} <= values


def test_angle_energy_and_atomic_percent_are_distinct_native_values():
    text = ('静态接触角从93.1°增至97.2°，接触角滞后为5.6±0.1°。'
            '结合能实测约102.2 eV，C/O/Si比例测得为50/25/25 at.%。')
    accepted, _ = n.numeric_candidates(text)
    values = {(r['value'], r.get('unit')) for r in accepted}
    assert {('93.1', '°'), ('97.2', '°'), ('5.6', '°'), ('0.1', '°'),
            ('102.2', 'eV'), ('50', 'at.%'), ('25', 'at.%')} <= values


def test_fixed_model_dimensions_and_observed_scores_keep_different_roles():
    abstract = ('仿真模型的几何参数均取自实船设备（900mm×470mm×240mm），采用该边界进行对照。'
                '综合安全评分分别为92.96 分、84.48 分与86.78 分，对应两个等级。')
    accepted, _ = n.numeric_candidates(abstract)
    assert {r['value'] for r in accepted if r.get('role') == 'comparison_condition'} == {'900', '470', '240'}
    assert {r['value'] for r in accepted if r.get('unit') == '分'} == {'92.96', '84.48', '86.78'}


def test_source_defined_abbreviation_resolves_only_its_own_recovered_metric():
    _, _, context, structure = source_structure(
        '本文研究抗性淀粉（resistant starch，RS）。RS含量39.47%。')
    stale = {'declaration_id': 'd2', 'reason': 'mapped experiment classification lacks supporting source text'}
    old = {**structure['declarations'][0], 'id': 'd2', 'abstract_span_id': 'a2', 'number': '39.47', 'metric': 'RS含量'}
    repaired = {**old, 'id': 'source-r1', 'metric': '抗性淀粉含量'}
    assert n._reject_ungrounded_proposals([stale], [{'declarations': [old]}], context, [repaired]) == ['d2']
    without_definition = {**context, 'abstract': '本文研究多种成分。RS含量39.47%。'}
    assert not n._reject_ungrounded_proposals([stale], [{'declarations': [old]}], without_definition, [repaired])


def test_probability_and_reported_correlation_are_distinct_from_input_threshold():
    text = ('正向推理后模型所给出的项目整体风险发生概率为0.904。'
            '各项Spearman相关系数均不低于0.963。预设显著性阈值为0.05。')
    accepted, _ = n.numeric_candidates(text)
    assert {(c['value'], c.get('role')) for c in accepted} == {('0.904', None), ('0.963', None)}


def test_source_grounded_count_synonyms_do_not_keep_duplicate_mapping_error():
    _, _, context, structure = source_structure('本文提出融合模型。通过交叉识别后形成包含6项关键风险的清单。')
    assert any(c['value'] == '6' for c in context['numeric_candidates'])
    stale = {'declaration_id': 'old', 'reason': 'experiment is not a descendant of chapter'}
    count = {**structure['declarations'][0], 'id': 'old', 'abstract_span_id': 'a2',
             'number': '6', 'unit': '项', 'metric': '关键风险数量'}
    repaired = {**count, 'id': 'source-r1', 'metric': '关键风险项数'}
    assert n._reject_ungrounded_proposals([stale], [{'declarations': [count]}], context, [repaired]) == ['old']


def test_workday_cycle_and_satisfaction_scores_are_measured_results():
    text = ('EVT周期由58工作日缩短为45工作日，实际下降22%。'
            '客户综合满意度由93.3分提高到96.1分。')
    candidates, _ = n.numeric_candidates(text)
    assert {r['value'] for r in candidates} == {'58', '45', '22', '93.3', '96.1'}
    assert {r['value'] for r in candidates if r.get('unit') == '分'} == {'93.3', '96.1'}


def test_located_result_scope_uses_only_the_nearest_supported_native_subsection():
    model = {'navigation': {'version': 'native-test'}, 'pages': {9: {'lines': [
                {'id': 'p', 'text': '4.2 实验对照'}, {'id': 'c', 'text': '4.2.1 干预对指标的影响'},
                {'id': 'b', 'text': '4.2.2 研究背景'}]}},
             'sections': {
                 'chapter': {'title': '第4章 分析', 'parent_id': None, 'page': 9},
                 'results': {'title': '4.2 实验对照', 'parent_id': 'chapter', 'page': 9, 'heading_line_ids': ['p']},
                 'observed': {'title': '4.2.1 干预对指标的影响', 'parent_id': 'results', 'page': 9, 'heading_line_ids': ['c']},
                 'context': {'title': '4.2.2 研究背景', 'parent_id': 'results', 'page': 9, 'heading_line_ids': ['b']},
             }}
    assert n._source_supported_locator_scope(['observed'], model, {'results'}) == ['results']
    assert n._source_supported_locator_scope(['context'], model, {'results'}) == ['context']
    assert n._source_supported_locator_scope(['observed'], model, {'chapter'}) == ['observed']


@pytest.mark.parametrize('locator_error', [
    'named method METHOD-X not found in mapped chapter; source-backed chapter IDs: model',
    'chapter is not a real main Section',
    'mapping evidence not in supplied chapter source',
])
def test_verified_source_replacement_supersedes_a_mapping_error(locator_error):
    clause = '完整模型的平均相对误差降幅为6.39%'
    _, _, context, structure = source_structure('本文提出融合模型。' + clause + '。')
    first = {**structure['declarations'][0], 'id': 'old', 'abstract_span_id': 'a2',
             'text': clause, 'number': '6.39', 'unit': '%',
             'metric': 'MAE relative reduction', 'method': 'METHOD-X'}
    replacement = {**first, 'id': 'source-r1', 'metric': '平均相对误差降幅', 'method': '五次搜索'}
    unresolved = [{'declaration_id': 'old', 'reason': locator_error}]
    proposals = [{'declarations': [first]}]
    assert n._reject_ungrounded_proposals(unresolved, proposals, context, [replacement]) == ['old']
    assert n._reject_ungrounded_proposals(unresolved, proposals, context, [{**replacement, 'unit': '百分点'}]) == []
    assert n._reject_ungrounded_proposals(unresolved, proposals, context, [{**replacement, 'text': '误差指标是6.39%'}]) == []
    assert n._reject_ungrounded_proposals(unresolved, proposals, context, [{**replacement, 'text': '完整模型'}]) == []


def test_native_baseline_comparison_admits_a_topically_named_results_section():
    title = '3.5.2 调整构型的气动特性'
    model = {'navigation': {'version': 'native-test'},
             'pages': {59: {'lines': [{'id': 'heading', 'text': title}]}},
             'sections': {'s': {'title': title, 'parent_id': None, 'page': 59, 'heading_line_ids': ['heading']}},
             'blocks': [{'block_type': 'Paragraph', 'section_id': 's', 'page': 59,
                         'source_node_id': 'comparison',
                         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 58, 'bbox': [10, 20, 30, 40]}],
                         'text': '三种构型的损失系数分别为0.2265、0.2227和0.2157，相较于基准的0.2420分别降低6.40%、7.98%和10.87%。'}]}
    assert n.experimental_support(model, 's')[0]['source_node_id'] == 'comparison'
    model['blocks'][0]['text'] = '预计' + model['blocks'][0]['text']
    assert not n.experimental_support(model, 's')
    model['blocks'][0]['text'] = '已有研究报告称，三种构型的损失系数分别为0.2265、0.2227和0.2157，相较于基准的0.2420分别降低6.40%、7.98%和10.87%。'
    assert not n.experimental_support(model, 's')


@pytest.mark.parametrize('source, measured, resolved', [
    ('通信架构采用光纤环网，确保测点数据在80ms 内完成同步刷新。', '', True),
    ('通信架构采用光纤环网，确保测点数据在80ms 内完成同步刷新。',
     '实测测点数据的同步刷新周期为93ms。', False),
    ('通信架构采用光纤环网，确保告警在80ms 内完成传输。', '', False),
    ('更换通信模块后，测点数据在80ms 内完成同步刷新。', '', False),
])
def test_acquisition_design_limit_is_a_grounded_evidence_result(source, measured, resolved):
    abstract = '本文设计边缘平台，边缘层实现80ms 级数据采集。'
    _, _, context, _ = source_structure(abstract)
    [target] = n._uncovered_structure_candidates([], context)
    heading = '2.1 通信架构设计'
    model = {'navigation': {'version': 'native-test'},
             'sections': {'s': {'title': heading, 'parent_id': None, 'page': 9,
                                'heading_line_ids': ['heading']}},
             'pages': {9: {'lines': [{'id': 'heading', 'text': heading}]}},
             'blocks': [native_acquisition_block(source, 'design', 9)]}
    if measured:
        model['blocks'].append(native_acquisition_block(measured, 'experiment', 10))
    results = n._assess_uncovered_design_evidence([target], context, model)
    if not resolved:
        assert results == []
        return
    [row] = results
    assert row['status'] == 'inconclusive'
    assert row['declaration']['number'] == '80'
    assert row['declaration']['unit'] == 'ms'
    assert n.grounded_quote(row['declaration']['text'], abstract)
    assert row['evidence'][0]['page'] == 9
    assert row['evidence'][0]['quote'] == source.rstrip('。')


def native_acquisition_block(text, name, page):
    return {'block_type': 'Paragraph', 'section_id': 's', 'page': page,
            'source_node_id': name, 'block_id': f'{name}:p{page}', 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'bbox': [10, 20, 30, 40]}]}

@pytest.mark.parametrize('separator', ['，', '。'])
def test_same_percentage_in_independent_claims_requires_both_source_occurrences(separator):
    first = '准确率92.5%'
    second = '召回率92.5%'
    _, model, context, proposal = source_structure('本文提出融合模型。' + first + separator + second + '。')
    declaration = proposal['declarations'][0]
    declaration['text'] = first
    resolved = n.resolve_structure(proposal, context, model)

    with pytest.raises(n.ContractError, match='missing abstract percentage declarations'):
        n.validate_structure(resolved, context, model)
    tokens = [row for row in context['numeric_candidates'] if row['value'] == '92.5']
    missing = n._uncovered_structure_candidates(resolved['declarations'], context)
    assert len(missing) == 1 and missing[0]['abstract_span_id'] == tokens[1]['abstract_span_id']
    diagnostics = n.structure_failure_diagnostics(resolved, context, model)
    assert any(row['kind'] == 'uncovered_numeric_candidates' and
               [token['start'] for token in row['candidates']] == [tokens[1]['start']]
               for row in diagnostics)

    second_declaration = {**declaration, 'id': 'd2', 'text': second, 'metric': '召回率',
                          'abstract_span_id': tokens[1]['abstract_span_id']}
    resolved['declarations'].append(second_declaration)
    resolved['mappings'].append({**resolved['mappings'][0], 'declaration_id': 'd2'})
    assert n.validate_structure(resolved, context, model)


def test_only_reported_formulation_and_measurements_are_required():
    text = ('添加量为基料质量的30 %时，粘度降低了12%。选取30 %的配比作为后续添加比例。'
            '将反应物浓度为0.4 mg/mL 条件下制备的试剂加入后，第2 次触变循环恢复率降低了8%。'
            '测得反应物浓度为0.4 mg/mL，恢复率为13%。重复试验的成功次数为2次。')
    accepted, _ = n.numeric_candidates(text)
    assert [(row['value'], row.get('role')) for row in accepted] == [
        ('30', 'comparison_condition'), ('12', None), ('30', None),
        ('0.4', 'comparison_condition'), ('2', 'comparison_condition'), ('8', None),
        ('0.4', None), ('13', None), ('2', None),
    ]


def test_qualified_percentages_and_compound_units_keep_the_literal_measurement():
    text = ('所得样品的负载量达到75\nwt%，饱和吸附量为0.614 g·g−1。'
            '最大功率密度达到436 W·m-2，单位面积集水量最高达2.7 kg·m⁻²。'
            '面外热导率为15.4 W·m-1·K-1。')
    accepted, _ = n.numeric_candidates(text)

    assert [row['value'] for row in accepted] == ['75', '0.614', '436', '2.7', '15.4']
    assert n.percentage_values(text) == {'75'}


def test_recovery_retires_grounded_qualitative_proposal_without_a_required_token():
    _, _, context, structure = source_structure('本文提出融合模型。准确率92.5%。排序速度明显提升。')
    qualitative, required = [span['text'] for span in context['abstract_spans'][1:]][::-1]
    extra = {**structure['declarations'][0], 'id': 'extra', 'abstract_span_id': 'a3',
             'number': '', 'unit': '', 'text': qualitative}
    recovered = {**structure['declarations'][0], 'abstract_span_id': 'a2', 'number': '92.5', 'text': required}
    rejected = [{'declaration_id': 'extra', 'reason': 'invalid numeric value'}]

    assert n._reject_ungrounded_proposals(rejected, [{'declarations': [extra]}], context, [recovered]) == ['extra']
    assert not n._reject_ungrounded_proposals(rejected, [{'declarations': [extra]}], context, [], scope_only=True)
    wrong = {**extra, 'abstract_span_id': 'a2', 'text': required}
    assert not n._reject_ungrounded_proposals(rejected, [{'declarations': [wrong]}], context, [recovered])


def test_qualitative_locator_row_can_share_a_span_with_an_independently_covered_result():
    _, model, context, proposal = source_structure('本文测试融合模型。排序速度明显提升，准确率为92.5%。')
    measured = n.resolve_structure(proposal, context, model)['declarations'][0]
    extra = {**measured, 'id': 'qualitative', 'number': '', 'unit': '', 'metric': '排序速度',
             'text': context['abstract_spans'][1]['text']}
    errors = [{'declaration_id': 'qualitative', 'reason': 'invalid numeric value'}]

    assert n._reject_ungrounded_proposals(errors, [{'declarations': [extra]}], context, [measured]) == ['qualitative']
    assert n._reject_ungrounded_proposals(errors, [{'declarations': [extra]}], context, []) == []
    missing = {**extra, 'metric': '准确率'}
    assert n._reject_ungrounded_proposals(errors, [{'declarations': [missing]}], context, []) == []


def test_non_literal_locator_metric_can_be_retired_when_only_qualitative_clause_is_unaddressed():
    _, model, context, proposal = source_structure('本文考察融合模型。组间差异显著，准确率为92.5%。')
    measured = n.resolve_structure(proposal, context, model)['declarations'][0]
    extra = {**measured, 'id': 'qualitative', 'number': '', 'unit': '', 'metric': '队列比较的统计意义',
             'text': context['abstract_spans'][1]['text']}
    errors = [{'declaration_id': 'qualitative', 'reason': 'invalid numeric value'}]

    assert n._reject_ungrounded_proposals(errors, [{'declarations': [extra]}], context, [measured]) == ['qualitative']


def test_native_monetary_unit_is_preserved_across_a_pdf_line_break():
    source = '该方案预计每年节省费用520 万\n元，缩短调度时间8 天。'
    candidates, _ = n.numeric_candidates(source)

    amount = next(row for row in candidates if row['value'] == '520')
    assert amount['unit'] == '万元'
    assert n._locator_source_unit(source, amount['end']) == '万元'


def test_native_molar_energy_interval_preserves_both_measured_endpoints():
    source = '结合能为−5.473 至 −4.103 kcal/mol。'
    candidates, _ = n.numeric_candidates(source)

    assert [(row['value'], row['unit']) for row in candidates] == [('5.473', 'kcal/mol'), ('4.103', 'kcal/mol')]


def test_statistical_confidence_level_is_a_qualifier_and_interval_bounds_are_retained():
    source = '干预前后差值降低0.064分（95%CI：−0.098 至 −0.030）。'
    candidates, _ = n.numeric_candidates(source)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('0.064', None), ('95', 'comparison_condition'), ('0.098', None), ('0.03', None),
    ]


def test_calendar_components_in_a_result_sentence_are_not_measurement_candidates():
    text = '统计覆盖2021年7月到2026年1月两组数据，处理时间降低20%。'
    candidates, excluded = n.numeric_candidates(text)

    assert [row['value'] for row in candidates] == ['20']
    assert {row['value'] for row in excluded if row['reason'] == 'calendar_date'} == {'2021', '7', '2026', '1'}


def test_named_alloy_grade_is_distinct_from_a_typed_measured_quantity():
    text = '比较 Custom 465 钢的原始组织，平均晶粒尺寸为12.8 μm。'
    candidates, excluded = n.numeric_candidates(text)

    assert [row['value'] for row in candidates] == ['12.8']
    assert [(row['value'], row['reason']) for row in excluded] == [('465', 'identifier_or_metric_index')]


def test_unitless_ordered_measurements_keep_uncertainty_with_each_center():
    text = '与三个参照化合物对应的系数分别为2.65±0.10、2.64±0.09和2.58±0.11，组间差异显著。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('condition_kind')) for row in candidates] == [
        ('2.65', None), ('0.1', 'measurement_uncertainty'), ('2.64', None),
        ('0.09', 'measurement_uncertainty'), ('2.58', None), ('0.11', 'measurement_uncertainty'),
    ]


def test_classification_task_size_remains_a_condition_for_measured_accuracy():
    text = '在数据集上完成166类分类任务，准确率提高33.78%。另有方法将可识别的故障类别数增加至166类。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('166', 'comparison_condition'), ('33.78', None), ('166', None),
    ]


def test_modal_missingness_assigned_as_a_test_condition_is_distinct_from_a_measured_rate():
    text = '模态缺失率为0.9时，分类准确率提高33.78%。实际检测发现，模态缺失率为12.7%。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('0.9', 'comparison_condition'), ('33.78', None), ('12.7', None),
    ]


def test_pdf_page_counter_tokens_do_not_become_numeric_results():
    text = '在本组中错误率降低到70%。第 2 页，共 70 页\n另一个试验的错误率降低到2%。'
    candidates, excluded = n.numeric_candidates(text)

    assert [row['value'] for row in candidates] == ['70', '2']
    assert [(row['value'], row['reason']) for row in excluded] == [('2', 'pagination'), ('70', 'pagination')]


def test_page_count_proposal_is_excluded_without_retiring_shared_real_claim():
    _, model, context, structure = source_structure('本文提出融合模型。准确率92.5%，第 2 页，共 70 页\n。')
    extra = {**structure['declarations'][0], 'id': 'footer', 'number': '70', 'unit': '页', 'metric': '总页数'}
    structure['declarations'].append(extra)
    structure['mappings'].append({**copy.deepcopy(structure['mappings'][0]), 'declaration_id': 'footer'})
    resolved = n.resolve_structure(structure, context, model)
    cleaned, audit = n.prune_non_numeric_declarations(resolved, context)

    assert [row['id'] for row in cleaned['declarations']] == ['d1']
    assert [row['reason'] for row in audit] == ['source_page_counter']


def test_duplicate_folio_on_same_footer_line_is_excluded_but_next_line_result_remains():
    duplicated = '实验准确率明显改善，第 2 页，共 70 页2\n后续研究将继续深入。'
    actual = '第 2 页，共 70 页\n2%的误差是本次实验测得。'

    candidates, excluded = n.numeric_candidates(duplicated)
    assert candidates == []
    assert [(row['value'], row['reason']) for row in excluded] == [('2', 'pagination'), ('70', 'pagination'), ('2', 'pagination')]
    assert [row['value'] for row in n.numeric_candidates(actual)[0]] == ['2']


def test_literal_procurement_project_amount_is_context_for_the_reported_experiment():
    text = '将流程用于520万\n元的校级采购项目，交付周期缩短8天。该项目费用实际节省125万元。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('520', 'comparison_condition'), ('8', None), ('125', None),
    ]


def test_shared_millimeter_unit_binds_both_ordered_measured_differences():
    source = '两项轮廓量相对参照组分别相差3.18和4.67毫米。'
    candidates, _ = n.numeric_candidates(source)

    assert [(row['value'], row['unit']) for row in candidates] == [('3.18', 'mm'), ('4.67', 'mm')]


def test_native_heat_conditions_preserve_grain_size_results():
    text = ('比较Custom 465退火组织。800 ℃处理5 s后，平均晶粒尺寸为350 nm。'
            '820 ℃及850 ℃时，晶粒尺寸分别为390 nm和450 nm。')
    candidates, excluded = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('800', 'comparison_condition'), ('5', 'comparison_condition'), ('350', None),
        ('820', 'comparison_condition'), ('850', 'comparison_condition'), ('390', None), ('450', None),
    ]
    assert any(row['value'] == '465' and row['reason'] == 'identifier_or_metric_index' for row in excluded)


def test_native_heat_treatment_schedule_values_stay_conditions_for_material_readings():
    text = ('比较Custom 465马氏体时效不锈钢6.2%的处理结果。800℃退火处理的试样强度提升12%。'
            '800 ℃ × 5 s及平均有效晶粒尺寸350 nm，820 ℃和850 ℃短时加热后平均有效尺寸为390 nm和450 nm。')
    candidates, excluded = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('6.2', None), ('800', 'comparison_condition'), ('12', None), ('800', 'comparison_condition'),
        ('5', 'comparison_condition'), ('350', None), ('820', 'comparison_condition'),
        ('850', 'comparison_condition'), ('390', None), ('450', None),
    ]
    assert any(row['value'] == '465' and row['reason'] == 'identifier_or_metric_index' for row in excluded)


def test_temperature_strain_and_cold_rolling_qualify_actual_material_results():
    text = ('试样经99%冷轧，真应变低于5.0%时平均硬度提高12%。'
            '800 ℃\n 5 s及其对应材料的平均有效晶粒尺寸350 nm。'
            '820 ℃和850 ℃短时再结晶后平均有效尺寸分别为390 nm和450 nm。')
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('99', 'comparison_condition'), ('5', 'comparison_condition'), ('12', None),
        ('800', 'comparison_condition'), ('5', 'comparison_condition'), ('350', None),
        ('820', 'comparison_condition'), ('850', 'comparison_condition'), ('390', None), ('450', None),
    ]


def test_layout_split_thermal_process_names_and_strain_thresholds_are_setup():
    text = ('真应变超过5.0%后强度上升，在12.0%的应变时观察到明显变化。'
            '800 ℃退\n火5 s及复测，其平均有效晶粒尺寸为350 nm。'
            '820 ℃和850 ℃短时退\n火后，平均晶粒尺寸分别为390 nm和450 nm。')
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('5', 'comparison_condition'), ('12', 'comparison_condition'), ('800', 'comparison_condition'),
        ('5', 'comparison_condition'), ('350', None), ('820', 'comparison_condition'),
        ('850', 'comparison_condition'), ('390', None), ('450', None),
    ]


def test_per_standard_deviation_predictor_is_a_condition_and_actual_funding_is_measured():
    text = '每升高1个标准差，平均得分降低0.064分。实际运营经费为44.00万元和20.00万元。'
    candidates, _ = n.numeric_candidates(text)

    assert [(row['value'], row.get('unit'), row.get('role')) for row in candidates] == [
        ('1', None, 'comparison_condition'), ('0.064', '分', None), ('44', '万元', None), ('20', '万元', None),
    ]
    budget, _ = n.numeric_candidates('按经费上限100万元设置方案。')
    assert all(row.get('role') == 'comparison_condition' for row in budget)


def test_point_estimate_carries_the_printed_confidence_interval_into_validation():
    _, model, context, structure = source_structure(
        '本文评估一种融合方案。平均评分降低0.064分（95%CI：−0.098至−0.030）。')
    structure['declarations'][0].update(number='0.064', metric='评分降低幅度', unit='分', condition='')
    resolved = n.resolve_structure(structure, context, model)
    claim = resolved['declarations'][0]

    assert n.numeric_declaration_values(claim) == {'0.064', '0.098', '0.03'}
    assert '−0.098至−0.030' in claim['text']
    assert n._uncovered_structure_candidates([claim], context) == []
    assert n.validate_structure(resolved, context, model)
    assert n.resolve_structure(resolved, context, model)['declarations'][0] == claim


def test_confidence_interval_verdict_needs_evidence_of_both_printed_bounds():
    quote = '平均评分降低0.064分（95%CI：−0.098至−0.030）。'
    _, model, context, structure = source_structure('本文评估一种融合方案。' + quote)
    structure['declarations'][0].update(number='0.064', metric='评分降低幅度', unit='分', condition='')
    declaration = n.resolve_structure(structure, context, model)['declarations'][0]
    rows = [
        {'declaration_id': 'd1', 'declaration': declaration, 'status': 'consistent', 'reason': '', 'suggestion': '',
         'evidence': [{'quote': body, 'page': 8}]}
        for body in (quote, '平均评分降低0.064分。', '平均评分降低0.064分（95%CI：−0.098至0.030）。')
    ]

    n.conservative_evidence_guard(rows)

    assert [row['status'] for row in rows] == ['consistent', 'inconclusive', 'inconclusive']


def test_load_condition_and_dimension_label_leave_measured_outcomes_in_scope():
    abstract = ('在户外400 W·m-2 热负荷下，3D 打印材料的热源温度平均低18.8 ℃。'
                '测得热流密度为400 W·m-2。于4 °C 进行冷藏期间，实测损失率为15%。')
    accepted, excluded = n.numeric_candidates(abstract)
    assert [(row['value'], row.get('role')) for row in accepted] == [
        ('400', 'comparison_condition'), ('18.8', None), ('400', None),
        ('4', 'comparison_condition'), ('15', None),
    ]
    assert ('3', 'identifier_or_metric_index') in {(row['value'], row['reason']) for row in excluded}


def test_structure_repair_reports_uncovered_percentage_when_declarations_are_scalar():
    abstract = '模型准确率为92.5%。'
    candidates, excluded = n.numeric_candidates(abstract)
    context = {
        'abstract': abstract, 'abstract_spans': n.abstract_spans(abstract),
        'numeric_candidates': candidates, 'excluded_numeric_tokens': excluded,
        'section_aliases': {},
    }
    model = {'sections': {}, 'blocks': []}
    invalid = {'declarations': 37, 'preconditions': [
        {'id': key, 'passed': True, 'reason': '原文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)
    ]}

    diagnostics = n.structure_failure_diagnostics(invalid, context, model)
    missing = [item for item in diagnostics if item['kind'] == 'uncovered_numeric_candidates']
    assert [row['value'] for item in missing for row in item['candidates']] == ['92.5']

@pytest.mark.parametrize('criterion', ['（CR＜0.10）', '( C R < 0.08 )', '（CR≤0.12）'])
def test_judgment_matrix_consistency_criterion_is_not_a_reported_numeric_result(criterion):
    abstract = ('采用层次分析法对比例指标加权，通过判断矩阵一致性检验'
                + criterion + '，最后报告模型准确率94.4%。')
    _, _, context, _ = source_structure(abstract)
    rows = context['numeric_candidates']
    assert len(rows) == 2
    assert rows[0].get('role') == 'comparison_condition'
    assert rows[1]['value'] == '94.4' and 'role' not in rows[1]
    assert n._uncovered_structure_candidates([], context) == [{'abstract_span_id': 'a1', 'value': '94.4'}]


@pytest.mark.parametrize('source', [
    '通过判断矩阵一致性检验（RI＜0.10），模型准确率94.4%。',
    '判断矩阵一致性检验结果表明，实测CR＜0.10，模型准确率94.4%。',
    '三组样本均通过判断矩阵一致性检验（CR＜0.10），模型准确率94.4%。',
    '通过判断矩阵一致性检验（CR＝0.10），模型准确率94.4%。',
])
def test_reported_consistency_or_other_matrix_quantities_still_require_coverage(source):
    candidates, _ = n.numeric_candidates(source)
    assert len(candidates) == 2
    assert candidates[0]['value'] == '0.1' and 'role' not in candidates[0]

def test_reported_plan_values_remain_required_without_admitting_setup_values():
    abstract = ('求解结果表明，在预算区间3000～5500万元、用工上限900人时，获得28套非支配方案。'
                '按权重（0.33、0.34、0.33）进行TOPSIS排序，由17项任务组成均衡推荐方案，'
                '预算3410万元、用工889人、综合效益70.66、协调水平69.59、'
                '综合风险33.44、相对贴近度0.7147。')
    _, _, context, _ = source_structure(abstract)
    assert {row['value'] for row in n._uncovered_structure_candidates([], context)} == {
        '28', '17', '3410', '889', '70.66', '69.59', '33.44', '0.7147',
    }


@pytest.mark.parametrize('source', [
    '预计形成28套方案，预算上限5500万元，用工不超过900人。',
    '若筛选出28套方案，推荐方案预算3410万元、用工889人仅为拟定的参考值。',
    '按约束设置17项预算门槛，备选方案预算3410万元、最高允许用工889人。',
])
def test_planning_assumptions_do_not_become_reported_plan_results(source):
    _, _, context, _ = source_structure(source)
    assert n._uncovered_structure_candidates([], context) == []

def test_recommended_plan_fields_preserve_grouped_numerals_in_parentheses():
    abstract = ('根据综合排序选出由17项任务组成的推荐方案（预算：3,410万元、人力需求889 人·月、'
                '效益70.66、协调水平69.59、风险33.44、贴近度0.7147），另有权重0.3。')
    _, _, context, _ = source_structure(abstract)
    assert {row['value'] for row in n._uncovered_structure_candidates([], context)} == {
        '17', '3410', '889', '70.66', '69.59', '33.44', '0.7147',
    }


def test_treatment_arm_percentages_and_shared_suffix_stay_distinct_from_reported_changes():
    abstract = ('分别设置10%处理组和对照组，测得磨损降低10%。'
                '5%和10%提取物组的读数均下降。10%提取\n物组的响应趋稳。')
    _, _, context, _ = source_structure(abstract)

    percentages = [
        (row['value'], row.get('role'))
        for row in context['numeric_candidates'] if abstract[row['end']] == '%'
    ]
    assert percentages == [
        ('10', 'comparison_condition'), ('10', None), ('5', 'comparison_condition'),
        ('10', 'comparison_condition'), ('10', 'comparison_condition'),
    ]
    assert n._uncovered_structure_candidates([], context) == [
        {'abstract_span_id': context['numeric_candidates'][1]['abstract_span_id'], 'value': '10'},
    ]


def test_parenthesized_protocol_settings_leave_same_values_in_measured_results():
    abstract = ('参照规范开展材料浸出试验（3%乙酸，100 °C，每次30 min，三次）。'
                '处理后测得温度达到100 °C，溶液浓度降低3%，响应时间降至30 min。')
    candidates, _ = n.numeric_candidates(abstract)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('3', 'comparison_condition'), ('100', 'comparison_condition'), ('30', 'comparison_condition'),
        ('100', None), ('3', None), ('30', None),
    ]


def test_defined_rating_equalities_keep_observed_scores_and_exclude_configuration():
    abstract = ('所用规范规定以1～5的耐磨评级（RR）表示表面状态。'
                '完成磨耗试验后，观察到RR = 2，后续磨耗后RR = 4，参考样品外观完好（RR = 5）。'
                '试验前设定RR = 3作为分组阈值，配置的MX = 6仅为编号。')
    candidates, excluded = n.numeric_candidates(abstract)

    assert [(row['value'], row.get('role')) for row in candidates] == [
        ('1', 'comparison_condition'), ('5', 'comparison_condition'),
        ('2', None), ('4', None), ('5', None), ('3', 'comparison_condition'),
    ]
    assert ('6', 'no_measurable_result_context') in [(row['value'], row['reason']) for row in excluded]


def test_measured_equipment_and_peak_token_counts_require_their_source_units():
    abstract = '本文改进设备调度。实测候选设备平均3.2台，峰值输入稳定在约3.8k Token。'
    _, model, context, structure = source_structure(abstract)
    results = context['numeric_candidates']
    assert [(r['value'], r['unit']) for r in results] == [('3.2', '台'), ('3.8', 'k Token')]
    assert [(r['value'], r['unit']) for r in n._uncovered_structure_candidates([], context)] == [
        ('3.2', '台'), ('3.8', 'k Token'),
    ]

    for result, metric, wrong_unit in zip(results, ('候选设备', '峰值输入'), ('个', 'Token')):
        structure['declarations'][0].update(
            abstract_span_id=result['abstract_span_id'], number=result['value'],
            metric=metric, unit=result['unit'],
        )
        resolved = n.resolve_structure(structure, context, model)
        assert n.validate_structure(resolved, context, model, check_coverage=False)
        resolved['declarations'][0]['unit'] = wrong_unit
        with pytest.raises(n.ContractError, match='numeric unit is not a candidate'):
            n.validate_structure(resolved, context, model, check_coverage=False)


@pytest.mark.parametrize('source', [
    '试验计划平均配置3.2台设备。',
    '型号为X-3.2台式设备，标识为GPU3.8kTokenX。',
    '语料数据集的文本长度为3.8k Token。',
    '峰值输入预算设为3.8k Token。',
    '预计峰值输入稳定在约3.8k Token。',
])
def test_equipment_and_token_settings_do_not_become_measurement_claims(source):
    candidates, _ = n.numeric_candidates(source)
    assert not [item for item in candidates if item.get('unit') in {'台', 'k Token'}]
