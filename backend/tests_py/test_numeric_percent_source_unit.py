import json

import pytest

import numeric_consistency as n
from test_numeric_source_contract import source_structure


@pytest.mark.parametrize(('number', 'quote'), [
    ('120', '处理温度为120 °C'),
    ('200', '入口浓度为200 ppm'),
    ('120-140', '温度区间为120-140 °C'),
])
def test_percentage_proposal_cannot_relabel_a_physical_quantity(number, quote):
    abstract = '本文提出检测框架。' + quote + '，实测效率相对提高120%。'
    _, model, context, structure = source_structure(abstract)
    structure['declarations'][0].update(number=number, unit='%', metric='效率增幅', text=quote)
    resolved = n.resolve_structure(structure, context, model)

    with pytest.raises(n.ContractError, match='percentage unit'):
        n.validate_structure(resolved, context, model, check_coverage=False)


@pytest.mark.parametrize(('quote', 'number', 'unit'), [
    ('实测效率相对提高120%。', '120', '%'),
    ('浓度实测达到5 vol%。', '5', 'vol%'),
    ('性能相对提高50～65%。', '50～65', '%'),
    ('提升5.3个百分点。', '5.3', '百分点'),
])
def test_percentage_contract_keeps_supported_source_units(quote, number, unit):
    _, model, context, structure = source_structure('本文提出检测框架。' + quote)
    structure['declarations'][0].update(number=number, unit=unit, metric='性能', text=quote)
    resolved = n.resolve_structure(structure, context, model)

    assert n.validate_structure(resolved, context, model, check_coverage=False)


def test_targeted_percentage_proposal_cannot_use_same_number_at_a_physical_offset():
    abstract = '本文提出检测框架。处理温度为120 °C，效率相对提高120%。'
    _, model, context, structure = source_structure(abstract)
    initial = {**structure, 'declarations': [], 'mappings': [], 'contributions': []}
    candidates = [x for x in context['numeric_candidates'] if x['value'] == '120']
    assert len(candidates) == 2

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        return {'claims': [
            {'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
             'metric': '效率', 'unit': '%', 'comparison': '相对增幅',
             'experiment_section_ids': [next(alias for alias, sid in context['section_aliases'].items() if sid == 'exp')]}
            for target in packet['targets']
        ]}

    targets = [{'abstract_span_id': row['abstract_span_id'], 'value': '120', 'start': row['start']}
               for row in candidates]
    recovered, actions = n._recover_uncovered_structure(initial, model, context, targets, call, None,
                                                         counterpart_abstract=None, whole_body=True)

    assert [d['number'] for d in recovered['declarations']] == ['120']
    assert {row['start'] for row in actions if row['kind'] == 'targeted_source_candidate'} == {candidates[1]['start']}


def test_explicit_operating_inputs_do_not_mask_a_measured_temperature_or_concentration():
    abstract = ('在200 ppm的供气条件下，在60–200 °C均测得回收率达到100%。'
                '120 °C下记录响应，120–140 °C范围内可保持回收率96%。'
                '运行时测得出口气体浓度降至200 ppm，最高实测温度140 °C。')
    candidates, _ = n.numeric_candidates(abstract)
    assert [(row['value'], row.get('role')) for row in candidates if row['value'] in {'200', '60', '120', '140', '100', '96'}] == [
        ('200', 'comparison_condition'), ('60', 'comparison_condition'), ('200', 'comparison_condition'),
        ('100', None), ('120', 'comparison_condition'), ('120', 'comparison_condition'),
        ('140', 'comparison_condition'), ('96', None), ('200', None), ('140', None),
    ]


@pytest.mark.parametrize(('source', 'number'), [
    ('效率降低14.80 个百\n分点。', '14.8'),
    ('满足率分别提高9.64 和 17.51 个百分点。', '9.64'),
])
def test_percentage_points_accept_a_wrapped_or_later_shared_source_unit(source, number):
    _, model, context, structure = source_structure('本文建立检测框架。' + source)
    structure['declarations'][0].update(number=number, unit='个百分点', metric='变化')
    resolved = n.resolve_structure(structure, context, model)

    assert n.validate_structure(resolved, context, model, check_coverage=False)


def test_spaced_thousands_in_test_repetitions_do_not_create_a_bare_zero():
    source = '在完成20 000 次蒙特卡洛抽样后，回收率下降0.6%。'
    candidates, _ = n.numeric_candidates(source)

    assert [(row['value'], row.get('role')) for row in candidates] == [('20000', 'comparison_condition'), ('0.6', None)]
    count = candidates[0]
    assert source[count['start']:count['end']] == '20 000 次'
    assert n.numeric_values('20 000 次蒙特卡洛抽样') == {'20000'}


def test_spaced_thousands_keep_a_reported_count_separate_from_identifiers():
    source = '实际共记录20\u202f000次蒙特卡洛抽样。实验使用编号X20 000及3次元仿真模型。'
    candidates, _ = n.numeric_candidates(source)
    count, = [row for row in candidates if row['value'] == '20000']
    assert 'role' not in count
    assert count['unit'] == '次'
