import json

import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def model_tasks(messages):
    return json.loads(messages[0]['content'].split('\n输入：\n', 1)[1])['tasks']


def answer(task, status, *evidence_ids):
    return {
        'declaration_id': task['declaration']['id'],
        'status': status,
        'reason': '核对原文中数据集和测量指标',
        'suggestion': '',
        'evidence': [{'candidate_id': value} for value in evidence_ids],
    }


@pytest.mark.parametrize('problem', ['bad_json_shape', 'timeout', 'invalid_evidence'])
def test_verifier_starts_fresh_after_an_unsuccessful_initial_call_or_repair(problem):
    ir, facts, structure = fixture()
    calls = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        calls.append(prompt)
        if len(calls) == 1:
            return structure, {}
        task, = model_tasks(messages) if '上次输出未通过' not in prompt else [None]
        if prompt.startswith('numeric_verifier_retry'):
            candidate = next(c for c in task['candidates'] if c['block_type'] == 'Paragraph')
            return {'results': [answer(task, 'inconsistent', candidate['candidate_id'])]}, {}
        if problem == 'timeout':
            raise TimeoutError('provider timed out')
        if problem == 'bad_json_shape':
            return [], {}
        return {'results': [{'declaration_id': 'd1', 'status': 'consistent',
                             'reason': '伪造引用', 'evidence': [{'candidate_id': 'fake'}]}]}, {}

    review = n.run_numeric(ir, facts, request)
    assert review['execution_status'] == 'completed'
    assert review['params']['coverage'] == {'expected': 1, 'returned_valid': 1, 'complete': True}
    assert review['params']['validation_errors'] == []
    assert any(item['severity'] == 'warning' for item in review['findings'])
    assert sum(call.startswith('numeric_verifier_retry') for call in calls) == 1


def test_whole_body_search_can_find_another_chapter_for_an_inconclusive_claim():
    ir, facts, structure = fixture()
    faraway = next(node for node in ir['nodes'] if node['id'] == 'op')
    faraway.update(text='在数据集A实测，融合模型准确率为92.5%。')
    faraway['provenance'][0]['node_text_end'] = len(faraway['text'])
    heading = next(node for node in ir['nodes'] if node['id'] == 'oh')
    heading.update(text='第四章 独立复现实验')
    heading['provenance'][0]['node_text_end'] = len(heading['text'])
    prompts = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        prompts.append(prompt)
        if len(prompts) == 1:
            return structure, {}
        task, = model_tasks(messages)
        direct = next((c for c in task['candidates'] if c['page'] == 10), None)
        if direct:
            assert direct['section_id'] == 'other'
            return {'results': [answer(task, 'consistent', direct['candidate_id'])]}, {}
        return {'results': [answer(task, 'inconclusive')]}, {}

    review = n.run_numeric(ir, facts, request)
    row, = review['params']['numeric_results']
    assert row['status'] == 'consistent' and row['evidence_page'] == 10
    assert len(prompts) == 3
    assert review['params']['coverage']['complete'] is True


def test_fulltext_recovery_keeps_a_valid_inconclusive_when_only_a_decoy_matches():
    ir, facts, structure = fixture()
    calls = []

    def request(messages, *, compact=False):
        calls.append(messages)
        if len(calls) == 1:
            return structure, {}
        task, = model_tasks(messages)
        assert all(c['page'] != 10 for c in task['candidates'])
        return {'results': [answer(task, 'inconclusive')]}, {}

    review = n.run_numeric(ir, facts, request)
    assert review['params']['numeric_results'][0]['status'] == 'inconclusive'
    assert review['params']['coverage']['complete'] is True
    assert len(calls) == 2


def test_batch_retries_failed_claim_only_and_keeps_the_original_warning():
    ir, facts, structure = fixture()
    structure['declarations'].append({**structure['declarations'][0], 'id': 'd2',
                                      'metric': '提升', 'text': '提升5.3个百分点',
                                      'number': 5.3, 'unit': '百分点'})
    structure['mappings'].append({**structure['mappings'][0], 'declaration_id': 'd2'})
    retried = []
    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        if '你是 structure_locator' in prompt:
            return structure, {}
        if '上次输出未通过' in prompt:
            return {'results': []}, {}
        tasks = model_tasks(messages)
        if prompt.startswith('numeric_verifier_retry'):
            retried.extend(task['declaration']['id'] for task in tasks)
            task, = tasks
            return {'results': [answer(task, 'inconclusive')]}, {}
        first = tasks[0]
        return {'results': [answer(first, 'inconsistent', first['candidates'][0]['candidate_id'])]}, {}

    review = n.run_numeric(ir, facts, request, verification_mode='batch')
    assert retried == ['d2']
    assert review['params']['coverage'] == {'expected': 2, 'returned_valid': 2, 'complete': True}
    assert [row['status'] for row in review['params']['numeric_results']] == ['inconsistent', 'inconclusive']
    assert [item['severity'] for item in review['findings']] == ['warning', 'info']


@pytest.mark.parametrize('recheck_status', ['consistent', 'inconclusive', 'inconsistent'])
def test_new_direct_measurement_can_recheck_a_warning_without_removing_a_real_conflict(recheck_status):
    ir, facts, structure = fixture()
    faraway = next(node for node in ir['nodes'] if node['id'] == 'op')
    faraway['text'] = '在数据集A实测，融合模型准确率为92.5%。'
    faraway['provenance'][0]['node_text_end'] = len(faraway['text'])
    heading = next(node for node in ir['nodes'] if node['id'] == 'oh')
    heading['text'] = '第四章 独立复现实验'
    heading['provenance'][0]['node_text_end'] = len(heading['text'])
    calls = []

    def request(messages, *, compact=False):
        prompt = messages[0]['content']
        calls.append(prompt)
        if len(calls) == 1:
            return structure, {}
        task, = model_tasks(messages)
        main = next(c for c in task['candidates'] if c['page'] == 8)
        if not prompt.startswith('numeric_verifier_retry'):
            return {'results': [answer(task, 'inconsistent', main['candidate_id'])]}, {}
        assert '只有新证据明确支持原声明' in prompt
        direct = next(c for c in task['candidates'] if c['page'] == 10)
        return {'results': [answer(task, recheck_status, direct['candidate_id'])]}, {}

    review = n.run_numeric(ir, facts, request)
    row, = review['params']['numeric_results']
    assert len(calls) == 3 and review['params']['coverage']['complete']
    if recheck_status == 'consistent':
        assert row['status'] == 'consistent' and row['evidence_page'] == 10
    else:
        assert row['status'] == 'inconsistent' and row['evidence_page'] == 8
        assert review['findings'][0]['severity'] == 'warning'


@pytest.mark.parametrize('source_unit,should_recall', [('mg/g', True), ('%', False)])
def test_exact_typed_measurement_can_recall_body_without_an_experimental_heading(source_unit, should_recall):
    from numeric_fulltext_recall import add_fulltext_candidates
    ir, _, structure = fixture()
    target = {**structure['declarations'][0], 'number': '0.61', 'metric': '饱和吸附量',
              'unit': 'mg/g', 'condition': 'A粒径'}
    source = n.source_model(ir)
    source['sections']['other']['title'] = '第四章 A粒径'
    body = next(block for block in source['blocks'] if block['source_node_id'] == 'op')
    body['text'] = f'饱和吸附量为0.61 {source_unit}。'
    recalled, matches = add_fulltext_candidates(target, [], source)
    assert (matches == 1) is should_recall
    assert bool(recalled) is should_recall
    if recalled:
        assert recalled[0]['page'] == 10
