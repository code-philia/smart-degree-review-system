import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def comparison_case(source, *, source_backed=True):
    ir, _, structure = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    title = '3.4 项目停机率与历史批次对比'
    model['pages'][8] = {'lines': [{'id': 'native-heading', 'text': title}]}
    model['sections']['exp'].update(title=title, page=8, heading_line_ids=['native-heading'])
    for block in n.section_blocks(model, 'exp'):
        if block['source_node_id'] == 'eh':
            block['text'] = title
        if block['source_node_id'] == 'data':
            block['text'] = source
            block['provenance'] = (
                [{'kind': 'source', 'source_id': 'pdf', 'page_index': 7, 'bbox': [10, 70, 250, 100]}]
                if source_backed else []
            )
    abstract = '本文提出维护方案。项目停机率为6.25%，与历史批次平均水平相比降低12.75个百分点。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    span = next(item for item in context['abstract_spans'] if '12.75' in item['text'])
    structure['contributions'][0]['text'] = '本文提出维护方案'
    structure['declarations'][0].update(
        abstract_span_id=span['id'], source_context=span['text'],
        text='与历史批次平均水平相比降低12.75个百分点', number='12.75',
        metric='停机率降低', unit='个百分点', comparison='relative', condition='与历史批次平均水平相比',
    )
    structure['mappings'][0]['evidence'] = [{'source_node_id': 'eh', 'quote': title, 'page': 8}]
    return structure, context, model


@pytest.mark.parametrize('difference', ['12.75', '11.75'])
def test_native_historical_rate_comparison_retrieves_reported_difference(difference):
    source = (
        '五个历史批次的停机率介于9.5%—22.0%，平均为19.0%。本项目\n'
        f'停机率为6.25%，低于五个历史批次，比历史平均水平低{difference} 个百分点。'
    )
    structure, context, model = comparison_case(source)

    assert n.validate_structure(structure, context, model, check_coverage=False)
    candidates, _ = n.retrieve_candidates(structure['declarations'], structure['mappings'], model)

    assert any(row['source_node_id'] == 'data' and row['page'] == 8 and difference in row['text']
               for row in candidates)


@pytest.mark.parametrize(('statement', 'source_backed'), [
    ('本项目停机率为6.25%，比历史平均水平低12.75个百分点。', False),
    ('计划将本项目停机率降至6.25%，比历史平均水平低12.75个百分点。', True),
    ('已有研究报道本项目停机率为6.25%，比历史平均水平低12.75个百分点。', True),
    ('本项目损耗率为6.25%，比历史平均水平低12.75个百分点。', True),
    ('本项目停机率为6.25%，比历史平均水平低12.75%。', True),
])
def test_historical_comparison_heading_requires_a_local_actual_rate_difference(statement, source_backed):
    source = '五个历史批次的停机率平均为19.0%。' + statement
    structure, context, model = comparison_case(source, source_backed=source_backed)

    with pytest.raises(n.ContractError, match='mapped experiment classification lacks supporting source text'):
        n.validate_structure(structure, context, model, check_coverage=False)
