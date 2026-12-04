import pytest

import numeric_consistency as numeric


def body_block(block_id, section, page, text, *, native=True):
    return {
        'block_id': block_id, 'source_node_id': block_id,
        'section_id': section, 'block_type': 'Paragraph', 'page': page, 'text': text,
        'provenance': [{
            'kind': 'source' if native else 'inferred', 'source_id': 'pdf',
            'page_index': page - 1, 'bbox': [40, 80, 420, 110],
        }],
    }


def retrieve(declaration, witness, selected='comparison', *, witness_section='practice', native=True):
    sections = {
        sid: {'section_id': sid, 'parent_id': parent, 'title': title}
        for sid, parent, title in [
            ('chapter', None, '第四章 技术方案与效果评估'),
            ('comparison', 'chapter', '4.2 定量对比分析'),
            ('practice', 'chapter', '4.1 方案实践'),
            ('background', 'chapter', '4.3 相关工作'),
            ('other', None, '第五章 另一个项目'),
            ('other-result', 'other', '5.1 实验结果'),
        ]
    }
    model = {
        'sections': sections,
        'blocks': [
            body_block('related', 'comparison', 3, '方法 X 的评估涉及多组数据和对照样本。'),
            body_block('witness', witness_section, 8, witness, native=native),
        ],
        'tables': [],
    }
    target = {'id': 'd1', 'method': '方法 X', 'comparison': 'absolute', **declaration}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'chapter', 'experiment_section_ids': [selected]}
    candidates, _ = numeric.retrieve_candidates([target], [mapping], model)
    return target, candidates


@pytest.mark.parametrize(('declaration', 'prose'), [
    ({'number': '62.45', 'unit': '%', 'metric': '累计权重', 'text': '累计权重为 62.45%。'},
     '结果显示，前四项的累计权重为 0.6245，权重集中于稳健性指标。'),
    ({'number': .8125, 'unit': '', 'metric': 'Spearman 秩相关系数',
      'text': '两组的 Spearman 秩相关系数为 0.8125。'},
     '两组排序的 Spearman 秩相关系数\n为 0.8125，整体排序接近。'),
    ({'number': '75', 'unit': '%', 'metric': '自动处理响应比例',
      'text': '其中约 75% 由自动处理环节响应。'},
     '本研究记录了设备回传数据，其中约 75% 由自动处理环节响应。'),
])
def test_native_reported_measurement_is_citable_across_locator_scopes(declaration, prose):
    for selected in ['comparison', 'practice']:
        target, candidates = retrieve(declaration, prose, selected)
        witness = next(candidate for candidate in candidates if candidate['source_node_id'] == 'witness')
        assert witness['is_primary']
        output = {'results': [{
            'declaration_id': target['id'], 'status': 'consistent',
            'reason': '正文直接报告了目标数值。', 'suggestion': '',
            'evidence': [{'candidate_id': witness['candidate_id']}],
        }]}
        rows, errors = numeric.validated_results(
            numeric.resolve_citations(output, candidates), [target], candidates)
        assert not errors
        assert rows[0]['evidence'][0]['page'] == 8
        assert rows[0]['evidence'][0]['quote'] == prose


@pytest.mark.parametrize(('prose', 'options'), [
    ('相关工作表明累计权重为 0.6245。', {'witness_section': 'background'}),
    ('本研究累计权重为 0.6245。', {'witness_section': 'other-result'}),
    ('本研究累计权重为 0.6245。', {'native': False}),
    ('预计累计权重为 0.6245。', {}),
    ('前人研究的累计权重为 0.6245。', {}),
    ('本研究累计权重的误差为 0.6245。', {}),
    ('本研究累计权重为 0.6245 dB。', {}),
])
def test_direct_measurement_recall_rejects_unrelated_or_unsupported_readings(prose, options):
    target = {'number': '62.45', 'unit': '%', 'metric': '累计权重', 'text': '累计权重为 62.45%。'}
    _, candidates = retrieve(target, prose, **options)
    assert not any(candidate['source_node_id'] == 'witness' for candidate in candidates)



def test_direct_recall_preserves_a_distinct_reading_for_verification():
    target = {'number': '62.45', 'unit': '%', 'metric': '累计权重', 'text': '累计权重为62.45%。'}
    _, candidates = retrieve(target, '独立复测中，前四项累计权重为0.6012。')
    witness = next(candidate for candidate in candidates if candidate['source_node_id'] == 'witness')
    assert witness['is_primary']
    assert '0.6012' in witness['text']
    assert 'status' not in witness



def duration_case(witness, *, witness_section='practice', proof_native=True, status='consistent', dataset=''):
    target = {
        'number': '18', 'unit': 'min', 'metric': '维修工单平均处理时长', 'comparison': 'relative',
        'method': 'RMS', 'baseline': '原有模式', 'condition': 'RMS模式', 'dataset': dataset,
        'text': '观察期结束后，维修工单平均处理时长由45分钟缩短至18分钟。',
    }
    declaration, candidates = retrieve(target, witness, witness_section=witness_section, native=proof_native)
    shorthand = next(candidate for candidate in candidates if candidate['source_node_id'] == 'related')
    shorthand['text'] = '本次评估中，维修工单处理时长由45分钟变为18分钟。'
    output = {'results': [{
        'declaration_id': declaration['id'], 'status': status, 'reason': '引用同工况流程用时。',
        'suggestion': '', 'evidence': [{'candidate_id': shorthand['candidate_id']}],
    }]}
    rows, errors = numeric.validated_results(numeric.resolve_citations(output, candidates), [declaration], candidates)
    assert not errors
    return rows[0]


def test_average_duration_cites_the_native_pair_if_model_selects_shorthand():
    witness = '案例比较中，原有模式数据来自既有工单记录，RMS 模式来自试用记录，维修工单平均处理时长由45分钟缩短至18分钟。'
    result = duration_case(witness)
    assert [(e['page'], e['quote']) for e in result['evidence']][1:] == [(8, witness)]
    assert numeric.conservative_evidence_guard([result]) == []
    assert result['status'] == 'consistent'


@pytest.mark.parametrize(('witness', 'options'), [
    ('RMS模式与原有模式的对比中，维修工单平均处理时长由45分钟缩短至18分钟。', {}),
    ('重新统计时，标准模式比RMS模式维修工单平均处理时长由45分钟缩短至18分钟。', {}),
    ('原有模式与RMS模式预期试用值：维修工单平均处理时长由45分钟缩短至18分钟。', {}),
    ('原有模式与RMS模式对比时，单次维修工单处理时长由45分钟缩短至18分钟。', {}),
    ('原有模式与RMS模式对比时，维修工单平均处理时长由50分钟缩短至18分钟。', {}),
    ('原有模式与RMS模式对比时，维修工单平均处理时长由45秒缩短至18秒。', {}),
    ('原有模式与RMS模式对比时，A批次维修工单平均处理时长由45分钟缩短至18分钟。', {'dataset': 'B批次'}),
    ('原有模式与RMS模式对比时，维修工单平均处理时长由45分钟缩短至18分钟。', {'witness_section': 'other-result'}),
    ('原有模式与RMS模式对比时，维修工单平均处理时长由45分钟缩短至18分钟。', {'proof_native': False}),
])
def test_average_duration_never_borrows_unrelated_equal_values(witness, options):
    result = duration_case(witness, **options)
    assert [e['page'] for e in result['evidence']] == [3]
    numeric.conservative_evidence_guard([result])
    assert result['status'] == 'inconclusive'


@pytest.mark.parametrize('status', ['inconsistent', 'inconclusive'])
def test_average_duration_never_overrules_a_review_verdict(status):
    witness = '原有模式与RMS模式对比时，维修工单平均处理时长由45分钟缩短至18分钟。'
    result = duration_case(witness, status=status)
    assert [e['page'] for e in result['evidence']] == [3]
    assert result['status'] == status
