import json

import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def recover_score(*, result='综合风险得分 S=3.52。', alternative='相关实验使用数值3.52作为编号。',
                  source_unit='', restricted_sections=('earlier', 'direct'), restricted_chapter='chapter-b',
                  extra_result=None, native=True):
    sections, pages, blocks = {}, {}, []
    source_sections = [
        ('chapter-a', 'earlier', 5, '4.2 校准实验', alternative + ' 识别准确率为92%。'),
        ('chapter-b', 'direct', 9, '5.1 实地验证', result),
    ]
    if extra_result:
        source_sections.append(('chapter-c', 'extra', 11, extra_result[0], extra_result[1]))
    for chapter, section, page, title, prose in source_sections:
        heading_id = 'heading-' + section
        line_id = 'line-' + section
        sections[chapter] = {'section_id': chapter, 'parent_id': None, 'level': 1,
                             'title': '第' + ('四' if page == 5 else '五') + '章 研究评估', 'page': page}
        sections[section] = {'section_id': section, 'parent_id': chapter, 'level': 2, 'title': title,
                             'page': page, 'heading_node_id': heading_id, 'heading_line_ids': [line_id]}
        pages[page] = {'lines': [{'id': line_id, 'text': title}]}
        for kind, node_id, text in (('Heading', heading_id, title), ('Paragraph', 'body-' + section, prose)):
            blocks.append({'block_id': node_id, 'source_node_id': node_id, 'section_id': section,
                           'page': page, 'block_type': kind, 'text': text,
                           'provenance': [{'kind': 'source', 'source_id': 'pdf', 'line_id': line_id,
                                           'bbox': [35, 130, 230, 155]}] if native else []})
    model = {'sections': sections, 'pages': pages, 'blocks': blocks, 'toc': [],
             'limitations': [], 'navigation': {'version': 'test-native'}}
    abstract = '项目综合风险得分为3.52' + source_unit + '。模型识别准确率为92%。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    initial = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}
    aliases = {sid: alias for alias, sid in context['section_aliases'].items()}

    def locator(prompt, *, compact):
        assert compact
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        restricted = 'allowed_experiment_section_ids' in packet
        claims = []
        for target in packet['targets']:
            is_score = target['value'] == '3.52'
            experiments = (restricted_sections if restricted else ('earlier', 'direct')) if is_score else ('earlier',)
            claims.append({'candidate_id': target['candidate_id'], 'contribution_span_id': target['abstract_span_id'],
                           'metric': '综合风险得分' if is_score else '识别准确率', 'unit': '分' if is_score else '%',
                           'comparison': 'absolute', 'condition': '',
                           'chapter_id': aliases[restricted_chapter if is_score and restricted else
                                                 'chapter-b' if is_score else 'chapter-a'],
                           'experiment_section_ids': [aliases[sid] for sid in experiments]})
        return {'claims': claims}

    covered, _ = n._recover_uncovered_structure(initial, model, context, n._uncovered_structure_candidates([], context),
                                                locator, None, counterpart_abstract=None)
    declared = {str(d['number']): (d, covered['mappings'][i]) for i, d in enumerate(covered['declarations'])}
    return declared, n._uncovered_structure_candidates(covered['declarations'], context)


@pytest.mark.parametrize('section_ids', [('earlier', 'direct'), ('direct',)])
def test_restricted_score_recovers_unique_chapter_and_uses_literal_source_unit(section_ids):
    declared, missing = recover_score(restricted_sections=section_ids)
    assert missing == []
    score, mapping = declared['3.52']
    assert score['unit'] == ''
    assert (mapping['chapter_id'], mapping['experiment_section_ids']) == ('chapter-b', ['direct'])
    assert declared['92'][0]['unit'] == '%'


def test_restricted_score_can_leave_the_wrong_chapter_for_the_unique_direct_measurement():
    declared, missing = recover_score(restricted_sections=('earlier',), restricted_chapter='chapter-a',
                                      extra_result=('6.1 主要结论', '综合风险得分为3.52。'))
    score, mapping = declared['3.52']
    assert not missing
    assert score['unit'] == ''
    assert (mapping['chapter_id'], mapping['experiment_section_ids']) == ('chapter-b', ['direct'])
    assert declared['92'][1]['experiment_section_ids'] == ['earlier']


@pytest.mark.parametrize('extra_result', [
    ('6.1 对照实验', '综合风险得分为3.52。'),
    ('6.1 主要结论', '综合风险得分为3.48。'),
])
def test_wrong_chapter_score_stays_unresolved_with_an_independent_or_conflicting_result(extra_result):
    declared, missing = recover_score(restricted_sections=('earlier',), restricted_chapter='chapter-a',
                                      extra_result=extra_result)
    assert set(declared) == {'92'}
    assert [x['value'] for x in missing] == ['3.52']


@pytest.mark.parametrize('options', [
    {'result': '其它风险指标 S=3.52。'},
    {'result': '综合风险得分 S=3.51。'},
    {'result': '预计综合风险得分 S=3.52。'},
    {'result': '在假设情形下综合风险得分为3.52。'},
    {'result': '非综合风险得分 S=3.52。'},
    {'alternative': '综合风险得分为3.43。'},
    {'native': False},
    {'source_unit': 'ms'},
])
def test_restricted_score_does_not_guess_the_witness_or_remove_a_literal_unit(options):
    declared, missing = recover_score(**options)
    assert [x['value'] for x in missing] == ['3.52']
    assert set(declared) == {'92'}


def test_restricted_score_keeps_a_literal_explicit_score_unit():
    declared, missing = recover_score(source_unit='分', result='综合风险得分 S=3.52分。',
                                      restricted_sections=('direct',))
    assert missing == []
    assert declared['3.52'][0]['unit'] == '分'


@pytest.mark.parametrize(('text', 'valid_retry', 'calls', 'remaining', 'decoys'), [
    ('在钢基底实测两组接触角滞后分别为约50°和40°。', True, 2, [], False),
    ('在钢基底实测两组接触角滞后分别为约50°和40°。', False, 2, ['40'], False),
    ('材料在40 °C储存，钢基底测得50°。', True, 1, ['40'], False),
    ('实测50°和40°。', True, 2, [], True),
])
def test_omitted_angle_only_gets_one_restricted_retry_when_the_native_unit_matches(text, valid_retry, calls, remaining, decoys):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['blocks'].append({'block_id': 'measurement', 'source_node_id': 'measurement',
                            'section_id': 'exp', 'page': 8, 'block_type': 'Paragraph', 'text': text,
                            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'bbox': [35, 130, 230, 155]}]})
    if decoys:
        for index in range(4):
            sid = 'temperature-' + str(index)
            model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'level': 2, 'page': 8,
                                      'heading_node_id': sid, 'title': f'3.{index + 3} 温度验证'}
            model['blocks'].append({'block_id': sid, 'source_node_id': sid, 'section_id': sid,
                                    'page': 8, 'block_type': 'Paragraph',
                                    'text': '两组钢基底接触角滞后分别在40 °C的环境中试验。',
                                    'provenance': [{'kind': 'source', 'source_id': 'pdf', 'bbox': [35, 130, 230, 155]}]})
    context = n.structure_context({'chinese_abstract': '两组钢基底接触角滞后分别为50°和40°。'}, model)
    aliases = {sid: alias for alias, sid in context['section_aliases'].items()}
    initial = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': key, 'passed': True, 'reason': '源文可核验', 'suggestion': ''} for key in sorted(n.CONDITIONS)]}
    packets = []

    def locator(prompt, *, compact):
        assert compact
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        packets.append(packet)
        restricted = 'allowed_experiment_section_ids' in packet
        return {'claims': [{'candidate_id': t['candidate_id'], 'contribution_span_id': t['abstract_span_id'],
                            'metric': '接触角滞后' if not restricted or valid_retry else '', 'unit': '°',
                            'comparison': 'absolute', 'condition': '', 'chapter_id': aliases['ch'],
                            'experiment_section_ids': [aliases['exp']]}
                           for t in packet['targets'] if restricted or t['value'] == '50']}

    covered, _ = n._recover_uncovered_structure(initial, model, context, n._uncovered_structure_candidates([], context),
                                                locator, None, counterpart_abstract=None)
    assert len(packets) == calls
    if calls == 2:
        assert [t['value'] for t in packets[-1]['targets']] == ['40']
        target_id = packets[-1]['targets'][0]['candidate_id']
        assert any('40°' in item['excerpt'] for item in packets[-1]['numeric_witnesses'][target_id])
        if decoys:
            assert all('40 °C' in item['excerpt'] for item in packets[0]['numeric_witnesses'][target_id])
    assert [x['value'] for x in n._uncovered_structure_candidates(covered['declarations'], context)] == remaining
