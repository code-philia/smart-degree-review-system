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
        {'abstract_span_id': 'a3', 'value': '1260'}]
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
