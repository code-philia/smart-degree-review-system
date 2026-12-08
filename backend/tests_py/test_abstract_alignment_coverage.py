from pathlib import Path
import json
import sys

import pytest
from abstract_counterpart_fixture import conflict_answer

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
    def model(messages, *, alignment_counts=None):
        calls.append(messages)
        if len(calls) == 1:
            return alignment, {}
        if messages[0]['content'].startswith('重新核实以下源事实'):
            packet=json.loads(messages[0]['content'].split('\n')[-1])
            jobs=packet['jobs']
            if translated:
                return {'repairs':[dict(fact_id=j['fact_id'],relation='covered',
                                        target_key=next(iter(packet['target_sentences'][j['direction']]))) for j in jobs]},{}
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
    assert len(calls) == (4 if translated else 3)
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
    replies = iter([bad, bad])
    monkeypatch.setattr(lint, 'request_json', lambda _, *, alignment_counts=None: (next(replies, {'reviews': [review]}), {}))
    result = lint._run_aligned_abstract({}, dict(english_abstract=source, chinese_abstract='质量因素影响结果。'))
    assert result['outcome'] == expected
    assert result['params']['validation_incomplete'] == (expected == 'inconclusive')


@pytest.mark.parametrize('source,quote,expected', [
    ('Al2-\nbased material', 'Al2-based material', 'passed'),
    ('α-\nphase material', 'α-phase material', 'passed'),
    ('α-\nphase material', 'αphase material', 'inconclusive'),
    ('Al2- based material', 'Al2-based material', 'inconclusive'),
    ('not\nable to deform', 'notable to deform', 'inconclusive'),
])
def test_abstract_quote_preserves_literal_hyphen_across_native_wrap(monkeypatch, source, quote, expected):
    alignment = dict(from_chinese=[matched(1, 1)],
                     from_english=[dict(source_id=1, target_ids=[1], status='partial')])
    review = dict(candidate_id='from_english:1', verdict='equivalent', target_ids=[1],
                  fact_checks=[dict(source_quote=quote, relation='covered', target_quote='材料')])
    replies = iter([alignment])
    monkeypatch.setattr(lint, 'request_json', lambda _, **options: (next(replies, {'reviews': [review]}), {}))
    result = lint._run_aligned_abstract({}, dict(english_abstract=source + '.', chinese_abstract='材料。'))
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
    replies = iter([alignment])
    monkeypatch.setattr(lint, 'request_json', lambda _, *, alignment_counts=None: (next(replies, {'reviews': [review]}), {}))
    result = lint._run_aligned_abstract({}, dict(chinese_abstract=zh, english_abstract=en))
    assert result['outcome'] == expected


def test_recovered_target_wrap_grounded_without_additional_request(monkeypatch):
    bad = dict(from_chinese=[matched(1, 9)], from_english=[matched(1, 1)])
    review = dict(candidate_id='from_chinese:1', verdict='equivalent', target_ids=[1],
                  fact_checks=[dict(source_quote='质量因素', relation='covered', target_quote='quality factor')])
    replies = iter([bad, bad, {'reviews': [review]}])
    calls = []
    def model(messages, *, alignment_counts=None):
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
    def model(messages, *, alignment_counts=None):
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
    def model(messages, *, alignment_counts=None):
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
    assert len(calls) == (4 if reply == 'duplicate' else 3)
    assert result['outcome'] == expected
    assert result['params']['raw_candidate_reviews'][0]['fact_checks'] == [covered]
    assert result['params']['candidate_reviews'][0]['fact_checks'][0] == covered
    if reply == 'missing':
        assert '启动间隔' in result['findings'][0]['message'] and '并行度' not in result['findings'][0]['message']


@pytest.mark.parametrize('reported_covered_fact', [False, True])
def test_displaced_uncertain_returns_inconclusive(monkeypatch, reported_covered_fact):
    alignment = dict(from_chinese=[matched(1, 1), matched(2, 2), matched(3, 3)],
                     from_english=[matched(1, 1), matched(2, 3), matched(3, 1)])
    def model(messages, *, alignment_counts=None):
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
    monkeypatch.setattr(lint, 'request_json', lambda _, *, alignment_counts=None: (next(replies, {'repairs': []}), {}))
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
        key = 'T2'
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


@pytest.mark.parametrize('target,answer,want', [
    ('The dependencies constrain pipelining and parallel execution.', 'covered', 'inconclusive'),
    ('The design requires more cycles between consecutive starts.', 'covered', 'passed'),
    ('Task dependencies always require fewer cycles between consecutive starts.', 'contradiction', 'issues_found'),
])
def test_quantitative_effect_requires_both_metric_and_direction(monkeypatch,target,answer,want):
    zh='任务依赖可能增大流水线启动间隔并限制算子并行度。'
    targets=[target, 'It limits operator parallelism.']
    target=' '.join(targets)
    alignment=dict(from_chinese=[matched(1,1)],from_english=[matched(1,1),matched(2,1)])
    first='可能增大流水线启动间隔';second='限制算子并行度'
    calls=[]
    def model(messages, *, alignment_counts=None, **options):
        calls.append(messages)
        if options:
            assert answer=='contradiction'
            return conflict_answer(messages,options,source=zh,targets=targets,target_id=1,source_quote=first,
                                   reason='中文称任务依赖可能增大启动间隔，英文称任务依赖总会缩短启动间隔。'),{}
        if len(calls)==1:return alignment,{}
        if len(calls)==2:
            return {'reviews':[dict(candidate_id='from_chinese:1',verdict='equivalent',target_ids=[1,2],
                fact_checks=[dict(source_quote=first,relation='covered',target_quote=target.split('. ')[0]),
                             dict(source_quote=second,relation='covered',target_quote='limits operator parallelism')])]},{}
        packet=json.loads(messages[0]['content'].split('\n')[-1]); jobs=packet['jobs']
        assert len(jobs)==1 and jobs[0]['source_quote']==first
        key=next(iter(packet['target_sentences']['from_chinese']))
        return {'repairs':[dict(fact_id=jobs[0]['fact_id'],relation=answer,target_key=key)]},{}
    monkeypatch.setattr(lint,'request_json',model)
    r=lint._run_aligned_abstract({},dict(chinese_abstract=zh,english_abstract=target))
    assert r['outcome']==want
    assert len(calls)==(3 if want=='passed' else 4)


def test_unfocused_missing_must_search_full_abstract_and_uses_reverse_evidence(monkeypatch):
    zh=['在容器中验证原型。'];en=['The authors compared architectures.', 'A prototype was tested in a container.']
    cs=[dict(candidate_id='from_chinese:1',source_id=1,direction='from_chinese',source_sentence=zh[0]),
        dict(candidate_id='from_english:2',source_id=2,direction='from_english',source_sentence=en[1])]
    reviews=[dict(candidate_id=cs[0]['candidate_id'],fact_checks=[dict(source_quote=zh[0],relation='missing',target_quote='')]),
             dict(candidate_id=cs[1]['candidate_id'],fact_checks=[dict(source_quote=en[1],relation='covered',target_quote=zh[0])])]
    k='T2'
    def model(messages):
        jobs=json.loads(messages[0]['content'].split('\n')[-1])['jobs']
        assert len(jobs)==1 and k in jobs[0]['reverse_evidence_keys']
        return {'repairs':[dict(fact_id=jobs[0]['fact_id'],relation='covered',target_key=k)]},{}
    monkeypatch.setattr(lint,'request_json',model)
    rs,a=lint._recover_abstract_target_evidence(reviews,cs,zh,en,set(),{})
    assert rs[0]['fact_checks'][0]['relation']=='covered' and a['status']=='completed'


@pytest.mark.parametrize('explanation,expected',[('unique','missing'),('multiple','uncertain'),('invented','uncertain')])
def test_misplaced_source_key_needs_one_explicit_real_target_in_reason(monkeypatch,explanation,expected):
    zh='研究核实电压增加。'; en=['It discusses the method.','It outlines the data.']
    ks=lint._alignment_sentence_keys(en,'en'); source=lint._alignment_sentence_keys([zh],'zh')[0]
    reason=f'源句{source}已描述，最接近目标{ks[0]}仅讨论方法。'
    if explanation=='multiple':reason+=ks[1]
    if explanation=='invented':reason+='en_7_badf00d0'
    c=dict(candidate_id='from_chinese:1',source_id=1,direction='from_chinese',source_sentence=zh)
    def model(_):
        return {'repairs':[dict(fact_id='from_chinese:1:fact:1',relation='missing',target_key=None,
                    closest_target_key=source,reason=reason,missing_source_quote='电压增加')]},{}
    monkeypatch.setattr(lint,'request_json',model)
    rs,a=lint._recover_abstract_target_evidence([dict(candidate_id=c['candidate_id'],fact_checks=[
           dict(source_quote='电压增加',relation='missing',target_quote='')])],[c],[zh],en,set(),{})
    assert rs[0]['fact_checks'][0]['relation']==expected
    assert bool(a.get('closest_key_repairs')) == (expected=='missing')


@pytest.mark.parametrize('changed,want',[('none',True),('wrong-number',False),('wrong-index',False),
    ('duplicate',False),('no-reverse-evidence',False),('paraphrase',False)])
def test_wrong_primary_key_requires_independent_binding_and_exact_measured_quote(changed,want):
    source='该算法使耗电量下降10-15%，且存储需求下降5-8%。'
    text='The algorithm reduces energy consumption by 10-15% and storage requirements by 5-8%.'
    candidates=[text,'Another sentence.' if changed!='duplicate' else text]
    keys=lint._alignment_sentence_keys(candidates,'en'); mapping=dict(zip(keys,candidates))
    job={'direction':'from_chinese','source_quote':source,'reverse_evidence_keys':[] if changed=='no-reverse-evidence' else [keys[0]]}
    cited='en_2_12345678' if changed=='wrong-index' else 'en_1_12345678'
    reason='目标句明确说明：'+text
    if changed=='wrong-number':reason=reason.replace('5-8%', '8-10%')
    if changed=='paraphrase':reason='Energy use and space both fell.'
    result=lint._grounded_abstract_target_key(job,cited,reason,mapping)
    assert bool(result)==want
    if want:assert result[0]==keys[0] and '10-15%' in result[1]


@pytest.mark.parametrize('fallback,expected',[('NOT_STATED','missing'),('UNCERTAIN','uncertain'),
                                             ('invented','uncertain'),('T1','covered')])
def test_directional_closed_set_review_retries_only_invalid_citations(monkeypatch,fallback,expected):
    zh=['同源电压指标。','进行真实验证。']
    en=['The authors verify the design.', 'They also evaluate its cost.']
    candidates=[dict(candidate_id='from_chinese:1',source_id=1,source_sentence=zh[0],direction='from_chinese'),
                dict(candidate_id='from_english:1',source_id=1,source_sentence=en[0],direction='from_english')]
    rows=[dict(candidate_id=c['candidate_id'],fact_checks=[
        dict(source_quote=c['source_sentence'],relation='missing',target_quote='')]) for c in candidates]
    calls=[]
    def model(messages):
        prompt=messages[0]['content']
        packet=json.loads(prompt.split('\n')[-1])
        job,=packet['jobs']
        direction=job['direction']
        target=en if direction=='from_chinese' else zh
        assert packet['target_sentences']=={direction:dict(zip(('T1','T2'),target))}
        assert all(key in ('T1','T2') for key in job.get('suggested_target_keys',[]))
        calls.append(direction)
        if direction=='from_english':
            return {'repairs':[dict(fact_id=job['fact_id'],relation='covered',target_key='T2')]},{}
        if calls.count(direction)==1:
            return {'repairs':[dict(fact_id=job['fact_id'],relation='missing',target_key=None,
                missing_source_quote=zh[0],closest_target_key='zh_1_deadbeef',reason='源句包含这个事实。')]},{}
        return {'choices':[dict(fact_id=job['fact_id'],choice=fallback,relation='covered' if fallback=='T1' else None,
                                missing_source_quote=zh[0],reason='核实了指定目标侧的完整原文。')]},{}
    monkeypatch.setattr(lint,'request_json',model)
    verified,audit=lint._recover_abstract_target_evidence(rows,candidates,zh,en,set(),{})
    assert calls==['from_chinese','from_english','from_chinese']
    assert verified[0]['fact_checks'][0]['relation']==expected
    assert verified[1]['fact_checks'][0]['target_quote']==zh[1]
    assert audit['target_only_recovery']['requested_fact_ids']==['from_chinese:1:fact:1']


def test_closed_set_retry_budget_keeps_unverified_facts_uncertain(monkeypatch):
    source=[f'实验检验了条件{i}。' for i in range(30)]
    target=['The method is discussed.']
    candidates=[dict(candidate_id=f'from_chinese:{i}', source_id=i, direction='from_chinese',
                     source_sentence=s) for i,s in enumerate(source,1)]
    rows=[dict(candidate_id=c['candidate_id'],fact_checks=[dict(source_quote=c['source_sentence'],
                  relation='missing',target_quote='')]) for c in candidates]
    sizes=[]
    def model(messages):
        prompt=messages[0]['content']
        jobs=json.loads(prompt.split('\n')[-1])['jobs']
        sizes.append(len(jobs))
        if prompt.startswith('目标侧闭集复核'):
            return {'choices':[dict(fact_id=j['fact_id'],choice='NOT_STATED',
                         missing_source_quote='虚构的源文片段',reason='已阅读译文。') for j in jobs]},{}
        return {'repairs':[dict(fact_id=j['fact_id'],relation='missing',target_key=None,
                     missing_source_quote=j['source_quote'],closest_target_key='T999',reason='未定位。') for j in jobs]},{}
    monkeypatch.setattr(lint,'request_json',model)
    verified,audit=lint._recover_abstract_target_evidence(rows,candidates,source,target,set(),{})
    assert sizes==[24,6,8] and audit['attempts']==3
    assert all(row['fact_checks'][0]['relation']=='uncertain' for row in verified)
    assert audit['resolved_fact_ids']==[]


@pytest.mark.parametrize('mode,want', [('same-generic','comparison_needed'),
    ('other-target','inconclusive'),('explicit-synonym','passed'),('unknown-term','inconclusive')])
def test_twice_selected_general_target_reports_only_a_local_comparison(monkeypatch,mode,want):
    zh='任务依赖可能增大流水线启动间隔并限制算子并行度。'
    en='Loop-carried dependencies constrain pipelining and parallel execution.'
    if mode=='explicit-synonym':
        en='The design requires more cycles between consecutive starts.'
    elif mode=='unknown-term':
        en='Loop-carried dependencies constrain pipelining by delaying the next work launch.'
    en+=' They limit operator parallelism.'
    src='可能增大流水线启动间隔'
    counted=[]
    def model(messages, *, alignment_counts=None):
        counted.append(messages)
        if len(counted)==1:
            return dict(from_chinese=[matched(1,1)],from_english=[matched(1,1),matched(2,1)]),{}
        if len(counted)==2:
            return {'reviews':[dict(candidate_id='from_chinese:1',verdict='partial_omission',target_ids=[1],
                reason='对应句仅有泛义描述。',missing_in='english',fact_checks=[
                    dict(source_quote=src,relation='missing',target_quote=''),
                    dict(source_quote='限制算子并行度',relation='covered',target_quote='limit operator parallelism')])]},{}
        job,=json.loads(messages[0]['content'].split('\n')[-1])['jobs']
        if len(counted)==3:
            return {'repairs':[dict(fact_id=job['fact_id'],relation='covered',target_key='T1',reason='Implied by constrained pipelining.')]},{}
        return {'choices':[dict(fact_id=job['fact_id'],choice='T2' if mode=='other-target' else 'T1',
                                relation='covered',reason='It mentions the same context.')]},{}
    monkeypatch.setattr(lint,'request_json',model)
    run=lint._run_aligned_abstract({},dict(chinese_abstract=zh,english_abstract=en))
    if want=='comparison_needed':
        assert run['outcome']=='issues_found' and len(run['findings'])==1
        assert run['findings'][0]['severity']==run['severity']=='info'
        assert run['params']['mismatches'][0]['mismatch_type']=='comparison_needed'
        message=run['findings'][0]['message']
        assert src in message and en.split('. ')[0] in message
        assert '核对' in message and '英文摘要缺失' not in message and '限制算子并行度' not in message
    else:
        assert run['outcome']==want and not run['findings']
    assert len(counted)==(3 if mode=='explicit-synonym' else 4)


def test_local_comparison_requires_an_initial_source_grounded_omission(monkeypatch):
    zh='该设计可能增大流水线启动间隔。'
    en='Loop-carried dependencies constrain pipelining and parallel execution.'
    candidate=dict(candidate_id='from_chinese:1',source_id=1,direction='from_chinese',source_sentence=zh)
    def model(messages):
        if messages[0]['content'].startswith('目标侧闭集复核'):
            return {'choices':[dict(fact_id='from_chinese:1:fact:1',relation='covered',choice='T1')]},{}
        return {'repairs':[dict(fact_id='from_chinese:1:fact:1',relation='covered',target_key='T1')]},{}
    monkeypatch.setattr(lint,'request_json',model)
    for initial,checked in [('equivalent','missing'),('partial_omission','uncertain')]:
        before=[dict(candidate_id=candidate['candidate_id'],verdict=initial,fact_checks=[
            dict(source_quote='可能增大流水线启动间隔',relation=checked,target_quote='')])]
        rows,audit=lint._recover_abstract_target_evidence(before,[candidate],[zh],[en],set(),{})
        assert not audit.get('localized_comparisons')
        assert rows[0]['fact_checks'][0]['relation']=='uncertain'


@pytest.mark.parametrize('verdict,want',[('covered','passed'),('topic_only','inconclusive'),
                                          ('replacement','issues_found')])
def test_different_subjects_do_not_prove_a_conflict(monkeypatch,verdict,want):
    zh=['CLB 提升了路由适应性。','QRF 保障用户服务质量。']
    en=['CLB improves route adaptability.','QRF protects service quality.']
    alignment=dict(from_chinese=[matched(1,1),matched(2,2)],from_english=[matched(1,2),matched(2,2)])
    alignment['from_english'][0]['status']='partial'
    cid='from_english:1'
    first=dict(candidate_id=cid,verdict='contradiction',target_ids=[2],reason='两句主题不同，构成事实冲突。',
           fact_checks=[dict(source_quote=en[0],relation='contradiction',target_quote=zh[1])])
    calls=[]
    def model(messages, *, alignment_counts=None, **options):
        prompt=messages[0]['content']
        calls.append(prompt)
        if options:
            assert verdict=='replacement'
            return conflict_answer(messages,options,source=en[0],targets=zh,target_id=2,
                                   reason='同一实验的唯一路由算法在英文中为 CLB，在中文中为 QRF。'),{}
        if len(calls)==1:return alignment,{}
        if '\n候选：\n' in prompt:
            jobs=json.loads(prompt.split('\n候选：\n')[-1])
            return {'reviews':[first if j['candidate_id']==cid else dict(candidate_id=j['candidate_id'],
                    verdict='equivalent',target_ids=[1],fact_checks=[dict(relation='covered',
                    source_quote=j['source_sentence'],target_quote=en[0])]) for j in jobs]},{}
        jobs=json.loads(prompt.split('\n')[-1])['jobs']
        key='T1' if verdict=='covered' else 'T2'
        rel='covered' if verdict=='covered' else 'contradiction'
        reason={'topic_only':'讨论不同主题，构成事实冲突。','covered':'两侧都说明 CLB 提升路由适应性。',
                'replacement':'同一实验使用的路由算法由 CLB 替换为 QRF。'}[verdict]
        fallback=prompt.startswith('目标侧闭集复核')
        return {('choices' if fallback else 'repairs'):[dict(fact_id=j['fact_id'],relation=rel,reason=reason,
                **({'choice':key} if fallback else {'target_key':key})) for j in jobs]},{}
    if verdict=='replacement':
        en[0]='The same experiment uses CLB as its only routing algorithm.'
        zh[1]='同一实验使用 QRF 作为唯一路由算法。'
        first['fact_checks'][0].update(source_quote=en[0],target_quote=zh[1])
    monkeypatch.setattr(lint,'request_json',model)
    run=lint._run_aligned_abstract({},dict(chinese_abstract=''.join(zh),english_abstract=' '.join(en)))
    assert run['outcome']==want
    review=next(r for r in run['params']['candidate_reviews'] if r['candidate_id']==cid)
    if verdict=='covered':
        assert review['target_ids']==[1] and review['model_verdict']=='contradiction'
        assert review['verdict']=='equivalent' and '主题不同' not in review['reason']
    if verdict=='replacement':
        assert run['params']['mismatches'][0]['mismatch_type']=='conflict'
        assert review['counterpart_verification']['evidence']==[dict(target_id=2,quote=zh[1])]
