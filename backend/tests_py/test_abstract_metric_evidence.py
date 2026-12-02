import pytest

from paper_compiler.abstract_metric_evidence import generic_metric_context, metric_evidence


def test_pipeline_effect_searches_all_sentences_and_preserves_original_indices():
    result = metric_evidence('可能增大流水线启动间隔', [
        'Loop-carried dependencies constrain pipelining and parallel execution.',
        'As a result, more clock cycles between consecutive starts are required.',
        'The initiation interval is shorter.',
        'We measure the initiation interval.',
        'The pipeline initiation interval may increase.',
        'The addition uses fewer cycles between successive iteration starts.',
    ], 'from_chinese')
    assert result['metric'] == 'initiation_interval'
    assert result['direction'] == 'increase'
    assert result['supporting_indices'] == [2, 5]
    assert result['opposing_indices'] == [3, 6]
    assert result['other_metric_indices'] == [4]


@pytest.mark.parametrize('source,target', [
    ('The initiation interval may become longer.', '这一限制会延长流水线启动间隔。'),
    ('Additional cycles between successive starts are required.', '相邻两次启动之间的时钟周期数增加。'),
    ('The average latency decreases.', '平均延迟降低。'),
    ('The error rate may drop.', '错误率可能下降。'),
    ('The new implementation reduces memory usage.', '新实现降低了内存占用。'),
    ('Improved classification accuracy.', '分类准确率有所提高。'),
])
def test_reverse_direction_and_other_indicators(source, target):
    result = metric_evidence(source, [target], 'from_english')
    assert result and result['supporting_indices'] == [1]


def test_opposite_negated_ambiguous_and_unrelated_measurements():
    terms = ['We did not increase the initiation interval.',
             'The initiation interval does not increase.',
             'The interval may be extended.',  # the type of interval is unknown
             'Phase II increased the number of pipeline operators.',
             'Although throughput increased, the initiation interval was measured.',
             'The initiation interval increases in one trial and decreases in another.',
             'The initiation interval did not decrease.']
    result = metric_evidence('流水线启动间隔可能增大', terms, 'from_chinese')
    assert result['supporting_indices'] == []
    assert result['opposing_indices'] == [1, 2]
    assert result['other_metric_indices'] == [5, 6, 7]


def test_object_and_method_identity_are_not_interchangeable():
    terms = ['Method B increases throughput.', 'Method A increases throughput.',
             'Method B increases throughput whereas method A reduces workload.',
             'Throughput increases.', 'Method A and method B both increase throughput.']
    evidence = metric_evidence('方法A增加吞吐量', terms, 'from_chinese')
    assert evidence['supporting_indices'] == [2]
    assert evidence['opposing_indices'] == []
    assert evidence['other_metric_indices'] == [1, 3, 4, 5]
    stages = metric_evidence('推理延迟降低', ['Training latency drops.', 'Inference latency drops.'], 'from_chinese')
    assert stages['supporting_indices'] == [2]
    assert stages['other_metric_indices'] == [1]


@pytest.mark.parametrize('source', ['可能限制流水线', '启动间隔', '没有缩短启动间隔',
                                   '吞吐量增大且延迟降低', 'Phase II becomes longer.'])
def test_unknown_negated_or_multimetric_source_defers_to_semantic_review(source):
    assert metric_evidence(source, [], 'from_chinese') is None


def test_missing_lexical_match_does_not_diagnose_an_omission():
    result = metric_evidence('流水线启动间隔增大。', [
        'Another iteration cannot start until an extra clock tick has elapsed.',
    ], 'from_chinese')
    assert result['supporting_indices'] == result['opposing_indices'] == result['other_metric_indices'] == []


def test_metric_qualifiers_negated_results_and_named_method_contexts():
    e = metric_evidence('方法甲增加分类准确率', [
        'Method B achieves higher classification accuracy.',
        'Method A achieves higher prediction accuracy.',
        'Method A achieves higher classification accuracy.',
        'Higher classification accuracy was not observed with method A.',
        'Whether method A increases classification accuracy is unclear.',
    ], 'from_chinese')
    assert (e['supporting_indices'], e['opposing_indices'], e['other_metric_indices']) == ([3], [4], [1, 2, 5])


def test_scoped_abbreviations_and_reduced_memory_consume_real_metric_terms():
    e = metric_evidence('流水线启动间隔增加', [
        'The pipeline initiation interval (II) increases.',
        'Phase II increases performance.',
        'An increase in the pipeline II was measured.',
        'The model prevents an increase in the initiation interval.',
        'The pipeline initiation interval may not be any shorter.',
    ], 'from_chinese')
    assert (e['supporting_indices'], e['opposing_indices'], e['other_metric_indices']) == ([1, 3], [4], [5])
    e = metric_evidence('减少内存占用', ['A reduction in memory usage was measured.'], 'from_chinese')
    assert e['supporting_indices'] == [1]


def test_relative_delay_improvement_checks_actor_comparison_measure_and_exact_range():
    source = '与基线路由方案相比，ADR 可将端到端时延降低20-30%'
    en = ['ADR improves end-to-end latency by 20–30% compared to other routing schemes.',
          'ADR improves end-to-end latency by 19–22% compared to other routing schemes.',
          'CLB improves end-to-end latency by 20–30% compared to other routing schemes.',
          'ADR increases end-to-end latency by 20–30% compared to other routing schemes.',
          'ADR improves end-to-end latency by 20–30%.',
          'ADR improves end-to-end latency to 20–30% compared to other routing schemes.',
          'ADR improves end-to-end latency while packets fall by 20–30% compared to other routing schemes.',
          'ADR improves training latency by 20–30% compared to other routing schemes.']
    e = metric_evidence(source, en, 'from_chinese')
    assert e['supporting_indices'] == [1] and e['opposing_indices'] == [4]
    assert e['other_metric_indices'] == [2, 3, 5, 6, 7, 8]


def test_quantified_end_to_end_delay_and_latency_in_both_directions():
    z = 'CLB 可将端到端时延降低19-22%'
    en = 'Experiments show that CLB reduces end-to-end latency by 19–22% while improving load distribution.'
    assert metric_evidence(z, [en], 'from_chinese')['supporting_indices'] == [1]
    assert metric_evidence(en, [z], 'from_english')['supporting_indices'] == [1]


def test_parallel_percentage_list_requires_each_metric_value_and_shared_direction():
    z = 'QRF 可将端到端时延降低11-15%，抖动降低25-28%，丢包率降低5-18%'
    en = ('Compared with other routing approaches, QRF achieves reductions of '
          '11-15% in end-to-end delay, 25–28% in jitter, and 5–18% in packet loss.')
    e = metric_evidence(z, [en, en.replace('25–28%', '5–18%').replace('5–18% in packet loss', '25–28% in packet loss'),
                            en.split(', and ')[0], en.replace('QRF', 'CLB'),
                            en.replace('and 5–18% in packet loss', 'but packet loss increases by 5–18%'),
                            en.replace('packet loss', 'packet retransmission')], 'from_chinese')
    assert e['supporting_indices'] == [1]
    assert e['opposing_indices'] == []
    assert e['other_metric_indices'] == [2, 3, 4, 5, 6]
    assert metric_evidence(en, [z, '与其他路由方法相比，' + z], 'from_english')['supporting_indices'] == [2]


def test_quantitative_evidence_retracted_in_the_same_sentence_defers_to_review():
    src = 'CLB 可将端到端时延降低19-22%'
    base = 'CLB reduces end-to-end latency by 19–22%'
    e = metric_evidence(src, [base + ', but this reduction was not actually observed.',
                              base + ', but packet loss was not observed.'], 'from_chinese')
    assert e['other_metric_indices'] == [1] and e['supporting_indices'] == [2]
    reverse = metric_evidence(base, [src + '，但该降幅并未实际观测到。', src], 'from_english')
    assert reverse['other_metric_indices'] == [1] and reverse['supporting_indices'] == [2]


@pytest.mark.parametrize('quote', [
    'At the operator level, loop- carried dependencies constrain pipelining and parallel execution, requiring dependence anal- ysis, loop transformations, and hardware mapping at different abstraction levels.',
    'At the operator level, loop-carried dependencies constrain pipelining and parallel execution, requiring dependence anal-ysis, loop transformations, and hardware mapping at different abstraction levels.',
    'Data dependencies can limit pipeline execution.',
    'Pipelining is constrained by data dependencies.',
    '在算子层面，循环携带依赖限制了流水线化和并行执行。',
])
def test_generic_pipeline_context_recognizes_only_broad_statements(quote):
    assert generic_metric_context('initiation_interval', quote)
    assert not generic_metric_context('latency', quote)


@pytest.mark.parametrize('quote', [
    'Loop-carried dependencies constrain pipelining by delaying the next work launch.',
    'Loop-carried dependencies constrain pipelining and require more cycles between consecutive starts.',
    'Data dependencies can limit pipeline execution, requiring an additional clock tick before the next iteration.',
    'The pipeline initiation interval may increase.',
    'Data dependencies do not constrain pipelining.',
    'The new design improves pipelining.',
    'Dependencies constrain network bandwidth.',
    'The pressure imbalance restricts pipeline flow.',
    'Data dependencies limit pipeline execution to 10 tasks per second.',
    '循环携带依赖限制流水线，使下一次启动更晚。',
    '循环依赖并未限制流水线化和并行执行。',
])
def test_specific_uncertain_opposite_or_different_context_is_not_generic(quote):
    assert not generic_metric_context('initiation_interval', quote)
