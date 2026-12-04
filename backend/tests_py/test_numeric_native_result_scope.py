import numeric_consistency as n
import pytest
from test_numeric_measured_size_scope import _case


@pytest.mark.parametrize('source,expected', [
    ('通过300–2500 nm光谱统计，比较可见光与近红外区的反射和透射特征。', {'300', '2500'}),
    ('通过300–2500 nm光谱测量，低透射样品在约810 nm和875 nm后转为高透射。', {'300', '2500'}),
    ('光谱分析显示，透射峰由300 nm移至2500 nm。', set()),
])
def test_only_optical_acquisition_band_is_a_comparison_condition(source, expected):
    candidates, _ = n.numeric_candidates(source)
    assert {item['value'] for item in candidates if item.get('role') == 'comparison_condition'} == expected


def test_reported_fit_scores_and_conductance_keep_the_result_values():
    source = '三种模型测试 R² 分别达到\n0.9774、0.9927 和 0.9948，优化得到 1.2551×10⁻¹⁰ W/K 的最大热导。'
    candidates, _ = n.numeric_candidates(source)
    assert {row['value']: row.get('unit') for row in candidates} == {
        '0.9774': None, '0.9927': None, '0.9948': None, '0.00000000012551': 'W/K',
    }
    assert n.numeric_values('1.2551×10⁻¹⁰ W/K') == {'0.00000000012551'}


@pytest.mark.parametrize('other_dimensions, bound', [('三维、四维和五维', False), ('五维、六维和七维', True)])
def test_model_fit_scope_needs_the_same_labeled_result_series(other_dimensions, bound):
    abstract = '五维、六维和七维模型的测试 R² 分别达到0.93、0.95和0.99。'
    body = f'实验显示，{other_dimensions}模型的测试 R² 分别为0.93、0.95和0.99。'
    model, _, structure, block, other = _case(body)
    context = n.structure_context({'chinese_abstract': abstract}, model)
    span = context['abstract_spans'][0]
    structure['contributions'] = [{'id': 'c1', 'abstract_span_id': span['id'], 'text': abstract}]
    structure['declarations'] = [{
        'id': 'd1', 'contribution_id': 'c1', 'abstract_span_id': span['id'], 'text': abstract,
        'number': '0.93', 'unit': '', 'metric': '测试R²', 'comparison': 'absolute', 'condition': '五维',
    }]
    structure['mappings'] = [{
        'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': [other['section_id']],
        'evidence': [{'source_node_id': other['source_node_id'], 'page': other['page'], 'quote': other['text']}],
    }]
    actions = n._bind_model_fit_chapters(structure, context, model)
    assert bool(actions) is bound
    if bound:
        assert structure['mappings'][0]['experiment_section_ids'] == [block['section_id']]


@pytest.mark.parametrize('body,expected', [
    ('实验以一半最大透射率作为光谱转换点，T50 分别为 705 nm 和 740 nm。', {'705', '740'}),
    ('实验以一半最大透射率作为光谱转换点，T50 分别为 705 nm 和 745 nm。', set()),
    ('实验仪器的入射波长分别为 705 nm 和 740 nm。', set()),
])
def test_native_reported_transition_recovers_only_matching_optical_pair(body, expected):
    model, _, structure, block, _ = _case(body)
    context = n.structure_context({'chinese_abstract': '两种样品在约 705 nm 和 740 nm 后转为近红外高透射。'}, model)
    for key in ('declarations', 'mappings', 'contributions'):
        structure[key] = []
    actions = n._recover_native_optical_transitions(structure, context, model)
    assert {item['number'] for item in structure['declarations']} == expected
    assert len(actions) == len(expected)
    assert all(row['evidence'][0]['source_node_id'] == block['source_node_id'] for row in structure['mappings'])


@pytest.mark.parametrize('title,paragraph,supported', [
    ('4.1.1 浓度水平与波动特征', '两厂进水的年度均值分别为116.99±28.39 ng/L和123.62±34.42 ng/L。', True),
    ('4.6.4 出厂水水平', '水厂出厂水的年度均值为106.77±17.48 ng/L，浓度范围为74.98–139.17 ng/L。', True),
    ('5.2.4 初始浓度与吸附等温线', '拟合饱和吸附量为605.5 μg/g，即0.61 mg/g。', True),
    ('2.4.1 反射率特征', '四种样品的近红外平均反射率为35.73%–38.51%。', True),
    ('4.1.1 浓度水平与波动特征', '预计两厂进水的年度均值分别为116.99±28.39 ng/L和123.62±34.42 ng/L。', False),
    ('5.2.4 初始浓度与吸附等温线', '试剂产品说明书规定饱和吸附量须达到0.61 mg/g。', False),
    ('2.4.1 反射率特征', '前人研究报告近红外平均反射率为38.51%。', False),
])
def test_native_topical_sections_need_authored_relevant_measurements(title, paragraph, supported):
    model, _, _, block, _ = _case(paragraph)
    section = model['sections']['measurement']
    section.update(title=title, parent_id='ch')
    for line in model['pages'][section['page']]['lines']:
        if line['id'] in section['heading_line_ids']:
            line['text'] = title
    result = n.experimental_support(model, 'measurement')
    assert bool(result) is supported
    if supported:
        assert result[0]['source_node_id'] == block['source_node_id']


@pytest.mark.parametrize('abstract_method, body, expected', [
    ('', '验证所得平均回收率为90.2%至123.9%，符合方法学要求。', True),
    ('使用XRX-100质谱。', '验证所得平均回收率为90.2%至123.9%，符合方法学要求。', False),
    ('', '验证所得回收率为80.1%至116.7%。文献报道的回收率为90.2%至123.9%。', False),
    ('', '实测选择率为90.2%至123.9%。', False),
])
def test_only_unstated_instrument_can_be_repaired_from_same_native_metric(abstract_method, body, expected):
    model, _, structure, block, _ = _case(body)
    section = model['sections']['measurement']
    section['title'] = '3.2.2 加标回收率验证'
    for line in model['pages'][section['page']]['lines']:
        if line['id'] in section['heading_line_ids']:
            line['text'] = section['title']
    context = n.structure_context({'chinese_abstract': abstract_method+'加标样品平均回收率为90.2%~123.9%。'}, model)
    source = context['abstract_spans'][-1]
    structure['contributions'] = [{'id':'c1','abstract_span_id':source['id'],'text':source['text']}]
    structure['declarations'] = [{
        'id':'d1','contribution_id':'c1','abstract_span_id':source['id'],'text':source['text'],
        'number':'90.2~123.9','unit':'%','metric':'平均回收率','comparison':'range','condition':'',
        'dataset':'','method':'XRX-100','baseline':'',
    }]
    structure['mappings'] = [{'declaration_id':'d1','chapter_id':'ch','experiment_section_ids':['measurement'],
                              'evidence':[{'quote':block['text'],'page':block['page'],'source_node_id':block['source_node_id']}]}]
    recovered, _, unresolved, _ = n.recover_structure_subset([structure], context, model)
    assert bool(recovered['declarations']) is expected
    assert bool(unresolved) is not expected
    if expected:
        assert recovered['declarations'][0]['method'] == ''
        assert recovered['mappings'][0]['evidence'][0]['source_node_id'] == block['source_node_id']


def test_native_optical_table_establishes_result_scope_without_prose_percent_markers():
    model, _, _, block, _ = _case('本文分别分析光谱统计量。')
    section = model['sections']['measurement']
    section.update(title='2.4.3 光谱统计特征',parent_id='ch')
    for line in model['pages'][section['page']]['lines']:
        if line['id'] in section['heading_line_ids']:
            line['text']=section['title']
    block['block_type']='Caption'
    block['text']='表2-4 四种试样的反射率与透射率统计'
    matrix = [['试样','R_NIR/%','T_vis/%'],['D1','35.73','76.41'],['D2','38.51','77.82']]
    table={'section_id':'measurement','page':block['page'],'caption':block['text'],
           'source_node_ids':[block['source_node_id']],'native_cells_grounded':True,'reliability':'reliable',
           'limitations':[],'matrix':matrix,'row_count':len(matrix),'column_count':len(matrix[0])}
    model['tables']=[table]
    assert n.experimental_support(model,'measurement')[0]['source_node_id']==block['source_node_id']
    table['native_cells_grounded']=False
    assert not n.experimental_support(model,'measurement')


@pytest.mark.parametrize('matched', [True, False])
def test_native_paired_concentration_repairs_scope_only_for_same_measured_series(matched):
    model, _, structure, witness, other = _case('第一水厂出厂水的年度均值为106.77±17.48 ng/L。')
    model['sections']['measurement']['title']='4.6.4 出厂水水平'
    for line in model['pages'][witness['page']]['lines']:
        if line['id'] in model['sections']['measurement']['heading_line_ids']:
            line['text']=model['sections']['measurement']['title']
    if not matched:
        witness['text']='第一水厂进水的年度均值为106.77±17.48 ng/L。'
    abstract='第一水厂出水的年度均值为106.77±17.48 ng/L。'
    context=n.structure_context({'chinese_abstract':abstract},model)
    source=context['abstract_spans'][0]
    structure['contributions']=[{'id':'c1','abstract_span_id':source['id'],'text':source['text']}]
    structure['declarations']=[{'id':'d1','contribution_id':'c1','abstract_span_id':source['id'],
        'text':source['text'],'number':'106.77±17.48','unit':'ng/L','metric':'出水年均值','comparison':'absolute',
        'condition':'第一水厂','dataset':'','method':'','baseline':''}]
    structure['mappings']=[{'declaration_id':'d1','chapter_id':'ch','experiment_section_ids':['composition'],
        'evidence':[{'source_node_id':other['source_node_id'],'page':other['page'],'quote':other['text']}]}]
    recovered,_,unresolved,_=n.recover_structure_subset([structure],context,model)
    assert bool(recovered['declarations']) is matched
    assert bool(unresolved) is not matched
    if matched:
        assert recovered['mappings'][0]['experiment_section_ids']==['measurement']
        assert not n._uncovered_structure_candidates(recovered['declarations'], context)
