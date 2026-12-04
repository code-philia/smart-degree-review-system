from pathlib import Path
import sys
from unittest.mock import patch
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import run_bilingual_semantic_lint as lint

def facts():
    return {'chinese_keywords':{'values':['图数据库','不定跳路径'],'text':'图数据库，不定跳路径'},
            'english_keywords':{'values':['Graph Database','Recursive Path'],'text':'Graph Database, Recursive Path'},
            'chinese_abstract':'本文研究不定跳路径。','english_abstract':'We study variable-length paths.',
            'terminology_context':[{'quote':'递归路径查询（Recursive Path Query）的路径长度不定。','page_number':27}],
            'locations':{}}

def pair(zh,en,match=True):
    return {'chinese':zh,'english':en,'match':match,'reason':'本篇定义对应同一研究对象' if match else '两个概念指不同研究对象'}

def run_with(review):
    initial={'outcome':'inconsistent','summary':'初审认为译法不同','pairs':[]}
    with patch.object(lint,'request_json',side_effect=[(initial,{'input_tokens':1,'output_tokens':1}),
                                                   (review,{'input_tokens':2,'output_tokens':2})]) as request:
        result=lint._run_semantic_rule({},facts(),'bilingual_keywords_correspondence_check')
    return result,request

def test_keyword_mismatch_gets_context_and_independent_evidence_review():
    review={'outcome':'consistent','summary':'两侧概念对应','pairs':[pair('图数据库','Graph Database'),pair('不定跳路径','Recursive Path')],
            'missing_chinese':[],'missing_english':[]}
    result,request=run_with(review)
    assert request.call_count==2
    assert '递归路径查询（Recursive Path Query）' in request.call_args_list[1].args[0][0]['content']
    assert result['outcome']=='passed' and result['findings']==[]
    assert result['model_usage']=={'input_tokens':3,'output_tokens':3}

def test_review_cannot_claim_pass_without_covering_both_keyword_lists():
    review={'outcome':'consistent','summary':'对应关系尚不能全部确认','pairs':[pair('图数据库','Graph Database')],
            'missing_chinese':[],'missing_english':[]}
    result,_=run_with(review)
    assert result['outcome']=='inconclusive'
    assert result['findings']==[]

def test_genuine_keyword_concept_conflict_still_alarms():
    review={'outcome':'inconsistent','summary':'两侧第二个关键词指不同的研究对象',
            'pairs':[pair('图数据库','Graph Database'),pair('不定跳路径','Recursive Path',False)],
            'missing_chinese':[],'missing_english':[]}
    result,_=run_with(review)
    assert result['outcome']=='issues_found' and len(result['findings'])==1


@pytest.mark.parametrize('real_difference', [False, True])
def test_known_equivalent_keywords_override_format_and_word_order_only(real_difference):
    left = ['自动化机器学习', '算法受控优化', '语言模型接口']
    right = ['auto-mated machine learning', 'controlled algorithm optimization',
             'language-model interfaces' if not real_difference else 'vision-model interfaces']
    f = {'chinese_keywords': {'values': left}, 'english_keywords': {
        'values': right, 'match_values': ['automated machine learning', *right[1:]]},
        'locations': {}}
    review = {
        'outcome': 'inconsistent', 'summary': '拼写及语序存在差异。',
        'pairs': [
            {**pair(left[0], 'automated machine learning', False), 'reason': '换行连字符疑似造成拼写错误。'},
            {**pair(left[1], right[1], False), 'reason': '语序侧重点不同，存在概念冲突。'},
            {**pair(left[2], right[2], not real_difference), 'reason': '视觉模型与语言模型指不同模型。'},
        ],
        'missing_chinese': [], 'missing_english': [left[0]],
    }
    initial = {'outcome': 'inconsistent', 'summary': '初审', 'pairs': [pair(left[1], right[1])]}
    with patch.object(lint, 'request_json', side_effect=[(initial, {}), (review, {})]):
        result = lint._run_semantic_rule({}, f, 'bilingual_keywords_correspondence_check')
    confirmed = result['params']['review']['pairs']
    assert [(row['chinese'], row['english'], row['match']) for row in confirmed] == [
        (left[0], right[0], True), (left[1], right[1], True), (left[2], right[2], not real_difference)]
    assert result['params']['review']['missing_english'] == []
    assert result['outcome'] == ('issues_found' if real_difference else 'passed')
    if real_difference:
        assert '视觉模型与语言模型' in result['findings'][0]['message']
        assert '语序' not in result['findings'][0]['message']
    else:
        assert result['findings'] == []

def test_missing_keyword_still_alarms():
    review={'outcome':'inconsistent','summary':'英文缺少不定跳路径对应项','pairs':[pair('图数据库','Graph Database')],
            'missing_chinese':['Recursive Path'],'missing_english':['不定跳路径']}
    result,_=run_with(review)
    assert result['outcome']=='issues_found'

def test_explicit_missing_term_can_have_a_null_counterpart_pair():
    f=facts();f['english_keywords']['values']=['Graph Database']
    review={'outcome':'inconsistent','summary':'英文缺少不定跳路径对应项',
            'pairs':[pair('图数据库','Graph Database'),pair('不定跳路径',None,False)],
            'missing_chinese':[],'missing_english':['不定跳路径']}
    with patch.object(lint,'request_json',side_effect=[({'outcome':'inconsistent','summary':'初审'},{}),(review,{})]):
        result=lint._run_semantic_rule({},f,'bilingual_keywords_correspondence_check')
    assert result['outcome']=='issues_found'

def test_untraceable_reviewed_terms_cannot_make_a_pass():
    review={'outcome':'consistent','summary':'对应关系尚不能全部确认','pairs':[pair('图数据库','Graph Database'),pair('不定跳路径','Variable-Length Path')],
            'missing_chinese':[],'missing_english':[]}
    result,_=run_with(review)
    assert result['outcome']=='inconclusive'

def test_review_cannot_change_hyphens_or_word_boundaries_in_source_terms():
    f=facts();f['english_keywords']['values']=['Graph Database','Re-sign']
    review={'outcome':'consistent','summary':'对应关系尚不能全部确认',
            'pairs':[pair('图数据库','Graph Database'),pair('不定跳路径','Resign')],
            'missing_chinese':[],'missing_english':[]}
    with patch.object(lint,'request_json',side_effect=[({'outcome':'inconsistent','summary':'初审'},{}),(review,{})]):
        result=lint._run_semantic_rule({},f,'bilingual_keywords_correspondence_check')
    assert result['outcome']=='inconclusive'

@pytest.mark.parametrize('outcome',[None,'INCONCLUSIVE',' inconclusive ','unexpected'])
def test_unknown_or_inconclusive_review_outcomes_never_turn_into_a_pass(outcome):
    review={'outcome':outcome,'summary':'对应关系尚不能全部确认',
            'pairs':[pair('图数据库','Graph Database'),pair('不定跳路径','Recursive Path')],
            'missing_chinese':[],'missing_english':[]}
    result,_=run_with(review)
    assert result['outcome']=='inconclusive'

@pytest.mark.parametrize('reason',[{},[],True])
def test_nontext_review_reason_is_not_verified_evidence(reason):
    row=pair('不定跳路径','Recursive Path');row['reason']=reason
    review={'outcome':'consistent','summary':'对应关系尚不能全部确认',
            'pairs':[pair('图数据库','Graph Database'),row],'missing_chinese':[],'missing_english':[]}
    result,_=run_with(review)
    assert result['outcome']=='inconclusive'

def test_bulleted_english_contribution_starts_its_own_sentence():
    sentences=lint._abstract_sentences('This improves spatial signal transmission.\n• Fine-grained Sensing: RF signals are weak.')
    assert sentences==['This improves spatial signal transmission.','• Fine-grained Sensing: RF signals are weak.']

@pytest.mark.parametrize('gap', [' ', '\n'])
def test_numbered_abstract_item_keeps_its_source_body(gap):
    body = 'Surface tests measured 1.5 V at 3.2 amperes.'
    item = f'3.{gap}{body}'
    assert lint._abstract_sentences(f'The prior evaluation was stable.\n{item} Another result followed.') == [
        'The prior evaluation was stable.', item, 'Another result followed.',
    ]


def test_abstract_ignores_item_number_without_a_connected_statement():
    assert lint._abstract_sentences('The first result was clear.\n3.\n\nAnother paragraph is separate.\n4.') == [
        'The first result was clear.', 'Another paragraph is separate.',
    ]


def test_context_cannot_replace_missing_abstract_information():
    f=facts()
    prompt=lint.prompt_for('bilingual_keywords_correspondence_check',f)
    assert '递归路径查询（Recursive Path Query）' in prompt
    assert '正文' in prompt and '术语' in prompt
