import json
import sys
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from abstract_counterpart_fixture import conflict_answer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import run_bilingual_semantic_lint as lint


def paper(size, *, conflict_id=None):
    chinese = [f'中文事实{i}。' for i in range(1, size + 1)]
    english = [f'English fact {i}.' for i in range(1, size + 1)]
    if conflict_id is not None:
        chinese[conflict_id - 1] = f'传感器{conflict_id}已启用。'
        english[conflict_id - 1] = f'English fact {conflict_id} states that sensor {conflict_id} is disabled.'
    facts = dict(chinese_abstract=''.join(chinese), english_abstract=' '.join(english))
    alignment = {
        direction: [dict(source_id=i, target_ids=[i], status=status) for i in range(1, size + 1)]
        for direction, status in [('from_chinese', 'partial'), ('from_english', 'matched')]
    }
    return facts, alignment


def review(job, relation='covered'):
    targets = dict(zip(job['target_ids'], job['target_sentences']))
    return dict(candidate_id=job['candidate_id'], verdict='equivalent', target_ids=[job['source_id']],
                fact_checks=[dict(source_quote=job['source_sentence'], relation=relation,
                                  target_quote=targets[job['source_id']])])


def sensor_conflict(messages, options, facts, sensor_id):
    targets = lint._abstract_sentences(facts['english_abstract'])
    return conflict_answer(messages, options, source=f'传感器{sensor_id}已启用。',
                           targets=targets, target_id=sensor_id,
                           reason=f'中文称传感器{sensor_id}已启用，英文原句“{targets[sensor_id - 1]}”称其已禁用。')


def broken_json():
    error = ValueError('DeepSeek response must be a JSON object')
    error.known_model_usage = dict(input_tokens=7, output_tokens=11)
    return error


def test_invalid_initial_json_recovers_alignment_and_keeps_usage(monkeypatch):
    facts, alignment = paper(1)
    alignment['from_chinese'][0]['status'] = 'matched'
    calls = []

    def model(messages, *, alignment_counts=None):
        calls.append(messages)
        if len(calls) == 1:
            raise broken_json()
        return alignment, dict(input_tokens=2, output_tokens=3)

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert result['outcome'] == 'passed'
    assert len(calls) == 2 and calls[1] != calls[0]
    assert result['model_usage'] == dict(input_tokens=9, output_tokens=14)


@pytest.mark.parametrize('invalid', ['json', 'schema', 'verdict', 'evidence'])
def test_failed_batch_and_single_recover_without_repeating_completed_jobs(monkeypatch, invalid):
    facts, alignment = paper(8)
    batches, singles = [], []
    first_prompt = None

    def model(messages, *, alignment_counts=None):
        nonlocal first_prompt
        prompt = messages[0]['content']
        usage = dict(input_tokens=2, output_tokens=3)
        if '候选：\n' not in prompt:
            return alignment, usage
        jobs = json.loads(prompt.split('\n候选：\n')[-1])
        ids = [j['source_id'] for j in jobs]
        if len(jobs) > 1:
            batches.append(ids)
            if ids[0] == 1:
                return {'reviews': [review(j) for j in jobs]}, usage
            if invalid == 'json':
                raise broken_json()
            if invalid == 'schema':
                return {'reviews': 'invalid'}, usage
            invalid_row = review(jobs[1])
            if invalid == 'verdict':
                invalid_row['verdict'] = ['invented']
            else:
                invalid_row['fact_checks'][0]['source_quote'] = '源摘要没有这句话'
            return {'reviews': [review(jobs[0]), invalid_row]}, usage
        singles.append(ids[0])
        if ids == [8] and first_prompt is None:
            first_prompt = messages
            return {'verdict': 'invalid'}, usage
        if ids == [8]:
            assert messages != first_prompt
        return review(jobs[0]), usage

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert result['outcome'] == 'passed'
    assert not result['params']['validation_incomplete']
    assert batches == [[1, 2, 3, 4, 5, 6], [7, 8]]
    assert singles == ([7, 8, 8] if invalid in ('json', 'schema') else [8, 8])
    requests = 3 + len(singles)
    assert result['model_usage'] == dict(input_tokens=2 * requests + (5 if invalid == 'json' else 0),
                                         output_tokens=3 * requests + (8 if invalid == 'json' else 0))


@pytest.mark.parametrize('verified_conflict', [True, False])
def test_unrecoverable_candidate_keeps_siblings_and_later_batches(monkeypatch, verified_conflict):
    facts, alignment = paper(8, conflict_id=8 if verified_conflict else None)
    singles = []

    def model(messages, *, alignment_counts=None, **options):
        prompt = messages[0]['content']
        if options:
            assert verified_conflict
            return sensor_conflict(messages, options, facts, 8), dict(input_tokens=2, output_tokens=3)
        if '候选：\n' not in prompt:
            return alignment, {}
        jobs = json.loads(prompt.split('\n候选：\n')[-1])
        if len(jobs) > 1:
            return {'reviews': [review(j, 'contradiction' if verified_conflict and j['source_id'] == 8 else 'covered')
                                for j in jobs if j['source_id'] != 3]}, {}
        singles.append(jobs[0]['source_id'])
        raise broken_json()

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert singles == [3, 3]
    assert result['model_usage'] == (dict(input_tokens=16, output_tokens=25) if verified_conflict
                                     else dict(input_tokens=14, output_tokens=22))
    assert result['outcome'] == ('issues_found' if verified_conflict else 'inconclusive')
    assert bool(result['findings']) == verified_conflict
    if verified_conflict:
        assert 'English fact 8' in result['findings'][0]['message']
    assert result['params']['validation_incomplete']
    assert result['params']['review_recovery']['failed_candidate_ids'] == ['from_chinese:3']
    assert len(result['params']['candidate_reviews']) == 8


def test_evidence_request_cancellation_propagates(monkeypatch):
    facts, alignment = paper(1)
    calls = []

    def model(messages, *, alignment_counts=None):
        calls.append(messages)
        if len(calls) == 1:
            return alignment, {}
        if len(calls) == 2:
            job = json.loads(messages[0]['content'].split('\n候选：\n')[-1])[0]
            row = review(job, 'missing')
            row['fact_checks'][0]['target_quote'] = ''
            return {'reviews': [row]}, {}
        raise CancelledError('detection cancelled')

    monkeypatch.setattr(lint, 'request_json', model)
    with pytest.raises(CancelledError):
        lint._run_aligned_abstract({}, facts)
    assert len(calls) == 3


@pytest.mark.parametrize('failure', ['omitted', 'duplicate', 'json'])
def test_evidence_recovery_only_requests_unverified_fact_ids(monkeypatch, failure):
    facts, alignment = paper(2)
    requested = []

    def model(messages, *, alignment_counts=None):
        prompt = messages[0]['content']
        if '\n候选：\n' in prompt:
            jobs = json.loads(prompt.split('\n候选：\n')[-1])
            rows = [review(j, 'missing') for j in jobs]
            for row in rows:
                row['fact_checks'][0]['target_quote'] = ''
            return {'reviews': rows}, {}
        if not prompt.startswith(('重新核实', '目标侧闭集复核')):
            return alignment, {}
        jobs = json.loads(prompt.split('\n')[-1])['jobs']
        requested.append([j['fact_id'] for j in jobs])
        if len(requested) == 1:
            if failure == 'json':
                raise broken_json()
            first = dict(fact_id=jobs[0]['fact_id'], relation='covered', target_key='T1')
            second = dict(fact_id=jobs[1]['fact_id'], relation='covered', target_key='T2')
            return {'repairs': [first] if failure == 'omitted' else [first, second, second]}, {}
        return {'choices': [dict(fact_id=j['fact_id'], relation='covered',
                                 choice='T1' if '中文事实1' in j['source_quote'] else 'T2') for j in jobs]}, {}

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert result['outcome'] == 'passed'
    both = ['from_chinese:1:fact:1', 'from_chinese:2:fact:1']
    assert requested == [both, both if failure == 'json' else [both[1]]]
    assert result['params']['fact_evidence_recovery']['status'] == 'completed'


@pytest.mark.parametrize('error_type, attempts', [(ConnectionError, 3), (TimeoutError, 1)])
def test_exhausted_transport_keeps_valid_review_batches(monkeypatch, error_type, attempts):
    facts, alignment = paper(8, conflict_id=1)
    batches = []

    def model(messages, *, alignment_counts=None, **options):
        text = messages[0]['content']
        if options:
            return sensor_conflict(messages, options, facts, 1), dict(input_tokens=1, output_tokens=2)
        if '\n候选：\n' not in text:
            return alignment, dict(input_tokens=1, output_tokens=2)
        jobs = json.loads(text.split('\n候选：\n')[-1])
        batches.append([j['source_id'] for j in jobs])
        if jobs[0]['source_id'] == 7:
            error = error_type('provider busy')
            error.known_model_usage = dict(input_tokens=3, output_tokens=4)
            raise error
        return {'reviews': [review(j, 'contradiction' if j['source_id'] == 1 else 'covered') for j in jobs]}, {}

    monkeypatch.setattr(lint, 'request_json', model)
    monkeypatch.setattr('semantic_recovery.time.sleep', lambda _: None)
    result = lint._run_aligned_abstract({}, facts)
    assert result['outcome'] == 'issues_found' and result['params']['validation_incomplete']
    assert 'English fact 1' in result['findings'][0]['message']
    assert result['model_usage'] == dict(input_tokens=2 + 3 * attempts, output_tokens=4 + 4 * attempts)
    assert batches == [[1, 2, 3, 4, 5, 6]] + [[7, 8]] * attempts


def test_invalid_provider_configuration_does_not_trigger_alignment_repair(monkeypatch):
    facts, _ = paper(1)
    calls = []

    def model(messages, *, alignment_counts=None):
        calls.append(messages)
        raise ValueError('校外模型配置不可用')

    monkeypatch.setattr(lint, 'request_json', model)
    with pytest.raises(ValueError, match='校外模型配置不可用'):
        lint._run_aligned_abstract({}, facts)
    assert len(calls) == 1


@pytest.mark.parametrize('relation, outcome', [
    ('covered', 'passed'), ('uncertain', 'inconclusive'), ('unsupported_omission', 'inconclusive')
])
def test_bad_target_quote_in_regular_batch_rechecks_only_that_fact(monkeypatch, relation, outcome):
    facts, alignment = paper(2)
    requested = []

    def model(messages, *, alignment_counts=None):
        prompt = messages[0]['content']
        if '\n候选：\n' in prompt:
            jobs = json.loads(prompt.split('\n候选：\n')[-1])
            first, second = [review(j) for j in jobs]
            second['fact_checks'][0]['target_quote'] = 'An unsupported paraphrase.'
            return {'reviews': [first, second]}, {}
        if not prompt.startswith(('重新核实', '目标侧闭集复核')):
            return alignment, {}
        jobs = json.loads(prompt.split('\n')[-1])['jobs']
        if prompt.startswith('目标侧闭集复核'):
            return {'choices': [dict(fact_id=j['fact_id'], choice='NOT_STATED') for j in jobs]}, {}
        requested.extend(j['fact_id'] for j in jobs)
        return {'repairs': [dict(fact_id=j['fact_id'], relation=relation,
                                 target_key='T2' if relation == 'covered' else None) for j in jobs]}, {}

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert requested == ['from_chinese:2:fact:1']
    assert result['outcome'] == outcome


@pytest.mark.parametrize('repair_mode', ['full_alignment', 'grounded_target_selection'])
def test_only_full_alignment_requests_receive_both_sentence_counts(monkeypatch, repair_mode):
    facts = dict(chinese_abstract='验证甲。验证乙。', english_abstract='We verify both.')
    valid = dict(from_chinese=[dict(source_id=1, target_ids=[1], status='partial'),
                               dict(source_id=2, target_ids=[1], status='matched')],
                 from_english=[dict(source_id=1, target_ids=[1, 2], status='matched')])
    options = []

    def model(messages, **kwargs):
        options.append(kwargs)
        if len(options) == 1:
            if repair_mode == 'full_alignment':
                return {'from_chinese': [], 'from_english': []}, {}
            return {**valid, 'from_chinese': [{**valid['from_chinese'][0], 'target_ids': [2]},
                                              valid['from_chinese'][1]]}, {}
        if len(options) == 2:
            return valid, {}
        jobs = json.loads(messages[0]['content'].split('\n候选：\n')[-1])
        assert [j['candidate_id'] for j in jobs] == ['from_chinese:1']
        return {'reviews': [dict(candidate_id='from_chinese:1', verdict='equivalent',
                                 fact_checks=[dict(source_quote='验证甲', relation='covered',
                                                   target_quote='We verify both.')])]}, {}

    monkeypatch.setattr(lint, 'request_json', model)
    run = lint._run_aligned_abstract({}, facts)
    assert run['outcome'] == 'passed'
    counts = {'alignment_counts': (2, 1)}
    assert options == [counts, counts if repair_mode == 'full_alignment' else {}, {}]


@pytest.mark.parametrize('persistent_reversal', [False, True])
def test_directional_quote_recovery_only_provides_one_actual_source(monkeypatch, persistent_reversal):
    zh = '本文构建可重用的监测系统。'
    en = 'We build a reusable monitoring system.'
    other_en = 'The experimental corpus contains several types of telemetry.'
    facts = dict(chinese_abstract=zh, english_abstract=' '.join([en, other_en]))
    alignment = dict(from_chinese=[dict(source_id=1, target_ids=[1, 2], status='matched')],
                     from_english=[dict(source_id=1, target_ids=[1], status='partial'),
                                   dict(source_id=2, target_ids=[1], status='matched')])
    reversed_review = dict(candidate_id='from_english:1', verdict='equivalent', target_ids=[1],
                           fact_checks=[dict(source_quote=zh, relation='covered', target_quote=en)])
    calls = []

    def model(messages, **options):
        text = messages[0]['content']
        calls.append(text)
        if options.get('alignment_counts'):
            return alignment, {}
        if len(calls) == 2:
            return {'reviews': [reversed_review]}, {}
        candidate, = json.loads(text.split('\n候选：\n')[-1])
        if persistent_reversal or other_en in text or candidate.get('source_language') != 'english':
            return reversed_review, {}
        assert candidate['target_language'] == 'chinese'
        assert candidate['source_sentence'] == en
        assert candidate['target_sentences'] == [zh]
        return dict(verdict='equivalent', fact_checks=[
            dict(source_quote=en, relation='covered', target_quote=zh)]), {}

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert result['findings'] == []
    assert result['outcome'] == ('inconclusive' if persistent_reversal else 'passed')
    assert result['params']['validation_incomplete'] is persistent_reversal
    audit = result['params']['review_recovery']
    assert audit['failed_candidate_ids'] == (['from_english:1'] if persistent_reversal else [])
    assert audit['recovered_candidate_ids'] == ([] if persistent_reversal else ['from_english:1'])


@pytest.mark.parametrize('case', ['covered', 'contradiction', 'missing', 'unresolved'])
def test_mixed_fact_row_rechecks_owned_source_and_preserves_valid_siblings(monkeypatch, case):
    zh = '装置保留签名快照，并使用温度标尺完成校准。'
    neighbor = '附录说明样本尺寸。'
    en = {
        'covered': 'The device preserves signed snapshots and calibrates with a temperature scale.',
        'contradiction': 'The device preserves signed snapshots and calibrates without a temperature scale.',
        'missing': 'The device preserves signed snapshots and communicates over a local network.',
        'unresolved': 'The device preserves signed snapshots and calibrates with a temperature scale.',
    }[case]
    facts = dict(chinese_abstract=zh + neighbor, english_abstract=en)
    alignment = dict(from_chinese=[dict(source_id=1, status='partial', target_ids=[1]),
                                   dict(source_id=2, status='matched', target_ids=[1])],
                     from_english=[dict(source_id=1, status='matched', target_ids=[1, 2])])
    covered = dict(source_quote='装置保留签名快照', relation='covered',
                   target_quote='The device preserves signed snapshots')
    misplaced = dict(source_quote=neighbor, relation='covered', target_quote=en)
    calibration = '使用温度标尺完成校准'
    checks = [covered, misplaced]
    if case in {'contradiction', 'missing'}:
        checks.insert(1, dict(source_quote=calibration, relation=case,
                              target_quote=en if case == 'contradiction' else ''))
    rows = {'reviews': [dict(candidate_id='from_chinese:1', verdict='partial_omission',
                            missing_in='english', target_ids=[1], fact_checks=checks,
                            reason='待复核校准条件。')]}
    scopes = []

    def model(messages, **options):
        prompt = messages[0]['content']
        if 'alignment_counts' in options:
            return alignment, {}
        if 'response_contract' in options:
            assert case == 'contradiction'
            return conflict_answer(messages, options, source=zh, targets=[en], target_id=1,
                                   source_quote=calibration,
                                   reason='中文说使用温度标尺，英文说未使用温度标尺。'), {}
        if prompt.startswith('重新核实以下源事实'):
            assert case == 'missing'
            jobs = json.loads(prompt.split('\n')[-1])['jobs']
            return {'repairs': [dict(fact_id=j['fact_id'], relation='missing', target_key=None,
                                     closest_target_key='T1', missing_source_quote=calibration,
                                     reason='译文未说明使用温度标尺。') for j in jobs]}, {}
        if '本请求只核验下面这一条实际源句' not in prompt:
            return rows, {}
        task, = json.loads(prompt.split('\n候选：\n')[-1])
        scopes.append(task)
        assert task['candidate_id'] == 'from_chinese:1'
        assert task['source_sentence'] == zh and neighbor not in prompt
        assert task['target_sentences'] == [en]
        if case == 'unresolved':
            return dict(verdict='uncertain', fact_checks=[misplaced]), {}
        fresh = [{**covered, 'source_quote': '装置保留签名快照，'}]
        if case == 'covered':
            fresh.append(dict(source_quote=calibration, relation='covered',
                              target_quote='calibrates with a temperature scale'))
        return dict(verdict='equivalent', fact_checks=fresh), {}

    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, facts)
    assert len(scopes) == (2 if case == 'unresolved' else 1)
    assert result['outcome'] == {'covered': 'passed', 'unresolved': 'inconclusive'}.get(case, 'issues_found')
    assert result['params']['validation_incomplete'] is (case == 'unresolved')
    review = result['params']['candidate_reviews'][0]
    assert sum(c['source_quote'].startswith('装置保留签名快照') for c in review['fact_checks']) == 1
    if case in ('missing', 'contradiction'):
        assert len(result['findings']) == 1
        assert '温度标尺' in result['findings'][0]['message']
        assert any(c['source_quote'] == calibration and c['relation'] == case for c in review['fact_checks'])


@pytest.mark.parametrize('case', ['all-covered', 'narrowed-covered', 'narrowed-missing', 'literal-missing-subset'])
def test_an_omission_cannot_cover_already_verified_literal_intervals(monkeypatch, case):
    english = 'The monitor checks transaction signatures, and retains records for seven years.'
    chinese = ('监测器核验交易签名，并将记录保存七年。' if case in ('all-covered', 'narrowed-covered')
               else '监测器核验交易签名，并留存记录。')
    source_id = 'from_english:1'
    reverse_id = 'from_chinese:1'
    candidates = [
        dict(candidate_id=source_id, direction='from_english', source_id=1, source_sentence=english),
        dict(candidate_id=reverse_id, direction='from_chinese', source_id=1, source_sentence=chinese),
    ]
    reviews = [
        dict(candidate_id=source_id, verdict='equivalent', fact_checks=[
            dict(source_quote=english, relation='covered', target_quote='译文里没有这一处逐字改写')]),
        dict(candidate_id=reverse_id, verdict='equivalent', fact_checks=[
            dict(source_quote=chinese if case == 'all-covered' else '监测器核验交易签名',
                 relation='covered', target_quote=english if case == 'all-covered'
                 else 'The monitor checks transaction signatures')]),
    ]
    calls = []

    def model(messages, **_):
        prompt = messages[0]['content']
        payload = json.loads(prompt.split('\n')[-1])
        row, = payload['jobs']
        calls.append(row['source_quote'])
        if prompt.startswith('重新核实'):
            return {'repairs': [dict(fact_id=row['fact_id'], relation='missing', target_key=None,
                missing_source_quote='for seven years' if case == 'literal-missing-subset' else english,
                closest_target_key='T1', reason='待确认留存时间。')]}, {}
        assert prompt.startswith('目标侧闭集复核')
        assert 'checks transaction signatures' not in row['source_quote']
        assert 'for seven years' in row['source_quote']
        assert row['source_sentence'] == english
        return {'choices': [dict(fact_id=row['fact_id'],
            choice='NOT_STATED' if case == 'narrowed-missing' else 'T1',
            relation='missing' if case == 'narrowed-missing' else 'covered',
            missing_source_quote='for seven years' if case == 'narrowed-missing' else None,
            reason='核查了译文是否表达具体留存时间。')]}, {}

    monkeypatch.setattr(lint, 'request_json', model)
    result, audit = lint._recover_abstract_target_evidence(
        reviews, candidates, [chinese], [english], {source_id, reverse_id}, {})
    assert audit['status'] == 'completed'
    check, = result[0]['fact_checks']
    if case in ('narrowed-missing', 'literal-missing-subset'):
        assert check == dict(source_quote='for seven years', relation='missing', target_quote='')
    else:
        assert check['relation'] == 'covered' and check['target_quote'] == chinese
    assert len(calls) == (2 if case.startswith('narrowed-') else 1)
