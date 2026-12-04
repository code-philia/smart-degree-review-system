"""Native benchmark maxima bind the metric, comparator and measured result."""
import pytest

from numeric_statistical_evidence import conservative_guard


def _block(node_id, section, page, text):
    return {'block_id': node_id, 'source_node_id': node_id, 'block_type': 'Paragraph',
            'section_id': section, 'page': page, 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'line_id': f'p{page - 1}-b1-l0', 'bbox': [50, 80, 470, 130]}]}


def _case(metric, number, unit, method, baseline, body, summary, condition=''):
    measured = _block('measurement', 'result', 111, body)
    united = _block('summary', 'summary', 119, summary)
    model = {'sections': {'chapter': {'parent_id': None, 'title': '实验'},
                          'result': {'parent_id': 'chapter', 'title': '3.7.2 实验结果'},
                          'summary': {'parent_id': 'chapter', 'title': '3.9 本章小结', 'page': 119,
                                      'heading_line_ids': ['native-summary']}},
             'navigation': {'version': 'test'},
             'pages': {119: {'lines': [{'id': 'native-summary', 'text': '3.9 本章小结'}]}},
             'blocks': [measured, united]}
    if baseline == '完整预填充计算':
        model['blocks'].append(_block('setup', 'chapter', 110, '无缓存方式不复用KV缓存，为全部上下文词元执行完整的预填充计算。'))
    if baseline == '现有磁盘学习型索引':
        model['blocks'].extend([
            _block('setup-group', 'chapter', 110, '比较对象包括面向整数键的磁盘学习型索引'),
            _block('setup-names', 'chapter', 110, '（Hybrid-PGM-Disk、AULID）以及其他索引。'),
        ])
    declaration = {'id': 'd1', 'metric': metric, 'unit': unit, 'number': number, 'method': method,
                   'baseline': baseline, 'condition': condition, 'dataset': '', 'comparison': 'relative',
                   'text': f'{method} 的{metric}最高为{number}{unit}。'}
    row = {'declaration_id': 'd1', 'status': 'consistent', 'reason': '已核对测试结果', 'declaration': declaration,
           'evidence': [{'block_id': 'measurement', 'source_node_id': 'measurement', 'section_id': 'result',
                         'page': 111, 'quote': body}]}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'chapter', 'experiment_section_ids': ['result']}
    return row, measured, united, model, mapping


@pytest.mark.parametrize(('metric', 'number'), [('端到端时延降低比例', '55'), ('峰值吞吐量提升比例', '121')])
def test_paired_metric_maxima_share_explicit_method_and_baseline_in_summary(metric, number):
    row, _, _, model, mapping = _case(
        metric, number, '%', 'PrepCache', '未缓存管线',
        'PrepCache 将端到端时延降低44%，并将峰值吞吐量提升88%。'
        '在表格机器学习的五个数据集中，MovieLens 上的收益最大（时延降低55%、吞吐量提升121%）。',
        '实验表明PrepCache 相较于原始未缓存管线可将端到端时延最多降低55%，将峰值吞吐量最多提升121%。')

    assert conservative_guard([row], model=model, mappings=[mapping]) == []
    assert row['status'] == 'consistent'
    proof, = row['statistical_evidence']
    assert proof['summary']['page'] == 119 and proof['measurement']['page'] == 111


@pytest.mark.parametrize(('number', 'baseline'), [('42.1', '非推测式缓存基线'), ('68.9', '完整预填充计算')])
def test_latency_maximum_stays_bound_to_its_matching_comparator(number, baseline):
    row, _, _, model, mapping = _case(
        '端到端首词元时延降低比例', number, '%', 'RAGPrefetch', baseline,
        '与无缓存方式相比，RAGPrefetch 将端到端首词元时延最多降低68.9%；与非推测式的位置无关缓存基线相比，最多降低42.1%。',
        'RAGPrefetch 将端到端首词元时延相较非推测式的位置无关缓存基线最多降低42.1%，相较完整预填充计算最多降低68.9%。')

    assert conservative_guard([row], model=model, mappings=[mapping]) == []
    assert row['status'] == 'consistent'


@pytest.mark.parametrize(('metric', 'number', 'unit', 'baseline', 'body', 'summary', 'condition'), [
    ('吞吐量提升倍数', '17', '倍', '现有磁盘学习型索引',
     'DIndex 在六个负载上取得了更高的吞吐量，相比B+树最多提升50%，最高可达Hybrid-PGM-Disk 的17倍。',
     'DIndex 的吞吐量最高可达现有磁盘学习型索引的17倍，索引大小最多减少99%。', ''),
    ('索引空间减少比例', '99', '%', '', '与LITS-D 相比，DIndex 的索引大小减少了99%。',
     'DIndex 的吞吐量最高可达现有磁盘学习型索引的17倍，索引大小最多减少99%。', ''),
    ('吞吐量提升倍数', '2.1', '倍', 'InnoDB',
     '在64线程下，DIndex 的吞吐量达到InnoDB 的2.1倍。',
     '集成到MySQL 后，DIndex 在TPC-C 基准测试中的吞吐量最高可达InnoDB 的2.1倍。', '集成至MySQL后，相较于InnoDB'),
])
def test_index_effects_require_typed_metric_and_explicit_summary_maximum(metric, number, unit, baseline, body, summary, condition):
    row, _, _, model, mapping = _case(metric, number, unit, 'DIndex', baseline, body, summary, condition)

    assert conservative_guard([row], model=model, mappings=[mapping]) == []
    assert row['status'] == 'consistent'


def test_subcase_maximum_does_not_override_higher_result_against_same_baseline():
    row, _, _, model, mapping = _case(
        '吞吐量提升比例', '53', '%', 'DIndex', 'B+树',
        '在单线程、256字节配置下，DIndex 的吞吐量比B+树最多高53%。'
        '在并发负载下，DIndex 比B+树的吞吐量最高提升69%。',
        'DIndex 的吞吐量相比B+树最高提升53%。DIndex 在并发负载下相比B+树的吞吐量最高提升69%。',
        '相较于B+树')

    assert conservative_guard([row], model=model, mappings=[mapping])
    assert row['status'] == 'inconclusive'


@pytest.mark.parametrize('same_section', [True, False])
def test_measurement_method_can_continue_only_from_the_verified_previous_page(same_section):
    row, _, _, model, mapping = _case(
        '吞吐量提升倍数', '17', '倍', 'DIndex', '现有磁盘学习型索引',
        'dex 的吞吐量最高可达Hybrid-PGM-Disk 的17倍。DIndex 减少了查找开销。',
        'DIndex 的吞吐量最高可达现有磁盘学习型索引的17倍。')
    preceding = _block('page-turn', 'result' if same_section else 'chapter', 110, '在相同测试条件下，DIn-')
    preceding['block_type'] = 'Caption'
    preceding['provenance'][0]['bbox'] = [50, 682, 470, 704]
    footer = _block('footer', 'result', 110, '44')
    model['blocks'][0:0] = [preceding, footer]
    model['pages'][110] = {'height': 800}

    limitations = conservative_guard([row], model=model, mappings=[mapping])

    if same_section:
        assert not limitations and row['status'] == 'consistent'
        proof, = row['statistical_evidence']
        assert proof['measurement']['method_continuation'] == {'block_id': 'page-turn', 'page': 110}
    else:
        assert limitations and row['status'] == 'inconclusive'


@pytest.mark.parametrize('defect', ['wrong_axis', 'wrong_direction', 'wrong_baseline', 'wrong_condition',
                                    'uncited_number', 'other_chapter', 'summary_unbound', 'no_maximum',
                                    'wrong_body_baseline', 'different_summary_method', 'different_summary_method_same_clause_group',
                                    'different_measurement_method'])
def test_performance_guard_preserves_scope_and_evidence_limits(defect):
    row, measured, summary, model, mapping = _case(
        '端到端首词元时延降低比例', '42.1', '%', 'RAGPrefetch', '非推测式缓存基线',
        'RAGPrefetch 相比非推测式缓存基线将端到端首词元时延降低42.1%。',
        'RAGPrefetch 相较非推测式缓存基线将端到端首词元时延最多降低42.1%。')
    if defect == 'wrong_axis':
        summary['text'] = summary['text'].replace('端到端首词元时延', '吞吐量')
    elif defect == 'wrong_direction':
        summary['text'] = summary['text'].replace('降低', '提升')
    elif defect == 'wrong_baseline':
        summary['text'] = summary['text'].replace('非推测式缓存基线', '完整预填充计算')
    elif defect == 'wrong_condition':
        row['declaration']['condition'] = '并发128'
    elif defect == 'uncited_number':
        measured['text'] = 'RAGPrefetch 进行了测试。' + measured['text']
        row['evidence'][0]['quote'] = 'RAGPrefetch 进行了测试。'
    elif defect == 'other_chapter':
        model['sections']['summary']['parent_id'] = 'unrelated'
    elif defect == 'summary_unbound':
        model['pages'][119]['lines'] = []
    elif defect == 'wrong_body_baseline':
        measured['text'] = measured['text'].replace('非推测式缓存基线', '完整预填充计算')
        row['evidence'][0]['quote'] = measured['text']
    elif defect == 'different_summary_method':
        summary['text'] = 'RAGPrefetch 完成了对比；' + summary['text'].replace('RAGPrefetch', 'OtherMethod')
    elif defect == 'different_summary_method_same_clause_group':
        summary['text'] = 'RAGPrefetch 完成了对比，' + summary['text'].replace('RAGPrefetch', 'OtherMethod')
    elif defect == 'different_measurement_method':
        measured['text'] = 'RAGPrefetch 完成了对比。' + measured['text'].replace('RAGPrefetch', 'OtherMethod')
        row['evidence'][0]['quote'] = measured['text']
    else:
        summary['text'] = summary['text'].replace('最多', '')

    assert conservative_guard([row], model=model, mappings=[mapping])
    assert row['status'] == 'inconclusive'
