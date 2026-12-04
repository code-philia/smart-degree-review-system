import pytest

import numeric_consistency as n


def selection_case(prose, *, anchored=True, title='3.4 本章小结', unit='%'):
    def block(node, section, page, text, kind='Paragraph', native=True):
        return {'block_id': node, 'source_node_id': node, 'section_id': section, 'page': page,
                'block_type': kind, 'text': text, 'provenance': [
                    {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                     'bbox': [20, 40, 500, 65], 'line_id': 'line-' + node}] if native else []}

    sections = {
        'ch': {'section_id': 'ch', 'title': '第3章 材料比较', 'parent_id': None},
        'exp': {'section_id': 'exp', 'title': '3.3 对比实验', 'parent_id': 'ch'},
        'summary': {'section_id': 'summary', 'title': title, 'parent_id': 'ch', 'page': 12,
                    'heading_line_ids': ['line-summary-title']},
        'other-ch': {'section_id': 'other-ch', 'title': '第4章 其它材料比较', 'parent_id': None},
        'other-summary': {'section_id': 'other-summary', 'title': '4.4 本章小结', 'parent_id': 'other-ch',
                          'page': 18, 'heading_line_ids': ['line-other-title']},
    }
    body = [
        block('decisive', 'summary', 12, prose, native=anchored),
        block('planning', 'summary', 12, '预计选取 LAB/PS 为30%的质量比作为后续试验的比例。'),
        block('prior-work', 'summary', 12, '前人研究选取 LAB/PS 为30%的质量比作为凝胶复配比例。'),
        block('different-mixture', 'summary', 12, '选取 LAB/PE 为30%的质量比作为凝胶复配比例。'),
        block('other-chapter', 'other-summary', 18, '选取 LAB/PS 为30%的质量比作为凝胶复配比例。'),
        block('comparison', 'exp', 9, '实际对比后，选取LAB/PS 为35%的质量比作为凝胶复配比例。'),
    ]
    model = {'navigation': {'version': 'native-pdf'}, 'sections': sections, 'blocks': body, 'tables': [],
             'pages': {12: {'lines': [{'id': 'line-summary-title', 'text': title}]},
                       18: {'lines': [{'id': 'line-other-title', 'text': '4.4 本章小结'}]}}}
    declaration = {'id': 'd1', 'number': '30', 'unit': unit, 'metric': '凝胶复配比例', 'method': '',
                   'text': '综合比较后，选取30%的LAB/PS 配比作为后续凝胶复配比例。'}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': ['exp']}
    return declaration, mapping, model


def test_recall_includes_native_selected_ratio_from_own_chapter():
    d, m, model = selection_case('据此选取 LAB/PS 为30%的质量比作为后续凝胶复配比例。')
    candidates, _ = n.retrieve_candidates([d], [m], model)
    assert {row['source_node_id'] for row in candidates if row['is_primary']} == {'decisive', 'comparison'}


@pytest.mark.parametrize('prose, options', [
    ('比较30%与35%的LAB/PS 配比，观察性能变化。', {}),
    ('选取 LAB/PS 为30%的质量比作为后续凝胶复配比例。', {'anchored': False}),
    ('选取 LAB/PS 为30%的质量比作为后续凝胶复配比例。', {'title': '3.4 相关研究'}),
    ('选取 LAB/PS 为30%的质量比作为后续凝胶复配比例。', {'unit': '百分点'}),
    ('选择 LAB/PS 的配方使效率提高30%作为主推方案。', {}),
])
def test_recall_cannot_use_an_unrelated_conditional_or_unbound_ratio(prose, options):
    d, m, model = selection_case(prose, **options)
    recalled, _ = n.chapter_recall_blocks(d, m, model, ['exp'])
    assert not any(row['is_primary'] for row in recalled)


def test_explicit_environmental_humidity_is_a_condition_without_hiding_observed_humidity():
    abstract = ('在30 ℃、60%相对湿度下饱和吸附量达到0.614 g·g−1。'
                '在25 ℃、80% RH 条件下测得热导率为12.0 W·m-1·K-1。'
                '取样后测得环境相对湿度为60%。')
    accepted, _ = n.numeric_candidates(abstract)
    assert [(row['value'], row.get('role')) for row in accepted if row['value'] in {'60', '80', '0.614', '12'}] == [
        ('60', 'comparison_condition'), ('0.614', None), ('80', 'comparison_condition'), ('12', None), ('60', None),
    ]


def reflection_case(prose, **options):
    d, m, model = selection_case(prose, **options)
    d.update(metric='平均反射率', text='SAMPLE 的平均反射率达到98%。', number='98')
    mapped = next(x for x in model['blocks'] if x['source_node_id'] == 'comparison')
    mapped['text'] = '另一处实测表明，SAMPLE 的平均反射率为97%。'
    return d, m, model


@pytest.mark.parametrize('prose', [
    '经过对比测试，SAMPLE 的光学性能得到改善，优于其它材料，其平均反射率高达0.98。',
    '经过对比测试，SAMPLE 的平均反射率高达98%。',
    '本研究制备的SAMPLE 兼具高达0.98 的平均反射率。',
    '本节重复测定的SAMPLE 的平均反射率为97%。',
])
def test_named_percentage_recall_passes_the_exact_subject_and_preserves_mapped_counterevidence(prose):
    d, m, model = reflection_case(prose)
    candidates, _ = n.retrieve_candidates([d], [m], model)
    assert {x['source_node_id'] for x in candidates if x['is_primary']} == {'comparison', 'decisive'}


@pytest.mark.parametrize('prose, options', [
    ('SAMPLE参加对比，OTHER 的平均反射率达到98%。', {}),
    ('预计SAMPLE 的平均反射率达到0.98。', {}),
    ('前人研究表明SAMPLE 的平均反射率达到0.98。', {}),
    ('SAMPLE 的平均反射率为0.98 dB。', {}),
    ('SAMPLE 参与对照，OTHER 的光学性能显著提升，其平均反射率为0.98。', {}),
    ('SAMPLE 的平均反射率为0.98。', {'anchored': False}),
])
def test_named_percentage_recall_rejects_unowned_or_unmeasured_values(prose, options):
    d, m, model = reflection_case(prose, **options)
    recalled, _ = n.chapter_recall_blocks(d, m, model, ['exp'])
    assert not any(row['is_primary'] for row in recalled)

def recommended_portfolio_case(paragraph, title='3.4 本章小结'):
    declaration, mapping, model = selection_case(paragraph, title=title)
    declaration.update(number='70.66', unit='', metric='替代效益', method='', text='替代效益70.66')
    declaration['source_context'] = ('综合排序后，选出由17项任务组成的推荐方案，预算3410万元、'
                                     '人员889人、替代效益70.66、协调水平69.59、贴近度0.7147。')
    mapped = next(block for block in model['blocks'] if block['source_node_id'] == 'comparison')
    mapped['text'] = '另一个方案的替代效益为71.5。'
    return declaration, mapping, model


@pytest.mark.parametrize('title', ['3.4 本章小结', '3.4 多目标求解方案对比'])
def test_recall_uses_multiple_matching_fields_to_find_the_recommended_portfolio(title):
    d, m, model = recommended_portfolio_case(
        '入选组合的预算是3410万元，人员投入889人。替代效益为70.66，贴近度为0.7147。', title)
    candidates, _ = n.retrieve_candidates([d], [m], model)
    assert {row['source_node_id'] for row in candidates if row['is_primary']} == {'decisive', 'comparison'}


@pytest.mark.parametrize('paragraph', [
    '另一项目有替代效益70.66，但其他预算和用工不同。',
    '预计选用预算3410万元、人员投入889人的规划方案，替代效益达到70.66。',
])
def test_recall_requires_a_reported_portfolio_and_same_source_fields(paragraph):
    d, m, model = recommended_portfolio_case(paragraph)
    recalled, _ = n.chapter_recall_blocks(d, m, model, ['exp'])
    assert not any(row['is_primary'] for row in recalled)
