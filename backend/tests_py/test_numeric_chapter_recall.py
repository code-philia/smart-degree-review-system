"""Recover native sibling experiments without trusting matching numbers alone."""
import copy
import pytest
import numeric_consistency as n


def model_and_target(metric='cell voltage',number='1.79',unit='V',method='Electrode-X'):
    sections={sid:{'section_id':sid,'parent_id':parent,'title':title,'block_ids':[]}for sid,parent,title in [
        ('ch',None,'Chapter 4 Electrode-X'),('wrong','ch','4.3.4 Mechanistic insights'),
        ('right','ch','4.3.6 Overall Water Splitting Performance'),
        ('intro','ch','4.1 Introduction'),('conclusion','ch','4.4 Conclusion'),
        ('other',None,'Chapter 5 Other material'),('other-exp','other','5.3 Experimental Results')]}
    def block(bid,sid,text,page):return {'block_id':bid,'source_node_id':bid,'section_id':sid,'block_type':'Paragraph','text':text,'page':page,'provenance':[{'bbox':[10,10,100,30]}]}
    model={'sections':sections,'blocks':[
        block('mechanism','wrong','Electrode-X has a fitted resistance of 1.79 ohm.',126),
        block('native-result','right','Electrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.',135)],'tables':[]}
    declaration={'id':'d1','metric':metric,'method':method,'number':number,'unit':unit,'condition':'1.0 A cm-2','text':'本文电池电压为1.79 V。'}
    mapping={'declaration_id':'d1','chapter_id':'ch','experiment_section_ids':['wrong']}
    return model,declaration,mapping,block


@pytest.mark.parametrize('metric,number,unit,text,page',[
    ('cell voltage','1.79','V','Electrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.',135),
    ('voltage reduction','0.195','V','Electrode-X enables MOR-assisted water splitting with a cell voltage 0.195 V lower at 1.0 A cm-2.',188),
    ('voltage reduction','184','mV','Electrode-X enables MOR-assisted water splitting, providing a cell voltage saving of 0.184 V at 1.0 A cm-2.',237),
])
def test_recalls_source_backed_sibling_result_including_equivalent_units(metric,number,unit,text,page):
    model,d,mapping,_=model_and_target(metric,number,unit)
    model['blocks'][1].update(text=text,page=page)
    before=copy.deepcopy((model,d,mapping))
    candidates,diagnostics=n.retrieve_candidates([d],[mapping],model)
    hit=next(c for c in candidates if c['source_node_id']=='native-result')
    assert hit['text']==text and hit['page']==page and hit['is_primary']
    assert hit['provenance']==[{'bbox':[10,10,100,30]}]
    assert diagnostics[0]['chapter_recall']['chapter_id']=='ch'
    assert (model,d,mapping)==before


def test_recall_can_find_a_conflicting_number_without_certifying_equality():
    model,d,mapping,_=model_and_target()
    model['blocks'][1]['text']='Electrode-X requires a cell voltage of 1.95 V at 1.0 A cm-2.'
    candidates,_=n.retrieve_candidates([d],[mapping],model)
    assert any('1.95 V' in c['text']for c in candidates)
    assert all('status'not in c for c in candidates)


@pytest.mark.parametrize('sid,text',[
    ('other-exp','Electrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('intro','Electrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('conclusion','Electrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('right','Unrelated-Y requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('right','Electrode-X2 requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('right','Electrode-X-extra requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('right','PrefixElectrode-X requires a cell voltage of 1.79 V at 1.0 A cm-2.'),
    ('right','Electrode-X has a fitted resistance of 1.79 ohm.'),
])
def test_same_number_wrong_chapter_background_method_or_metric_cannot_trigger_recall(sid,text):
    model,d,mapping,_=model_and_target()
    model['blocks'][1].update(section_id=sid,text=text)
    candidates,_=n.retrieve_candidates([d],[mapping],model)
    assert not any(c['source_node_id']=='native-result'for c in candidates)


def test_recall_retains_complete_native_blocks_and_bounds_context_size():
    model,d,mapping,block=model_and_target()
    model['blocks'].extend(block('long-'+str(i),'right','Electrode-X cell voltage '+str(i)+' V. '+'x'*2000,136+i)for i in range(30))
    candidates,diagnostics=n.retrieve_candidates([d],[mapping],model)
    recall=[c for c in candidates if c.get('retrieval_scope')=='chapter_recall']
    assert recall and sum(len(c['text'])for c in recall)<=8000
    source={b['block_id']:b['text']for b in model['blocks']}
    assert all(c['text']==source[c['block_id']]for c in recall)
    assert len([c for c in recall if c['is_primary']])<=4


def test_recalled_evidence_still_requires_real_candidate_identity_and_page():
    model,d,mapping,_=model_and_target()
    candidates,_=n.retrieve_candidates([d],[mapping],model)
    hit=next(c for c in candidates if c['source_node_id']=='native-result')
    payload={'results':[{'declaration_id':'d1','status':'consistent','reason':'Direct native statement supports the target.','suggestion':'','evidence':[{'candidate_id':hit['candidate_id']}]}]}
    checked,errors=n.validated_results(n.resolve_citations(payload,candidates),[d],candidates)
    assert not errors and checked[0]['evidence'][0]['page']==135
    invalid=copy.deepcopy(payload);invalid['results'][0]['evidence'][0].update(quote=hit['text'],page=999)
    _,errors=n.validated_results(invalid,[d],candidates)
    assert errors


@pytest.mark.parametrize('method',['本方法','本文方法','本文模型','proposed method','our model','the proposed approach'])
def test_generic_self_reference_cannot_bind_a_different_method_branch(method):
    model,d,mapping,_=model_and_target(method=method)
    model['sections']['right']['title']='4.3.6 OtherModel Performance'
    model['blocks'][1]['text']=method+' requires a cell voltage of 1.79 V at 1.0 A cm-2.'
    candidates,_=n.retrieve_candidates([d],[mapping],model)
    assert not any(c['source_node_id']=='native-result'for c in candidates)


def test_native_condition_headings_reach_verifier_without_becoming_a_verdict():
    model,d,mapping,_=model_and_target()
    d['condition']='alkaline electrolyte'
    prompts=[]
    for condition in ['alkaline electrolyte','acidic electrolyte']:
        model['sections']['right']['title']='4.3.6 Performance in '+condition
        candidates,_=n.retrieve_candidates([d],[mapping],model)
        prompt=n.verifier_prompt({'declarations':[d],'mappings':[mapping]},candidates)
        assert 'Performance in '+condition in prompt
        prompts.append(prompt)
    assert prompts[0]!=prompts[1]


@pytest.mark.parametrize(('source', 'expected'), [
    ('在 180 \n组验证数据上，基于 AlphaTrack 特征和 KNN 的模型平均推理时间仅 0.35 ms。', True),
    ('在180组验证数据上，基于 AlphaTrack 结合 KNN 的模型平均推理时间为0.51 ms。', True),
    ('在18组验证数据上，基于 AlphaTrack 和 KNN 的模型平均推理时间为0.35 ms。', False),
    ('在180组训练数据上，基于 AlphaTrack 和 KNN 的模型平均推理时间为0.35 ms。', False),
    ('基于 AlphaTrack 和 KNN 的模型曾用180组训练数据测试，平均推理时间为0.35 ms。', False),
    ('在180组验证数据上，基于 AlphaTrack2 和 KNN 的模型平均推理时间为0.35 ms。', False),
    ('在180组验证数据上，基于 AlphaTrack 和 SVM 的模型平均推理时间为0.35 ms。', False),
    ('在180组验证数据上，AlphaTrack 与 SVM 优于 KNN，平均推理时间为0.35 ms。', False),
    ('在180组验证数据上，基于 AlphaTrack 和 KNN 的模型平均推理时间为0.35 mm。', False),
    ('在180组验证数据上，AlphaTrack 和 KNN 通过验证；此前实验平均推理时间为0.35 ms。', False),
])
def test_native_chapter_summary_recalls_duration_with_the_same_test_cohort(source, expected):
    model, target, mapping, block = model_and_target(
        metric='平均推理时间', number='0.35', unit='ms', method='AlphaTrack+KNN',
    )
    target.update(condition='180组手势测试', text='平均推理时间约为0.35 ms。')
    model['sections']['conclusion']['title'] = '4.4 本章小结'
    summary = block('native-summary', 'conclusion', source, 142)
    summary['provenance'][0].update(kind='source', source_id='pdf', page_index=141)
    model['blocks'].append(summary)
    candidates, _ = n.retrieve_candidates([target], [mapping], model)
    matches = [candidate for candidate in candidates if candidate['block_id'] == 'native-summary']
    assert bool(matches) == expected
    if expected:
        assert matches[0]['is_primary'] and matches[0]['text'] == source


@pytest.mark.parametrize(('metric', 'number', 'unit', 'source', 'expected'), [
    ('平均推理时间', '0.35', 'ms', '该方法在180组手势测试中平均推理时间为0.35 ms。', True),
    ('识别率', '91', '%', '在180组测试数据上实现91%的静态手势识别准确率。', True),
    ('识别率', '91', '%', '在180组手势测试中，识别成功率为88%。', True),
    ('识别率', '91', '%', '在180组人脸测试中，识别率为91%。', False),
    ('识别率', '91', '%', '在18组手势测试中，识别率为91%。', False),
    ('识别率', '91', '%', '计划在180组手势测试中实现91%的识别准确率。', False),
    ('识别率', '91', '%', '在180组手势测试中，查准率为91%。', False),
])
def test_native_cohort_results_recall_does_not_require_an_unstated_method(
        metric, number, unit, source, expected):
    model, target, mapping, block = model_and_target(metric=metric, number=number, unit=unit, method='')
    target.update(condition='180组手势测试', text=f'{metric}为{number}{unit}')
    model['sections']['conclusion']['title'] = '4.4 本章小结'
    summary = block('cohort-summary', 'conclusion', source, 142)
    summary['provenance'][0].update(kind='source', source_id='pdf', page_index=141)
    model['blocks'].append(summary)
    candidates, _ = n.retrieve_candidates([target], [mapping], model)
    assert any(c['block_id'] == 'cohort-summary' and c['is_primary'] for c in candidates) == expected
