"""Regenerate only verified program headings after a locator mapping repair."""
import copy

import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


def repaired_case():
    ir,facts,data=fixture()
    model=n.source_model(ir)
    data['declarations'][0]['method']='FusionNet'
    model['blocks'].append({'block_id':'name:p5','source_node_id':'name','section_id':'ch','page':5,'block_type':'Paragraph','text':'融合模型FusionNet方法。','provenance':[]})
    model['sections']['other']['title']='第四章 FusionNet实验评估'
    model['blocks'].append({'block_id':'eval:p10','source_node_id':'eval','section_id':'other','page':10,'block_type':'Paragraph','text':'本章评估FusionNet方法。','provenance':[]})
    model['sections']['exp2']={'section_id':'exp2','parent_id':'other','heading_node_id':'eh2','title':'4.2 实验结果','level':2,'block_ids':['eh2:p11']}
    model['blocks'].append({'block_id':'eh2:p11','source_node_id':'eh2','section_id':'exp2','page':11,'block_type':'Heading','text':'4.2 实验结果','provenance':[]})
    context=n.structure_context(facts,model)
    data['mappings'][0].pop('evidence')
    old=n.resolve_structure(data,context,model)
    assert old['mappings'][0]['evidence'][0]['source_node_id']=='eh'
    fixed=copy.deepcopy(old)
    fixed['mappings'][0].update(chapter_id='other',experiment_section_ids=['exp2'])
    return fixed,context,model


def test_verified_program_heading_is_regenerated_for_the_repaired_scope():
    fixed,context,model=repaired_case()
    result=n.resolve_structure(fixed,context,model)
    assert result['mappings'][0]['evidence']==[{'source_node_id':'eh2','quote':'4.2 实验结果','page':11,'quote_origin':'program_section_heading'}]
    assert n.validate_structure(result,context,model)
    assert fixed['mappings'][0]['evidence'][0]['source_node_id']=='eh'


def test_forged_program_heading_is_not_silently_discarded():
    fixed,context,model=repaired_case()
    fixed['mappings'][0]['evidence'][0]['quote']='并不存在的标题'
    result=n.resolve_structure(fixed,context,model)
    assert result['mappings'][0]['evidence'][0]['quote']=='并不存在的标题'
    with pytest.raises(n.ContractError):n.validate_structure(result,context,model)


def test_explicit_model_evidence_is_not_replaced_by_a_heading():
    fixed,context,model=repaired_case()
    fixed['mappings'][0]['evidence'][0].pop('quote_origin')
    result=n.resolve_structure(fixed,context,model)
    assert result['mappings'][0]['evidence']==fixed['mappings'][0]['evidence']
    with pytest.raises(n.ContractError):n.validate_structure(result,context,model)


def test_native_heading_recovery_cannot_authorize_an_unrelated_method_chapter():
    fixed,context,model=repaired_case()
    model['blocks']=[b for b in model['blocks'] if b['source_node_id']!='eval']
    result=n.resolve_structure(fixed,context,model)
    with pytest.raises(n.ContractError,match='named method'):
        n.validate_structure(result,context,model)


def test_locator_prompt_admits_a_source_supported_separate_evaluation_chapter():
    fixed, context, model = repaired_case()
    resolved = n.resolve_structure(fixed, context, model)
    assert n.validate_structure(resolved, context, model)
    prompt = n.structure_prompt(context)
    assert '选择该评估主章' in prompt
    assert '不能使用独立统一实验章' not in prompt
    assert '实验子章节必须属于对应研究章节' in prompt


def misplaced_experiment_case():
    data, _, model = repaired_case()
    data['declarations'][0]['method'] = 'LPVSA'
    model['sections']['exp']['title'] = '3.2.1 Low-Power Voltage Sense Amplifier'
    heading = next(b for b in model['blocks'] if b['source_node_id'] == 'eh')
    heading['text'] = model['sections']['exp']['title']
    model['blocks'].append({'block_id': 'measurement:p8', 'source_node_id': 'measurement',
        'section_id': 'exp', 'page': 8, 'block_type': 'Paragraph',
        'text': 'Experiments compare LPVSA with the baseline. The measured result is 91%.',
        'provenance': []})
    data['mappings'][0] = {'declaration_id': 'd1', 'chapter_id': 'ch',
                            'experiment_section_ids': ['exp2']}
    _, facts, _ = fixture()
    facts['chinese_abstract'] = facts['chinese_abstract'].replace('本文提出融合模型', '本文提出LPVSA融合模型')
    data['contributions'][0]['text'] = '本文提出LPVSA融合模型'
    return data, n.structure_context(facts, model), model


def test_cross_chapter_locator_recovers_unique_method_owned_experiment_from_native_source():
    data, context, model = misplaced_experiment_case()
    audit = []
    resolved = n.resolve_structure(data, context, model, scope_recoveries=audit)
    mapping = resolved['mappings'][0]
    assert (mapping['chapter_id'], mapping['experiment_section_ids']) == ('ch', ['exp'])
    assert mapping['evidence'][0]['source_node_id'] == 'eh'
    assert n.validate_structure(resolved, context, model)
    assert audit[0]['original_experiment_ids'] == ['exp2']
    assert audit[0]['witness_node_id'] == 'measurement'
    assert data['mappings'][0]['experiment_section_ids'] == ['exp2']


@pytest.mark.parametrize('english,expected', [
    ('LPVSA achieved 90.1–92.5% accuracy.', True),
    ('LPVSA achieved 90.2–92.5% accuracy.', False),
    ('LPVSA achieved 90.1–92.5 ms.', False),
    ('LPVSA is an amplifier. An unrelated model achieved 90.1–92.5%.', False),
    ('Another model surpassed LPVSA and achieved 90.1–92.5%.', False),
    ('LPVSA is the baseline and a different method achieves 90.1–92.5%.', False),
    ('LPVSA improved latency, while another method achieved 90.1–92.5%.', False),
    ('LPVSA achieved 90.1–92.5%. Another model achieved 90.1–92.5%.', False),
    ('', False),
])
def test_misplaced_method_must_be_grounded_in_the_claim_or_its_translation(english, expected):
    data, _, model = misplaced_experiment_case()
    facts = {'chinese_abstract': '本文提出融合模型，在数据集A准确率90.1∼92.5%。'}
    data['contributions'][0]['text'] = '本文提出融合模型'
    data['declarations'][0].update(text='在数据集A准确率90.1∼92.5%', number='90.1-92.5')
    context = n.structure_context(facts, model)
    result = n.resolve_structure(data, context, model, counterpart_abstract=english)
    assert result['mappings'][0]['experiment_section_ids'] == (['exp'] if expected else ['exp2'])


@pytest.mark.parametrize('case', ['ambiguous', 'no_measurement', 'wrong_token', 'forged_evidence', 'unknown_id', 'duplicate'])
def test_cross_chapter_locator_requires_unique_source_proof(case):
    data, context, model = misplaced_experiment_case()
    if case == 'ambiguous':
        model['sections']['also'] = {**model['sections']['exp'], 'section_id': 'also'}
        model['blocks'].append({**model['blocks'][-1], 'section_id': 'also'})
    elif case == 'no_measurement':
        model['blocks'][-1]['text'] = 'The proposed LPVSA is described in Figure 3.'
    elif case == 'wrong_token':
        model['blocks'][-1]['text'] = 'Experiments compare OtherLPVSA with a baseline and measure 91%.'
    elif case == 'forged_evidence':
        data['mappings'][0]['evidence'] = [{'source_node_id':'forged', 'page':8, 'quote':'X'}]
    elif case == 'duplicate':
        data['mappings'][0]['experiment_section_ids'] = ['exp2', 'exp2']
    else:
        data['mappings'][0]['experiment_section_ids'] = ['invented']
    resolved = n.resolve_structure(data, context, model)
    assert resolved['mappings'][0]['experiment_section_ids'] == data['mappings'][0]['experiment_section_ids']
    with pytest.raises(n.ContractError): n.validate_structure(resolved, context, model)
