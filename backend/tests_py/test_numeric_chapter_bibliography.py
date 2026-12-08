import pytest

import numeric_consistency as numeric
from numeric_navigation import attach_navigation, navigation_model
from test_numeric_native_navigation import native_ir, row


def test_numeric_navigation_resumes_after_each_chapter_bibliography(monkeypatch):
    outline = [
        (1, '第一章 基础', 3), (1, '参考文献', 4),
        (1, '第二章 评估', 5), (2, '2.1 结果与讨论', 5),
        (1, '参考文献', 6), (1, '附录 A', 7),
    ]
    rows = [
        row(3, '第一章 基础'),
        row(3, '对照实验的产率为40%。', y=170, size=12, font='SimSun'),
        row(4, '参考文献'),
        row(4, '前人报道产率为70%。', y=180, size=12, font='SimSun'),
        row(5, '第二章 评估', y=250),
        row(5, '参考文献的续页，记录了80%。', y=125, size=12, font='SimSun'),
        row(5, '2.1 结果与讨论', y=320),
        row(5, '该实验的产率为96%。', y=360, size=12, font='SimSun'),
        row(6, '参考文献'),
        row(6, '前人报道产率为90%。', y=180, size=12, font='SimSun'),
        row(7, '附录 A'),
        row(7, '附录的数值为92%。', y=180, size=12, font='SimSun'),
    ]

    model = navigation_model(attach_navigation('unused.pdf', native_ir(monkeypatch, rows, outline)))
    section = next(s for s in model['sections'].values() if s['title'] == '2.1 结果与讨论')
    measured = [b for b in model['blocks'] if '%' in b['text']]

    assert [(b['page'], b['text']) for b in measured] == [
        (3, '对照实验的产率为40%。'), (5, '该实验的产率为96%。'),
    ]
    assert measured[1]['section_id'] == section['section_id']
    assert numeric.experimental_support(model, section['section_id'])


def test_diastereomeric_ratio_is_one_claim_with_exact_pdf_offsets():
    abstract = '非对映选择性大于\n20 ： 1，分离收率为96%。'
    candidates, excluded = numeric.numeric_candidates(abstract)

    ratio = next((candidate for candidate in candidates if candidate['value'] == '20:1'), None)
    assert ratio is not None
    assert abstract[ratio['start']:ratio['end']] == '20 ： 1'
    assert all(row['value'] not in {'20', '1'} for row in candidates + excluded)
    assert numeric.numeric_values('>20:1 的 d.r.') == {'20:1'}
    assert numeric.numeric_values('非对映体比例大于 20：1') == {'20:1'}


@pytest.mark.parametrize('abstract', [
    '溶剂配比为20:1。',
    '实验于20:10开始。',
    '按20:1配比，产物的对映选择性为96%。',
])
def test_untyped_colon_expressions_are_not_diastereomeric_claims(abstract):
    candidates, _ = numeric.numeric_candidates(abstract)

    assert not any(':' in row['value'] for row in candidates)


@pytest.mark.parametrize('abstract', [
    '选定条件以最高99%的收率和99%的ee获得产物。',
    '该反应的收率高达99%，对映选择性高达99%。',
])
@pytest.mark.parametrize('excess_metric', ['enantiomeric excess', 'ee', '对映选择性'])
def test_equal_yield_and_enantiomeric_excess_bind_to_distinct_source_occurrences(abstract, excess_metric):
    span, = numeric.abstract_spans(abstract)
    candidates, _ = numeric.numeric_candidates(abstract)
    context = {'abstract': abstract, 'abstract_spans': [span], 'numeric_candidates': candidates}
    raw = {'declarations': [
        {'abstract_span_id': span['id'], 'unit': '%', 'number': 99, 'metric': '收率'},
        {'abstract_span_id': span['id'], 'unit': '% ee', 'number': 99, 'metric': excess_metric},
    ]}

    resolved = numeric.resolve_structure(raw, context, {})
    yield_claim, ee_claim = resolved['declarations']

    assert '收率' in yield_claim['text']
    assert '收率' not in ee_claim['text']
    assert not numeric._missing_percentage_occurrences(resolved['declarations'], context)
    missing = numeric._missing_percentage_occurrences([yield_claim], context)
    assert [row['start'] for row in missing] == [abstract.rfind('99')]


def test_untyped_clock_value_keeps_legacy_number_components():
    assert numeric.numeric_values('12:30') == {'12', '30'}


def test_diastereomeric_ratio_verification_target_keeps_atomic_source_and_bound():
    declaration = {
        'text': '非对映体比例大于 20：1', 'number': '20:1',
        'metric': '非对映体比例', 'unit': 'd.r.', 'comparison': 'greater',
    }

    target = numeric.verification_target(declaration)

    assert target['comparison'] == 'greater'
    assert [(item['text'], declaration['text'][item['start']:item['end']])
            for item in target['source_numbers']] == [('20：1', '20：1')]


@pytest.mark.parametrize(('native_name', 'expected'), [
    ('Ir-tBu-BiPhPHOX', True),
    ('Ir-tBu-BiPhPHOX2', False),
    ('Ir-tBu-BiPhPFOx', False),
])
def test_native_hyphenation_matches_only_the_full_method_identifier(native_name, expected):
    from test_numeric_historical_comparison import comparison_case

    structure, context, model = comparison_case(
        f'使用催化剂 {native_name} 开展实验后，历史停机率为18.75%。'
    )
    structure['declarations'][0]['method'] = 'Ir-tBuBiPhPHOX'

    if expected:
        assert numeric.validate_structure(structure, context, model, check_coverage=False)
    else:
        with pytest.raises(numeric.ContractError, match='named method'):
            numeric.validate_structure(structure, context, model, check_coverage=False)


@pytest.mark.parametrize(('metric', 'native', 'foreign'), [
    ('enantiomeric excess', '本组产物最高可达99% ee。', '本组产物的收率为99%。'),
    ('yield', '本组异构体以91-99%的收率获得。', '本组异构体对映选择性为99%。'),
    ('yield', '本组产物以99% yield获得。', '试剂回收率为99%。'),
])
def test_native_percentage_retrieval_distinguishes_yield_excess_and_recovery(metric, native, foreign):
    declaration = {'metric': metric, 'unit': '%', 'number': '99'}
    source = {
        'block_type': 'Paragraph', 'page': 5,
        'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 4, 'bbox': [10, 70, 250, 100]}],
    }

    actual_score, actual_signals = numeric.retrieval_signals(declaration, {**source, 'text': native})
    foreign_score, foreign_signals = numeric.retrieval_signals(declaration, {**source, 'text': foreign})

    assert actual_score > foreign_score
    assert any(signal['kind'] == 'metric' for signal in actual_signals)
    assert all(signal['kind'] != 'metric' for signal in foreign_signals)


@pytest.mark.parametrize('text', [
    '预计最高可达99% ee。',
    '已有研究报道产物最高可达99% ee。',
])
def test_native_reaction_witness_does_not_prioritize_forecasts_or_cited_results(text):
    declaration = {'metric': 'enantiomeric excess', 'unit': '%', 'number': '99'}
    source = {
        'block_type': 'Paragraph', 'page': 5, 'text': text,
        'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 4, 'bbox': [10, 70, 250, 100]}],
    }

    _, signals = numeric.retrieval_signals(declaration, source)

    assert all(signal['kind'] != 'native_reaction_percentage' for signal in signals)


@pytest.mark.parametrize(('larger_result', 'summary', 'table_yield', 'status', 'pages'), [
    ('', 'Ru-X催化的系列反应收率高达99%。', '', 'consistent', {5, 7}),
    ('Ru-X催化时放大批次的收率超过99%。', 'Ru-X催化的系列反应收率高达99%。', '', 'inconclusive', {6, 7}),
    ('', 'Ru-X催化的系列反应转化率高达99%。', '', 'inconsistent', {4}),
    ('', 'Ru-Y催化的系列反应收率高达99%。', '', 'inconsistent', {4}),
    ('', 'Ru-X催化的系列反应收率高达99%。', '99.5%', 'inconsistent', {5}),
])
def test_reaction_maximum_uses_chapter_summary_and_separate_native_results(
        monkeypatch, larger_result, summary, table_yield, status, pages):
    outline = [
        (1, '第三章 反应研究', 4), (2, '3.2 结果与讨论', 4),
        (3, '3.2.1 底物拓展', 4), (3, '3.2.2 放大结果', 6),
        (2, '3.3 本章小结', 7),
    ]
    rows = [
        row(4, '第三章 反应研究'), row(4, '3.2 结果与讨论', y=190),
        row(4, '3.2.1 底物拓展', y=240),
        row(4, 'Ru-X催化的产物收率为91%。', y=280, size=12, font='SimSun'),
        row(5, 'Ru-X催化的另一底物收率为99%。', y=140, size=12, font='SimSun'),
        row(6, '3.2.2 放大结果'),
        row(7, '3.3 本章小结'), row(7, summary, y=180, size=12, font='SimSun'),
    ]
    if larger_result:
        rows.insert(-2, row(6, larger_result, y=180, size=12, font='SimSun'))
    model = navigation_model(attach_navigation('unused.pdf', native_ir(monkeypatch, rows, outline)))
    for block in model['blocks']:
        for provenance in block['provenance']:
            provenance.update(kind='source', source_id='pdf')
    sections = {s['title']: s['section_id'] for s in model['sections'].values()}
    observation = next(b for b in model['blocks'] if '91%' in b['text'])
    result = {'declaration_id': 'd1', 'status': 'inconsistent', 'reason': '已有数据最高只有91%。',
              'suggestion': '', 'evidence': [{**observation, 'quote': observation['text']}], 'declaration': {
                  'id': 'd1', 'metric': '收率', 'unit': '%', 'number': '99', 'method': 'Ru-X',
                  'comparison': 'absolute', 'text': '收率高达99%。',
              }}
    mapping = {'declaration_id': 'd1', 'chapter_id': sections['第三章 反应研究'],
               'experiment_section_ids': [sections['3.2.1 底物拓展']]}

    if table_yield:
        sid = sections['3.2.1 底物拓展']
        headers = ['Catalyst', 'Yield (%)']
        model['tables'] = [{
            'table_id': 'p5-t1', 'section_id': sid, 'page': 5, 'native_cells_grounded': True,
            'row_count': 2, 'column_count': 2, 'reliability': 'reliable',
            'matrix': [headers, ['Ru-X', table_yield]], 'column_headers': headers,
        }]
        result.update(reason=f'同一方法的原生表格报告收率为{table_yield}。', evidence=[{
            'block_id': 'p5-t1', 'source_node_id': 'table', 'section_id': sid,
            'page': 5, 'quote': f'Ru-X | Yield {table_yield}',
        }])

    numeric.conservative_evidence_guard([result], model=model, mappings=[mapping])

    assert result['status'] == status
    assert {e['page'] for e in result['evidence']} == pages


@pytest.mark.parametrize(('reported_lower', 'body_method', 'table_ratio', 'expected'), [
    ('在改变反应条件后，产物B的非对映选择性为4:1。', 'Ir-X', '', 'consistent'),
    ('在相同反应条件下，产物B的非对映选择性为4:1。', 'Ir-X', '', 'inconclusive'),
    ('在改变反应条件后，产物B的非对映选择性为4:1。', 'Ir-Y', '', 'inconclusive'),
    ('在改变反应条件后，产物B的非对映选择性为4:1。', 'Ir-X', '5:1', 'inconclusive'),
    ('在改变反应条件后，产物B的非对映选择性为4:1。', 'Ir-X', '<=20:1', 'inconclusive'),
    ('在相同条件下，产物B的非对映选择性不大于20:1。', 'Ir-X', '', 'inconclusive'),
])
def test_native_diastereomeric_threshold_uses_method_and_changes_in_setup(
        monkeypatch, reported_lower, body_method, table_ratio, expected):
    outline = [
        (1, '第三章 反应研究', 4), (2, '3.2 结果与讨论', 4),
        (3, '3.2.1 底物拓展', 4), (2, '3.3 本章小结', 9),
        (1, '第四章 全文总结', 11),
    ]
    rows = [
        row(4, '第三章 反应研究'), row(4, '3.2 结果与讨论', y=190), row(4, '3.2.1 底物拓展', y=240),
        row(5, '标准反应的产物A非对映选择性大于20:1。' + reported_lower, y=180, size=12, font='SimSun'),
        row(6, f'aReaction conditions: {body_method}.', y=180, size=12, font='SimSun'),
        row(9, '3.3 本章小结'),
        row(9, '使用Ir-X时，产物的非对映选择性大于20:1。', y=180, size=12, font='SimSun'),
        row(11, '第四章 全文总结'),
        row(11, 'Ir-X制得相应产品，非对映选择性大于20:1。', y=180, size=12, font='SimSun'),
    ]
    model = navigation_model(attach_navigation('unused.pdf', native_ir(monkeypatch, rows, outline)))
    for block in model['blocks']:
        for provenance in block['provenance']:
            provenance.update(kind='source', source_id='pdf')
    sections = {s['title']: s['section_id'] for s in model['sections'].values()}
    declaration = {'id': 'd1', 'metric': '非对映选择性', 'unit': 'dr', 'number': '20:1',
                   'method': 'Ir-X', 'comparison': 'greater', 'condition': '', 'text': '非对映选择性大于20:1'}
    mapping = {'declaration_id': 'd1', 'chapter_id': sections['第三章 反应研究'],
               'experiment_section_ids': [sections['3.2.1 底物拓展']]}
    result = {'declaration_id': 'd1', 'status': 'inconclusive', 'reason': '未定位匹配催化剂。', 'suggestion': '',
              'evidence': [], 'declaration': declaration}

    if table_ratio:
        headers = ['Catalyst', 'Diastereomeric ratio']
        model['tables'] = [{
            'table_id': 'p5-t1', 'section_id': sections['3.2.1 底物拓展'], 'page': 5,
            'native_cells_grounded': True, 'row_count': 2, 'column_count': 2, 'reliability': 'reliable',
            'bbox': [25, 75, 150, 200],
            'matrix': [headers, ['Ir-X', table_ratio]], 'column_headers': headers,
        }]

    candidates, _ = numeric.retrieve_candidates([declaration], [mapping], model)
    numeric.conservative_evidence_guard([result], model=model, mappings=[mapping])

    selected_summaries = {c['page'] for c in candidates if c['is_primary'] and c['page'] in {9, 11}}
    assert selected_summaries == ({9, 11} if body_method == 'Ir-X' else set())
    assert result['status'] == expected
    if expected == 'consistent':
        assert {e['page'] for e in result['evidence']} == {5, 6, 9, 11}
