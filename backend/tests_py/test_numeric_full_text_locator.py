import json

import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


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
