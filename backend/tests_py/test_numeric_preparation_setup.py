import numeric_consistency as n


def source_context(abstract):
    candidates, excluded = n.numeric_candidates(abstract)
    return {'abstract': abstract, 'abstract_spans': n.abstract_spans(abstract),
            'numeric_candidates': candidates, 'excluded_numeric_tokens': excluded}


def test_preparation_recipe_and_carbonization_conditions_keep_their_exact_occurrences():
    source = ('确定了纤维毡优化制备工艺（PVA 质量\n分数1.0%-1.8%、短纤维质量分数0.08%-0.3%、纤维长度4-6 mm）。'
              '用核磁共振定量证实主链环氧基团保留率为100%，平均粒径测得为36.9 nm。'
              '经650 ℃碳化获得的复合材料，实测表面温度为650 ℃且屏蔽效能为71.9 dB。'
              '实测另一批纤维长度为4–6 mm，分析得到质量分数为1.0%–1.8%。')
    context = source_context(source)
    assert [(row['abstract_span_id'], row['value'], row.get('role')) for row in context['numeric_candidates']] == [
        ('a1', '1', 'comparison_condition'), ('a1', '1.8', 'comparison_condition'),
        ('a1', '0.08', 'comparison_condition'), ('a1', '0.3', 'comparison_condition'),
        ('a1', '4', 'comparison_condition'), ('a1', '6', 'comparison_condition'),
        ('a2', '100', None), ('a2', '36.9', None),
        ('a3', '650', 'comparison_condition'), ('a3', '650', None), ('a3', '71.9', None),
        ('a4', '4', None), ('a4', '6', None), ('a4', '1', None), ('a4', '1.8', None),
    ]
    obligations = n._uncovered_structure_candidates([], context)
    assert {row['abstract_span_id'] for row in obligations} == {'a2', 'a3', 'a4'}
    assert {row['value'] for row in obligations if row['abstract_span_id'] == 'a2'} == {'100', '36.9'}


def test_locator_setup_pruning_preserves_an_equal_measured_value_in_the_same_span():
    source = '经650 ℃碳化获得的复合材料，实测表面温度为650 ℃，屏蔽效能为71.9 dB。'
    setup = {'id': 'setup', 'abstract_span_id': 'a1', 'text': '经650 ℃碳化', 'number': '650',
             'metric': '碳化温度', 'unit': '℃'}
    result = {**setup, 'id': 'result', 'text': '实测表面温度为650 ℃', 'metric': '表面温度'}
    ambiguous = {**setup, 'id': 'ambiguous', 'text': '650 ℃'}
    mixed = {**setup, 'id': 'mixed', 'text': source}
    response = {'declarations': [setup, result, ambiguous, mixed],
                'mappings': [{'declaration_id': row['id']} for row in (setup, result, ambiguous, mixed)]}
    cleaned, removed = n.prune_non_numeric_declarations(response, source_context(source))
    assert [row['declaration_id'] for row in removed] == ['setup']
    assert [row['id'] for row in cleaned['declarations']] == ['result', 'ambiguous', 'mixed']
    assert [row['declaration_id'] for row in cleaned['mappings']] == ['result', 'ambiguous', 'mixed']


def test_decibels_per_millimeter_and_plain_decibels_remain_distinct():
    source = '单位厚度效能为256.8 dB/mm，另一道试样的屏蔽效能为256.8 dB。'
    context = source_context(source)
    assert [(row['value'], row.get('unit')) for row in context['numeric_candidates']] == [
        ('256.8', 'dB/mm'), ('256.8', 'dB'),
    ]
    declaration = {'abstract_span_id': 'a1', 'number': '256.8', 'unit': 'dB',
                   'text': '屏蔽效能为256.8 dB', 'condition': ''}
    assert n._uncovered_structure_candidates([declaration], context) == [
        {'abstract_span_id': 'a1', 'value': '256.8', 'unit': 'dB/mm'},
    ]
