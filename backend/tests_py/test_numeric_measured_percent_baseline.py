import pytest

import numeric_consistency as n


@pytest.mark.parametrize(('source','expected'),[
    ('人工现场规则采用就近接单。仿真实测数据显示，AGV空驶率高达59.7%，任务准时交付率仅46.1%。','准时交付率'),
    ('人工现场规则采用就近接单。预计任务准时交付率达到46.1%。',None),
    ('自动改进方案的任务准时交付率为46.1%。',None),
    ('无需人工介入的方案任务准时交付率为46.1%。',None),
    ('人工现场规则采用就近接单。测得任务合格率为46.1%。',None),
])
def test_measured_baseline_percent_uses_the_same_named_metric_and_operating_policy(source,expected):
    abstract={'id':'a1','start':0,'text':'人工规则采用就近接单，空驶率高（59.7%）、准时交付率低（46.1%）。'}
    start=abstract['text'].index('46.1')
    target={'value':'46.1','start':start,'end':start+4}
    native={'block_id':'p1','source_node_id':'p1','section_id':'exp','page':8,'block_type':'Paragraph','text':source,
            'provenance':[{'kind':'source','source_id':'pdf','page_index':7,'bbox':[5,5,50,20]}]}
    witness={'witness_id':'r1:body:1','source':native,'excerpt':source,'exact_number':True,'is_table':False,
             'corroboration':None}
    answer=n._source_measured_percent_baseline_claim('r1',target,abstract,[witness])
    assert (answer['metric'] if answer else None)==expected
    if answer:
        assert answer['condition']=='就近接单' and answer['unit']=='%'
        assert answer['comparison']=='absolute'
