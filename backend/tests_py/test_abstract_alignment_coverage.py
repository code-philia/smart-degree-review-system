from pathlib import Path
import json
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import run_bilingual_semantic_lint as lint


def matched(source, target):
    return dict(source_id=source, target_ids=[target], status='matched')


def test_displaced_bidirectional_matches_require_semantic_review():
    zh, en = ['提出约束。', '启动间隔增大。', '构建硬件。'], ['A constraint.', 'The hardware.', 'A method.']
    alignment = dict(from_chinese=[matched(1, 1), matched(2, 2), matched(3, 3)],
                     from_english=[matched(1, 1), matched(2, 3), matched(3, 1)])
    rows = lint._alignment_candidates(alignment, zh, en)
    assert any(r['candidate_id'] == 'from_chinese:2' for r in rows)


@pytest.mark.parametrize('translated', [False, True])
def test_matched_qualified_effect_is_reviewed_even_when_ids_agree(monkeypatch, translated):
    source = '执行约束可能增大流水线启动间隔并限制算子并行度。'
    target = ('Execution constraints may lengthen the time between successive pipeline starts and limit operator parallelism.'
              if translated else 'Execution constraints limit operator parallelism.')
    alignment = dict(from_chinese=[matched(1, 1)], from_english=[matched(1, 1)])
    calls = []
    def model(messages):
        calls.append(messages)
        if len(calls) == 1:
            return alignment, {}
        if len(calls) == 3:
            packet=json.loads(messages[0]['content'].split('\n')[-1])
            jobs=packet['jobs']
            assert [j['source_quote'] for j in jobs]==['可能增大流水线启动间隔']
            return {'repairs':[dict(fact_id=jobs[0]['fact_id'],relation='missing',target_key=None,
                                    missing_source_quote=jobs[0]['source_quote'],
                                    closest_target_key=next(iter(packet['target_sentences']['from_chinese'])),
                                    reason='仅提到算子并行度。')]},{}
        jobs = json.loads(messages[0]['content'].split('\n候选：\n')[-1])
        reviews = []
        for job in jobs:
            zh = job['direction'] == 'from_chinese'
            evidence = [
                dict(source_quote=job['focus_facts'][0], relation='covered' if translated else 'missing',
                     target_quote=(target.split(' and ')[0] if zh else '可能增大流水线启动间隔') if translated else ''),
                dict(source_quote=job['focus_facts'][1], relation='covered',
                     target_quote='limit operator parallelism' if zh else '限制算子并行度'),
            ]
            reviews.append(dict(candidate_id=job['candidate_id'], verdict='equivalent',
                                reason='逐项检查实际对应关系。', target_ids=[1], fact_checks=evidence))
        return {'reviews': reviews}, {}
    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=source, english_abstract=target))
    assert len(calls) == (2 if translated else 3)
    assert result['outcome'] == ('passed' if translated else 'issues_found')
    if not translated:
        assert '启动间隔' in result['findings'][0]['message']


@pytest.mark.parametrize('source,expected', [
    ('A qual-\nity factor affects results.', 'passed'),
    ('A qual-ity factor affects results.', 'inconclusive'),
])
def test_recovered_source_quote_allows_only_documented_wrap(monkeypatch, source, expected):
    bad = dict(from_english=[matched(1, 9)], from_chinese=[matched(1, 1)])
    review = dict(candidate_id='from_english:1', verdict='equivalent', target_ids=[1],
                  fact_checks=[dict(source_quote='quality factor', relation='covered', target_quote='质量因素')],
                  reason='同一质量因素。')
    replies = iter([bad, bad, {'reviews': [review]}])
    monkeypatch.setattr(lint, 'request_json', lambda _: (next(replies), {}))
    result = lint._run_aligned_abstract({}, dict(english_abstract=source, chinese_abstract='质量因素影响结果。'))
    assert result['outcome'] == expected
    assert result['params']['validation_incomplete'] == (expected == 'inconclusive')


@pytest.mark.parametrize('direction', ['from_chinese', 'from_english'])
@pytest.mark.parametrize('original,expected', [('qual-\nity', 'passed'), ('qual-ity', 'inconclusive')])
def test_ordinary_review_checks_original_line_boundaries_on_both_sides(monkeypatch, direction, original, expected):
    zh = '质量因素影响结果。'
    en = f'A {original} factor affects results.'
    alignment = dict(from_chinese=[matched(1, 1)], from_english=[matched(1, 1)])
    alignment[direction][0]['status'] = 'partial'
    source, target = ('质量因素', 'quality factor') if direction == 'from_chinese' else ('quality factor', '质量因素')
    review = dict(candidate_id=direction + ':1', verdict='equivalent', target_ids=[1], reason='同义翻译。',
                  fact_checks=[dict(source_quote=source, relation='covered', target_quote=target)])
    replies = iter([alignment, {'reviews': [review]}])
    monkeypatch.setattr(lint, 'request_json', lambda _: (next(replies), {}))
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=zh, english_abstract=en))
    assert result['outcome'] == expected


def test_recovered_target_wrap_grounded_without_additional_request(monkeypatch):
    bad = dict(from_chinese=[matched(1, 9)], from_english=[matched(1, 1)])
    review = dict(candidate_id='from_chinese:1', verdict='equivalent', target_ids=[1],
                  fact_checks=[dict(source_quote='质量因素', relation='covered', target_quote='quality factor')])
    replies = iter([bad, bad, {'reviews': [review]}])
    calls = []
    def model(messages):
        calls.append(messages)
        return next(replies), {}
    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, dict(english_abstract='A qual-\nity factor affects results.',
                                                chinese_abstract='质量因素影响结果。'))
    assert result['outcome'] == 'passed'
    assert len(calls) == 3
    assert 'fact_evidence_recovery' not in result['params']


def test_long_abstract_review_batches_retain_all_candidates_and_usage(monkeypatch):
    zh = [f'试验{i}得到验证。' for i in range(1, 9)]
    en = [f'Trial {i} was validated.' for i in range(1, 9)]
    alignment = dict(from_chinese=[dict(matched(i, i), status='partial') for i in range(1, 9)],
                     from_english=[matched(i, i) for i in range(1, 9)])
    submitted = []
    def model(messages):
        if not submitted:
            submitted.append([])
            return alignment, dict(input_tokens=2, output_tokens=1)
        batch = json.loads(messages[0]['content'].split('\n候选：\n')[-1])
        submitted.append([row['candidate_id'] for row in batch])
        reviews = [dict(candidate_id=row['candidate_id'], verdict='equivalent',
                        target_ids=row['target_ids'], fact_checks=[dict(source_quote=row['source_sentence'],
                        relation='covered', target_quote=row['target_sentences'][0])]) for row in batch]
        return {'reviews': reviews}, dict(input_tokens=2, output_tokens=1)
    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=''.join(zh), english_abstract=' '.join(en)))
    assert [len(rows) for rows in submitted] == [0, 6, 2]
    assert len(result['params']['candidate_reviews']) == 8
    assert result['outcome'] == 'passed'
    assert result['model_usage'] == dict(input_tokens=6, output_tokens=3)


@pytest.mark.parametrize('reply, expected', [('missing', 'issues_found'), ('uncertain', 'inconclusive'), ('duplicate', 'inconclusive')])
def test_unchecked_effect_gets_one_source_bound_review(monkeypatch, reply, expected):
    source = '执行约束可能增大流水线启动间隔并限制算子并行度。'
    target = 'Execution constraints limit operator parallelism.'
    alignment = dict(from_chinese=[matched(1, 1)], from_english=[matched(1, 1)])
    covered = dict(source_quote='限制算子并行度', relation='covered', target_quote='limit operator parallelism')
    first = dict(candidate_id='from_chinese:1', verdict='equivalent', target_ids=[1], fact_checks=[covered])
    calls = []
    def model(messages):
        calls.append(messages)
        if len(calls) == 1:
            return alignment, {}
        if len(calls) == 2:
            return {'reviews': [first]}, {}
        jobs = json.loads(messages[0]['content'].split('\n')[-1])['jobs']
        assert [j['source_quote'] for j in jobs] == ['可能增大流水线启动间隔']
        answer = dict(fact_id=jobs[0]['fact_id'], relation=reply if reply != 'duplicate' else 'missing', target_key=None)
        if answer['relation']=='missing':
            answer.update(missing_source_quote=jobs[0]['source_quote'],
                          closest_target_key=lint._alignment_sentence_keys([target],'en')[0],reason='仅提到并行度。')
        return {'repairs': [answer, answer] if reply == 'duplicate' else [answer]}, {}
    monkeypatch.setattr(lint, 'request_json', model)
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=source, english_abstract=target))
    assert len(calls) == 3
    assert result['outcome'] == expected
    assert result['params']['raw_candidate_reviews'][0]['fact_checks'] == [covered]
    assert result['params']['candidate_reviews'][0]['fact_checks'][0] == covered
    if reply == 'missing':
        assert '启动间隔' in result['findings'][0]['message'] and '并行度' not in result['findings'][0]['message']


@pytest.mark.parametrize('reported_covered_fact', [False, True])
def test_displaced_uncertain_returns_inconclusive(monkeypatch, reported_covered_fact):
    alignment = dict(from_chinese=[matched(1, 1), matched(2, 2), matched(3, 3)],
                     from_english=[matched(1, 1), matched(2, 3), matched(3, 1)])
    def model(messages):
        text = messages[0]['content']
        if '\n候选：\n' not in text:
            return alignment, {}
        candidates = json.loads(text.split('\n候选：\n')[-1])
        reviews = []
        for candidate in candidates:
            review = dict(candidate_id=candidate['candidate_id'], verdict='uncertain', target_ids=candidate['target_ids'])
            if reported_covered_fact:
                review['fact_checks'] = [dict(source_quote=candidate['source_sentence'], relation='covered',
                                              target_quote=candidate['target_sentences'][0])]
            reviews.append(review)
        return {'reviews': reviews}, {}
    monkeypatch.setattr(lint, 'request_json', model)
    run = lint._run_aligned_abstract({}, dict(chinese_abstract='提出约束。启动间隔增大。构建硬件。',
                                              english_abstract='A constraint. The hardware. A method.'))
    assert run['outcome'] == 'inconclusive'
    assert not run['findings']


def test_one_compound_verdict_cannot_mark_both_effects_missing():
    phrases = ['可能增大流水线启动间隔', '限制算子并行度']
    checks = [dict(source_quote='增大流水线启动间隔并限制算子并行度', relation='missing', target_quote='')]
    bound = lint._bind_abstract_effects(checks, phrases)
    assert [(c['source_quote'], c['relation']) for c in bound] == [(p, 'uncertain') for p in phrases]


@pytest.mark.parametrize('quote,expected', [
    ('A multi-level design for intraoperator and data-parallel use.', 'passed'),
    ('A multilevel design for intra-operator and data-parallel use.', 'passed'),
    ('A multilevel design for intra-operator and dataparallel use.', 'inconclusive'),
])
def test_pdf_wraps_vary_independently_and_literal_hyphen_stays(monkeypatch, quote, expected):
    src = 'A multi-\nlevel design for intra-\noperator and data-parallel use.'
    zh = '设计支持数据并行。'
    alignment = dict(from_chinese=[dict(matched(1, 1), status='partial')], from_english=[matched(1, 1)])
    review = dict(candidate_id='from_chinese:1', verdict='equivalent', target_ids=[1],
                  fact_checks=[dict(source_quote=zh, relation='covered', target_quote=quote)])
    replies = iter([alignment, {'reviews': [review]}])
    monkeypatch.setattr(lint, 'request_json', lambda _: (next(replies), {}))
    run = lint._run_aligned_abstract({}, dict(chinese_abstract=zh, english_abstract=src))
    assert run['outcome'] == expected


def test_full_source_form_is_restored_and_reread_with_other_suspected_omissions(monkeypatch):
    sentence = '该机制结合服务质量（Quality of Experience，QoE）和安全验证（Fast-Secure Validation，FSV），以避免拥塞。'
    targets = ['An unrelated algorithm.', 'The method combines QoE and FSV to prevent congestion.']
    cand = dict(candidate_id='from_chinese:1', source_id=1, direction='from_chinese', source_sentence=sentence)
    condensed = '该机制结合服务质量（QoE）和安全验证（FSV）'
    orig = [dict(candidate_id=cand['candidate_id'], fact_checks=[
        dict(source_quote=condensed, relation='missing', target_quote=''),
        dict(source_quote='避免拥塞', relation='missing', target_quote='')])]
    calls = []
    def model(messages):
        packet = json.loads(messages[0]['content'].split('\n')[-1])
        jobs = packet['jobs']; calls.append(jobs)
        assert len(jobs) == 2 and 'Quality of Experience' in jobs[0]['source_quote']
        key = lint._alignment_sentence_keys(targets,'en')[1]
        assert key in jobs[0]['suggested_target_keys']
        return {'repairs':[dict(fact_id=j['fact_id'], relation='covered', target_key=key) for j in jobs]}, {}
    monkeypatch.setattr(lint, 'request_json',model)
    result,audit = lint._recover_abstract_target_evidence(orig,[cand],[sentence],targets,set(),{})
    assert len(calls)==1 and audit['status']=='completed'
    assert [c['relation'] for c in result[0]['fact_checks']]==['covered','covered']
    assert orig[0]['fact_checks'][0]['source_quote']==condensed


@pytest.mark.parametrize('key', ['partial','partial_omission'])
def test_partial_fact_rejudged_with_exact_missing_excerpt(monkeypatch, key):
    src = 'The method improves throughput and reduces jitter.'
    zh = '该方法提升吞吐量。'
    candidate=dict(candidate_id='from_english:1',source_id=1,direction='from_english', source_sentence=src)
    checks=[dict(source_quote=src,relation=key,target_quote='')]
    calls=[]
    def model(messages):
        jobs=json.loads(messages[0]['content'].split('\n')[-1])['jobs'];calls.append(jobs)
        return {'repairs':[dict(fact_id=jobs[0]['fact_id'],relation='missing',target_key=None,
                                missing_source_quote='reduces jitter',closest_target_key=lint._alignment_sentence_keys([zh],'zh')[0],
                                reason='吞吐量在原文中，抖动未表达。')]},{}
    monkeypatch.setattr(lint,'request_json',model)
    result,audit=lint._recover_abstract_target_evidence([dict(candidate_id=candidate['candidate_id'],fact_checks=checks)],
                    [candidate],[zh],[src],set(),{})
    assert len(calls)==1 and audit['status']=='completed'
    assert result[0]['fact_checks']==[dict(source_quote='reduces jitter',relation='missing',target_quote='')]


@pytest.mark.parametrize('quote', ['机制（NOPE）有效', '（CLB）', '新机制（CLB）失效'])
def test_abbreviation_scope_requires_real_matching_context(quote):
    assert lint._expanded_abstract_quote(quote,'新机制（Congestion Load Balancing，CLB）有效。') is None


@pytest.mark.parametrize('relation,closest,excerpt', [
    ('missing','invented','真实短语'),('missing',None,'真实短语'),('missing','valid','编造源文'),('partial','valid','真实短语')])
def test_invalid_partial_repair_remains_uncertain(monkeypatch, relation,closest,excerpt):
    s='真实短语。'; target='A known fact.'
    c=dict(candidate_id='from_chinese:1',source_id=1,source_sentence=s,direction='from_chinese')
    key=lint._alignment_sentence_keys([target],'en')[0]
    def model(m):
        return {'repairs':[dict(fact_id='from_chinese:1:fact:1',relation=relation,target_key=None,
                                closest_target_key=key if closest=='valid' else closest,
                                missing_source_quote=excerpt,reason='核实') ]},{}
    monkeypatch.setattr(lint,'request_json',model)
    r,a=lint._recover_abstract_target_evidence([dict(candidate_id=c['candidate_id'],
                fact_checks=[dict(source_quote=s,relation='partial',target_quote='')])],[c],[s],[target],set(),{})
    assert r[0]['fact_checks'][0]['relation']=='uncertain'
    assert a['status']=='failed'
