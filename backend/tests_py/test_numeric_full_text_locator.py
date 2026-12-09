import json

import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize(('previous', 'current', 'page', 'section', 'matched'), [
    ('全年净利润下', '降77%。', 8, 'results', True),
    ('观测值上', '升23%。', 8, 'results', True),
    ('全年净利润预计', '降77%。', 8, 'results', False),
    ('全年净利润下', '降77%。', 9, 'results', False),
    ('全年净利润下', '降77%。', 8, 'other', False),
])
def test_numeric_recall_joins_a_native_split_change_verb(previous, current, page, section, matched):
    def block(text, position, section_id, page_number):
        return {'text': text, 'block_type': 'Paragraph', 'section_id': section_id, 'page': page_number,
                'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page_number - 1,
                                'bbox': [70, position, 480, position + 18]}]}

    before = block(previous, 190, 'results', 8)
    after = block(current, 210, section, page)

    assert (n._native_preceding_percent_context(before, after) is before) is matched


def test_numeric_recall_matches_the_same_direction_with_native_wrapped_wording():
    ir, _, _ = fixture()
    model = n.source_model(ir)
    for node, text, top in [('before', '归母净利润下', 190), ('result', '降77%。', 210)]:
        model['blocks'].append({
            'block_id': node, 'source_node_id': node, 'block_type': 'Paragraph', 'text': text,
            'section_id': 'exp', 'page': 8,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 7,
                            'bbox': [70, top, 480, top + 18]}],
        })
    context = n.structure_context({'chinese_abstract': '利润降幅达到77%。'}, model)
    reading, = context['numeric_candidates']

    witnesses = n._full_text_locator_witnesses({'test': reading}, context, model, {'exp'})['test']

    assert [row['source']['source_node_id'] for row in witnesses] == ['result']
    assert witnesses[0]['preceding_text'] == '归母净利润下'


@pytest.mark.parametrize(('scope', 'metric', 'spacing', 'duplicate', 'recovered'), [
    ('甲乙科技2023年披露经营结果，', '归母净利润下', 20, False, True),
    ('其他科技2023年披露经营结果，', '归母净利润下', 20, False, False),
    ('甲乙科技2022年披露经营结果，', '归母净利润下', 20, False, False),
    ('甲乙科技2023年披露经营结果，', '归母净利润上', 20, False, False),
    ('甲乙科技2023年披露经营结果，', '营业收入下', 20, False, False),
    ('甲乙科技2023年披露经营结果，', '归母净利润下', 65, False, False),
    ('甲乙科技2023年披露经营结果，', '归母净利润下', 20, True, False),
])
def test_omitted_split_financial_measurement_requires_an_owned_native_witness(scope, metric, spacing, duplicate, recovered):
    ir, _, _ = fixture()
    model = n.source_model(ir)

    def line(node, text, top, left=70):
        return {'block_id': node, 'source_node_id': node, 'block_type': 'Paragraph', 'text': text,
                'section_id': 'exp', 'page': 8,
                'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 7,
                                'bbox': [left, top, 480, top + 16]}]}

    model['blocks'].extend([
        line('company-period', scope, 150, left=94),
        line('continuation', '相关经营指标变化明显，其中，', 170),
        line('metric', metric, 190),
        line('reading', '降77%。', 190 + spacing),
        line('other-reading', '下一年甲乙科技净利润降幅达到25%。', 275),
    ])
    if duplicate:
        model['blocks'].extend([line('second-scope', scope, 340), line('second-metric', metric, 360),
                                line('second-reading', '降77%。与上年经营数据合并列示。', 380)])
    context = n.structure_context({'chinese_abstract': '甲乙科技2023年的利润降幅达到77%。'}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}
    earlier = {'declarations': [{'abstract_span_id': 'a1', 'number': '77', 'metric': '利润降幅', 'unit': '%',
                                 'comparison': 'absolute', 'condition': '2023年，甲乙科技'}]}

    result, _ = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        lambda *args, **kwargs: {'claims': []}, None, counterpart_abstract=None, whole_body=True,
        locator_proposals=[earlier],
    )

    if not recovered:
        assert not result['declarations']
        return
    declaration, = result['declarations']
    mapping, = result['mappings']
    assert (declaration['number'], declaration['metric'], declaration['condition']) == ('77', '利润降幅', '2023年，甲乙科技')
    assert {item['source_node_id'] for item in mapping['evidence']} == {'company-period', 'continuation', 'metric', 'reading'}
    assert n.validate_structure(result, context, model)
    candidates, _ = n.retrieve_candidates(result['declarations'], result['mappings'], model)
    assert {'company-period', 'metric', 'reading', 'other-reading'} <= {item['source_node_id'] for item in candidates}


@pytest.mark.parametrize(('unit', 'body_metric', 'temperatures', 'native'), [
    ('μm', '平均有效晶粒尺寸', '800、820 和850', True),
    ('nm', '平均有效晶粒尺寸', '800、850 和820', False),
    ('μm', '平均有效晶粒尺寸', '800、820 和850', False),
    ('μm', '平均有效第二相尺寸', '800、820 和850', True),
])
def test_native_grain_size_measurements_follow_annealing_order(unit, body_metric, temperatures, native):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    title = '4.3 实验结果'
    model['sections']['grain'] = {'section_id': 'grain', 'parent_id': 'other', 'page': 15, 'title': title,
                                 'heading_node_id': 'grain-heading', 'heading_line_ids': ['grain-line']}
    model['pages'][15] = {'lines': [{'id': 'grain-line', 'text': title}]}
    values = '0.35、0.39 和0.45' if unit == 'μm' else '350、390 和450'
    model['blocks'].extend([
        {'block_id': 'grain-heading', 'source_node_id': 'grain-heading', 'section_id': 'grain',
         'page': 15, 'block_type': 'Heading', 'text': title},
        {'block_id': 'grain-protocol', 'source_node_id': 'grain-protocol', 'section_id': 'grain',
         'page': 15, 'block_type': 'Paragraph',
         'text': '短时退火后测量了试样组织。' if native else '另一种无关试样。',
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 14, 'bbox': [50, 210, 500, 228]}]},
        {'block_id': 'grain-values', 'source_node_id': 'grain-values', 'section_id': 'grain',
         'page': 15, 'block_type': 'Paragraph', 'text': f'{temperatures} 试样的{body_metric}分别为{values} {unit}。',
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 14, 'bbox': [50, 230, 500, 248]}]},
    ])
    abstract = ('500 ℃退火1 h 后，屈服强度达到2011 MPa。采用99%冷轧和800 ℃退\n火5 s 工艺，'
                '获得平均有效晶粒尺寸约为350 nm。820 ℃和850 ℃短时退\n火后，'
                '平均有效尺寸分别增至390 nm 和450 nm。')
    context = n.structure_context({'chinese_abstract': abstract}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}

    n._recover_native_grain_measurements(structure, context, model, None)

    assert next(row for row in context['numeric_candidates'] if row['value'] == '500')['role'] == 'comparison_condition'
    if not native or body_metric != '平均有效晶粒尺寸' or temperatures != '800、820 和850':
        assert not structure['declarations']
        return
    assert {row['number']: row['condition'] for row in structure['declarations']} == {
        '350': '800 ℃', '390': '820 ℃', '450': '850 ℃',
    }
    assert all(row['experiment_section_ids'] == ['grain'] for row in structure['mappings'])
    assert all({row['source_node_id'] for row in mapping['evidence']} == {'grain-protocol', 'grain-values'}
               for mapping in structure['mappings'])
    assert n.validate_structure(structure, context, model, check_coverage=False)


@pytest.mark.parametrize(('source', 'expected'), [
    ('退火后试样硬度升高，500 ℃退火时达到最大值577 HV；800 ℃退火时硬度降至242 HV。', True),
    ('退火后试样硬度升高，600 ℃退火时达到最大值577 HV；500 ℃退火时硬度降至242 HV。', False),
    ('预计500 ℃退火后试样硬度达到577 HV。', False),
])
def test_native_annealed_hardness_binds_the_exact_temperature_reading(source, expected):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    title = '4.3 显微硬度'
    model['sections']['hardness'] = {'section_id': 'hardness', 'parent_id': 'other',
        'page': 15, 'title': title, 'heading_node_id': 'hardness-heading', 'heading_line_ids': ['hardness-line']}
    model['pages'][15] = {'lines': [{'id': 'hardness-line', 'text': title}]}
    model['blocks'].extend([
        {'block_id': 'hardness-heading', 'source_node_id': 'hardness-heading', 'section_id': 'hardness',
         'page': 15, 'block_type': 'Heading', 'text': title},
        {'block_id': 'hardness-result', 'source_node_id': 'hardness-result', 'section_id': 'hardness',
         'page': 15, 'block_type': 'Paragraph', 'text': source,
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 14, 'bbox': [50, 230, 500, 248]}]},
    ])
    abstract = '500 ℃退火1 h 后，晶粒组织细化，屈服强度及维氏硬度最高达到2011 MPa 和577 HV。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}

    n._recover_native_annealing_hardness(structure, context, model, None)

    if not expected:
        assert not structure['declarations']
        return
    declaration, = structure['declarations']
    assert (declaration['number'], declaration['unit'], declaration['condition']) == ('577', 'HV', '500 ℃退火')
    assert structure['mappings'][0]['evidence'][0]['source_node_id'] == 'hardness-result'
    assert n.validate_structure(structure, context, model, check_coverage=False)


@pytest.mark.parametrize(('source', 'matched'), [
    ('The RSD was 2.94%.', True), ('The relative standard deviation was 2.94%.', True),
    ('重复性相对标准差为2.94%。', True), ('The SD was 2.94%.', False), ('The ARSD value was 2.94%.', False),
])
def test_relative_standard_deviation_matches_a_bounded_metric(source, matched):
    _, signals = n.retrieval_signals({'metric': '加标回收重复性相对标准偏差', 'number': '2.94'},
                                     {'text': source, 'block_type': 'Paragraph'})
    assert any(signal['kind'] == 'metric' for signal in signals) is matched


@pytest.mark.parametrize(('source', 'metric'), [
    ('样品的RSD为2.94%，均小于20%，符合要求。', 'RSD'),
    ('相对标准偏差均控制在20%以内。', '相对标准偏差'),
    ('RSD was below 20%.', 'RSD'),
    ('样品的RSD为20%。', None), ('平均误差小于20%。', None),
    ('RSD为30%，样品回收率低于20%。', None),
])
def test_source_grounded_rsd_locator_preserves_an_upper_bound(source, metric):
    actual = n._explicit_percent_upper_bound(source, '20', family='rsd')
    assert (actual['metric'] if actual else None) == metric


def test_matrix_effect_bound_is_separate_from_rsd_and_retains_magnitude():
    source = '测得RSD为2.94%，基质效应绝对值小于20%，符合要求。'
    actual = n._explicit_percent_upper_bound(source, '20')
    assert actual == {'metric': '基质效应绝对值', 'family': 'matrix', 'absolute': True}
    assert n._explicit_percent_upper_bound(source, '20', family='rsd') is None
    assert n._explicit_percent_upper_bound('RSD小于20%，基质效应的绝对值为20%。', '20')['family'] == 'rsd'
    assert n._explicit_percent_upper_bound('基质效应的绝对值为20%。', '20') is None


@pytest.mark.parametrize('failure', ['timeout', 'json', 'non_object'])
def test_initial_locator_recovers_with_one_fresh_compact_call(failure):
    ir, facts, structure = fixture()
    calls = []

    def request(messages, *, compact=False):
        calls.append(compact)
        if len(calls) == 1:
            if failure == 'timeout':
                raise TimeoutError('connection timed out')
            if failure == 'json':
                raise json.JSONDecodeError('invalid JSON', '', 0)
            return [], {}
        if len(calls) == 2:
            return structure, {}
        return {'results': [{'declaration_id': 'd1', 'status': 'inconclusive',
                            'reason': '证据未明确统计范围', 'suggestion': '', 'evidence': []}]}, {}

    result = n.run_numeric(ir, facts, request)

    assert calls == [False, True, False]
    assert result['params']['locator_output_retry'] == 'fresh_compact'
    assert result['execution_status'] == 'completed'


@pytest.mark.parametrize(('source_mapped', 'extra'), [(True, ''), (False, ''), (True, '召回率为87%。')])
def test_negative_experiment_gate_preserves_valid_native_mapping(source_mapped, extra):
    ir, _, structure = fixture()
    facts = {'chinese_abstract': '本文提出融合模型，在数据集A准确率为92.5%。' + extra}
    structure['mappings'] = []
    next(condition for condition in structure['preconditions']
         if condition['id'] == 'experiment_subsection')['passed'] = False
    calls = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        calls.append(prompt)
        if len(calls) == 1:
            return structure, {}
        if prompt.startswith('补查') or compact:
            packet = json.loads(prompt.split('\n输入：\n', 1)[1])
            target = next((item for item in packet['targets'] if item['value']=='92.5'), None)
            if not target:
                return {'claims': []}, {}
            ids = {section['title']: section['section_id'] for section in packet['sections']}
            scope = ids.get('3.4 实验结果') if source_mapped else 'not-a-section'
            return {'claims': [{
                'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
                'metric': '准确率', 'number': '92.5', 'unit': '%', 'comparison': 'absolute',
                'condition': '数据集A', 'chapter_id': ids.get('第三章 融合模型'), 'experiment_section_ids': [scope],
            }]}, {}
        return {'results': [{'declaration_id': 'source-r1', 'status': 'inconclusive',
                             'reason': '证据未明确统计范围', 'suggestion': '', 'evidence': []}]}, {}

    result = n.run_numeric(ir, facts, request)
    condition = next(row for row in result['params']['preconditions'] if row['id'] == 'experiment_subsection')

    assert condition['passed'] is source_mapped
    assert result['params']['stage'] == ('numeric_verifier' if source_mapped else 'structure_locator')
    assert bool(result['params']['mappings']) is source_mapped
    if source_mapped:
        assert result['params']['coverage'] == {'expected': 1, 'returned_valid': 1, 'complete': not extra}
    if extra:
        assert result['params']['incomplete_coverage']['uncovered_candidates'] == [{'abstract_span_id': 'a2', 'value': '87'}]


@pytest.mark.parametrize('extra', ['', '召回率为87%。'])
def test_valid_source_mapping_preserves_verification_despite_negative_locator_flag(extra):
    ir, facts, structure = fixture()
    facts['chinese_abstract'] = '本文提出融合模型，在数据集A准确率92.5%。' + extra
    next(condition for condition in structure['preconditions']
         if condition['id'] == 'experiment_subsection')['passed'] = False
    calls = 0

    def request(_messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return structure, {}
        return {'results': [{'declaration_id': 'd1', 'status': 'inconclusive',
                             'reason': '证据未明确统计范围', 'suggestion': '', 'evidence': []}]}, {}

    result = n.run_numeric(ir, facts, request)

    assert calls == 2
    assert result['params']['coverage']['complete'] is (not extra)
    assert result['params']['mappings'][0]['experiment_section_ids'] == ['exp']
    if extra:
        assert result['params']['incomplete_coverage']['uncovered_candidates'] == [
            {'abstract_span_id': 'a2', 'value': '87'},
        ]


def test_full_text_shortlist_keeps_exact_readings_alongside_better_contextual_hits():
    ir, _, _ = fixture()
    model = n.source_model(ir)
    scopes = []
    for index in range(12):
        sid = f'candidate-section-{index}'
        scopes.append(sid)
        model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'level': 2,
                                  'title': '试验结果', 'heading_node_id': None}
        page = 20 + index
        text = ('校准后记录综合风险得分为3.52。' if index == 11
                else f'WITNet系统综合风险得分为3.{20 + index}。')
        model['blocks'].append({'section_id': sid, 'block_id': 'block-' + sid, 'source_node_id': 'node-' + sid,
                                'block_type': 'Paragraph', 'text': text, 'page': page,
                                'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                                                'bbox': [0, 30, 80, 50]}]})
    context = n.structure_context({'chinese_abstract': 'WITNet系统综合风险得分为3.52。'}, model)
    token, = context['numeric_candidates']

    witnesses = n._full_text_locator_witnesses({'r1': token}, context, model, set(scopes))['r1']

    assert any(row['page'] == 31 and '3.52' in row['excerpt'] for row in witnesses)
    assert any('3.20' in row['excerpt'] for row in witnesses)
    assert len(witnesses) <= 8


@pytest.mark.parametrize(('distance', 'attached'), [(19, True), (95, False)])
def test_literal_percent_witness_retains_a_physically_contiguous_preceding_pdf_line(distance, attached):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    prefix = '该产线用于比较年度研发投入和利润，研发投入实测相当于同期净利润的'
    def line(label, text, y):
        return {'block_id': label, 'source_node_id': label, 'section_id': 'exp', 'page': 8,
                'block_type': 'Paragraph', 'text': text, 'provenance': [
                    {'kind': 'source', 'source_id': 'pdf', 'page_index': 7, 'bbox': [70, y, 480, y+19]}]}

    model['blocks'].extend([line('metric-heading', prefix, 220), line('percent-value', '77%。', 220+distance)])
    context = n.structure_context({'chinese_abstract': prefix + '77%。'}, model)
    token, = context['numeric_candidates']

    witnesses = n._full_text_locator_witnesses({'r1': token}, context, model, {'exp'})['r1']
    exact = next((row for row in witnesses if row['source']['source_node_id']=='percent-value'), None)
    assert bool(exact) is attached
    if attached:
        assert [p['source_node_id'] for p in exact['peer_sources']] == ['metric-heading']
        assert exact['excerpt'].strip() == '77%。'
        assert exact['preceding_text'] == prefix


def test_duplicate_locator_proposals_use_the_unique_primary_witness_for_the_same_metric():
    scope = {'sections': {'body': {'title': '4.2 经营结果分析'}, 'summary': {'title': '6.1 研究结论'}}}
    first = {'candidate_id': 'r2', 'witness_id': 'summary-1', 'metric': '研发支出占比', 'unit': '%', 'condition': '该年度'}
    second = {**first, 'witness_id': 'body-1', 'condition': '当地样本'}
    evidence = [
        {'witness_id': 'summary-1', 'section_id': 'S2', 'exact_number': True},
        {'witness_id': 'body-1', 'section_id': 'S1', 'exact_number': True},
    ]
    aliases = {'S1': 'body', 'S2': 'summary'}

    assert n._prefer_primary_locator_proposals([first, second], evidence, scope, {'body', 'summary'}, aliases) == [second]
    different_metric = {**second, 'metric': '全年净利润占比'}
    assert n._prefer_primary_locator_proposals([first, different_metric], evidence, scope, {'body', 'summary'}, aliases) == [first, different_metric]
    assert n._prefer_primary_locator_proposals([first, second], evidence, scope, {'summary'}, aliases) == [first, second]


@pytest.mark.parametrize('model_reply', ['complete', 'first_omits', 'all_omit', 'paired', 'scientific', 'bad_fields',
                                        'unsupported_optional', 'separated_labels'])
def test_locator_accepts_native_unclassified_section_with_grouped_reported_readings(model_reply):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    title = '4.3 WITNet部署情况'
    scientific = model_reply in ('scientific', 'unsupported_optional', 'separated_labels')
    readings = ('3.52±0.68', '4.84±0.91') if model_reply == 'paired' or scientific else ('3.52', '4.84')
    unit = 'ng/L' if scientific else ''
    pair_text = '和'.join((reading + ' ' + unit).strip() for reading in readings)
    body_metric = 'ABCDE的平均值' if scientific else '综合风险得分'
    model['sections']['late-readings'] = {'section_id': 'late-readings', 'parent_id': 'other',
        'heading_node_id': 'late-heading', 'heading_line_ids': ['late-line'], 'page': 15, 'title': title}
    model['pages'][15] = {'lines': [{'id': 'late-line', 'text': title}]}
    model['blocks'].extend([
        {'block_id': 'late-heading', 'source_node_id': 'late-heading', 'section_id': 'late-readings',
         'page': 15, 'block_type': 'Heading', 'text': title},
        {'block_id': 'late-values', 'source_node_id': 'late-values', 'section_id': 'late-readings',
         'page': 15, 'block_type': 'Paragraph', 'text': f'系统{body_metric}分别为{pair_text}。',
         'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 14, 'bbox': [0, 30, 80, 50]}]},
    ])
    if model_reply == 'separated_labels':
        source = model['blocks'][-1]
        source['text'] = '第一组平均含量值为3.52±0.68 ng/L。'
        lines = ['补充说明。', '补充说明。', '补充说明。', '第二组ABCDE平均含量值为4.84±0.91 ng/L。']
        for index, line in enumerate(lines):
            node = f'late-peer-{index}'
            model['blocks'].append({**source, 'block_id': node, 'source_node_id': node, 'text': line})
    assert not n.experimental_support(model, 'late-readings')
    metric_label = 'ABCDE含量值' if scientific else '综合风险得分（日均）'
    context = n.structure_context({'chinese_abstract': f'WITNet系统{metric_label}分别为{pair_text}。'}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}
    earlier_output = {'declarations': [
        {'id': f'd{index}', 'abstract_span_id': 'a1', 'number': value, 'metric': metric_label,
         'unit': '', 'comparison': 'absolute', 'condition': '', 'method': 'WITNet'}
        for index, value in enumerate(('3.52', '4.84'))
    ]}
    retries = []

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        if packet.get('evidence_lookup') != 'entire_body':
            return {'claims': []}
        if packet.get('targeted_retry'):
            target, = packet['targets']
            retries.append(target['value'])
        if model_reply == 'all_omit' or (model_reply == 'first_omits' and not packet.get('targeted_retry')):
            return {'claims': []}
        return {'claims': [
            {'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
             'metric': '不相关的指标名' if model_reply == 'bad_fields' else metric_label,
             'unit': unit, 'comparison': 'absolute', 'condition': '',
             'method': 'InventedMethod' if model_reply == 'unsupported_optional' else 'WITNet',
             'baseline': 'Imaginary comparator' if model_reply == 'unsupported_optional' else '',
             'witness_id': packet['numeric_witnesses'][target['candidate_id']][0]['witness_id']}
            for target in packet['targets']
        ]}

    recovered, actions = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        call, None, counterpart_abstract=None, whole_body=True,
        locator_proposals=[earlier_output] if model_reply in ('all_omit', 'bad_fields') else (),
    )

    assert {row['number'] for row in recovered['declarations']} == set(readings)
    assert all(row['experiment_section_ids'] == ['late-readings'] for row in recovered['mappings'])
    if model_reply == 'separated_labels':
        assert all({item['source_node_id'] for item in row['evidence']} == {'late-values', 'late-peer-3'}
                   for row in recovered['mappings'])
    else:
        assert all(row['evidence'][0]['source_node_id'] == 'late-values' for row in recovered['mappings'])
    assert n.validate_structure(recovered, context, model)
    assert len(actions) == 2
    if model_reply == 'unsupported_optional':
        assert all(row['method'] == '' and row['baseline'] == '' for row in recovered['declarations'])
    expected_retries = ['3.52', '4.84'] if model_reply in ('first_omits', 'all_omit', 'bad_fields', 'unsupported_optional') else []
    assert sorted(retries) == expected_retries


@pytest.mark.parametrize('replacement_unit', ['°', 'eV'])
def test_prior_bad_unit_is_retired_only_when_native_unit_is_covered(replacement_unit):
    ir, _, _ = fixture()
    source = '本研究的接触角平均为92.6°。'
    context = n.structure_context({'chinese_abstract': source}, n.source_model(ir))
    old = {'id': 'old', 'abstract_span_id': 'a1', 'text': source, 'metric': '接触角', 'number': '92.6', 'unit': 'min'}
    later = {**old, 'id': 'recovered', 'unit': replacement_unit}
    errors = [{'declaration_id': 'old', 'reason': 'numeric unit is not a candidate in declaration source'}]

    retired = n._reject_ungrounded_proposals(errors, [{'declarations': [old]}], context, [later])

    assert retired == (['old'] if replacement_unit == '°' else [])


def test_omitted_native_reading_does_not_discard_another_targets_full_text_witness():
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['blocks'].append({
        'section_id': 'exp', 'block_id': 'measurement', 'source_node_id': 'measurement',
        'block_type': 'Paragraph', 'text': '试验测得表面接触角为93°，薄膜厚度为26 nm。',
        'page': 6, 'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 5,
                                     'bbox': [0, 30, 80, 50]}],
    })
    context = n.structure_context({'chinese_abstract': '表面接触角为93°，薄膜厚度为26 nm。'}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)
    ]}

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        if packet.get('evidence_lookup') != 'entire_body':
            return {'claims': []}
        target = next((row for row in packet['targets'] if row['value'] == '26'), None)
        if target is None:
            return {'claims': []}
        witness, *_ = packet['numeric_witnesses'][target['candidate_id']]
        return {'claims': [{
            'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
            'metric': '薄膜厚度', 'unit': 'nm', 'comparison': 'absolute', 'witness_id': witness['witness_id'],
        }]}

    recovered, _ = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context), call, None,
        counterpart_abstract='', whole_body=True,
    )

    assert [row['number'] for row in recovered['declarations']] == ['26']
    assert recovered['mappings'][0]['evidence'][0]['source_node_id'] == 'measurement'


@pytest.mark.parametrize('earlier_chapter', ['other', 'ch', None])
def test_chapter_recap_only_recovers_fragmented_readings_with_native_corroboration(earlier_chapter):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    for sid, chapter, page, title, paragraphs in [
        ('rows', earlier_chapter, 15, '4.3 WITNet部署情况', ['3.52', '4.84']),
        ('recap', 'other', 17, '4.4 本章小结', ['WITNet综合风险得分分别为3.52和4.84。']),
    ]:
        if chapter is None:
            continue
        model['sections'][sid] = {'section_id': sid, 'parent_id': chapter, 'page': page, 'title': title,
                                  'heading_node_id': sid + '-heading', 'heading_line_ids': [sid + '-line']}
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        model['blocks'].append({'block_id': sid + '-heading', 'source_node_id': sid + '-heading',
            'section_id': sid, 'page': page, 'block_type': 'Heading', 'text': title})
        for index, paragraph in enumerate(paragraphs):
            node = f'{sid}-p{index}'
            model['blocks'].append({'block_id': node, 'source_node_id': node, 'section_id': sid,
                'page': page, 'block_type': 'Paragraph', 'text': paragraph,
                'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1, 'bbox': [0, 30, 80, 50]}]})
    context = n.structure_context({'chinese_abstract': 'WITNet综合风险得分分别为3.52和4.84。'}, model)
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        if packet.get('evidence_lookup') != 'entire_body':
            return {'claims': []}
        return {'claims': [
            {'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
             'metric': '综合风险得分', 'unit': '', 'comparison': 'absolute', 'condition': '', 'method': 'WITNet',
             'witness_id': packet['numeric_witnesses'][target['candidate_id']][0]['witness_id']}
            for target in packet['targets']
        ]}

    recovered, _ = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        call, None, counterpart_abstract=None, whole_body=True,
    )

    if earlier_chapter != 'other':
        assert recovered['declarations'] == []
        return
    assert {row['number'] for row in recovered['declarations']} == {'3.52', '4.84'}
    assert all(set(row['experiment_section_ids']) == {'rows', 'recap'} for row in recovered['mappings'])
    assert all({evidence['page'] for evidence in row['evidence']} == {15, 17} for row in recovered['mappings'])
    assert n.validate_structure(recovered, context, model)


@pytest.mark.parametrize('witness_section', ['validation', 'decoy'])
def test_locator_searches_late_body_text_at_different_values_after_omission(witness_section):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    section = {'parent_id': 'other', 'level': 2, 'block_ids': []}
    for sid, title, page in [('decoy', '4.2 对照实验', 11), ('validation', '4.3 现场验证', 15)]:
        model['sections'][sid] = {**section, 'section_id': sid, 'title': title,
                                  'heading_node_id': sid + '-title', 'page': page}
        model['blocks'].append({'block_id': sid + '-title', 'source_node_id': sid + '-title',
                                'section_id': sid, 'block_type': 'Heading', 'page': page,
                                'text': title})
    for sid, page, text in [
        ('decoy', 11, '另一套系统综合风险得分为3.52。'),
        ('validation', 15, 'WITNet系统现场测得综合风险得分为3.61。'),
    ]:
        model['blocks'].append({'block_id': sid + '-result', 'source_node_id': sid + '-result',
                                'section_id': sid, 'block_type': 'Paragraph', 'page': page,
                                'text': text, 'provenance': [{'kind': 'source', 'source_id': 'pdf',
                                    'page_index': page - 1, 'bbox': [0, 30, 80, 50]}]})
    context = n.structure_context({'chinese_abstract': 'WITNet系统的综合风险得分为3.52。'}, model)
    # The main locator's budgeted sample has no matching experimental passage.
    context['blocks'] = [block for block in context['blocks'] if block['block_type'] == 'Heading']
    aliases = {native: alias for alias, native in context['section_aliases'].items()}
    structure = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}
    packets = []
    selections = []

    def call(prompt, *, compact):
        assert compact
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        packets.append(packet)
        if packet.get('evidence_lookup') != 'entire_body':
            return {'claims': []}
        target = packet['targets'][0]
        candidates = packet['numeric_witnesses'][target['candidate_id']]
        actual = next(row for row in candidates if row['section_id'] == aliases['validation'])
        assert '3.61' in actual['excerpt']
        source = next(row for row in candidates if row['section_id'] == aliases[witness_section])
        selections.append(source['section_id'])
        return {'claims': [{'candidate_id': target['candidate_id'],
                            'contribution_span_id': target['abstract_span_id'],
                            'metric': '综合风险得分', 'unit': '', 'comparison': 'absolute',
                            'condition': '', 'method': 'WITNet', 'witness_id': source['witness_id'],
                            'chapter_id': aliases['other'],
                            'experiment_section_ids': [aliases['validation']]}]}

    recovered, actions = n._recover_uncovered_structure(
        structure, model, context, n._uncovered_structure_candidates([], context),
        call, None, counterpart_abstract=None, whole_body=True,
    )

    assert packets[-1]['evidence_lookup'] == 'entire_body'
    assert selections == [aliases[witness_section]]
    if witness_section == 'decoy':
        assert recovered['declarations'] == []
        assert actions == []
        return
    assert recovered['declarations'][0]['number'] == '3.52'
    assert recovered['mappings'][0]['experiment_section_ids'] == ['validation']
    assert recovered['mappings'][0]['evidence'][0]['page'] == 15
    assert n.validate_structure(recovered, context, model)
    assert any(row['kind'] == 'full_text_source_candidate' for row in actions)
