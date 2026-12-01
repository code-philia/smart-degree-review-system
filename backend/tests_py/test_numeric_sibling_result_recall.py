"""Dataset-bound result recall for methods referred to as a system in results."""
import copy
import json
from pathlib import Path

import pytest
import numeric_consistency as n


def repair_experiment():
    # Native text, section IDs and pages from the 83-page archived Helm thesis.
    sections = {sid: {'section_id': sid, 'parent_id': parent, 'title': title, 'block_ids': []}
                for sid, parent, title in [
                    ('n875', None, '第5 章 实验与评估'),
                    ('detection', 'n875', '5.3.2 实验结果与分析'),
                    ('nav-section-p69-b4-l0', 'n875', '5.5 自动修复实验'),
                    ('nav-section-p70-b21-l0', 'nav-section-p69-b4-l0', '5.5.4 实验结果'),
                    ('other-chapter', None, '第4 章 其他方法'),
                    ('other-result', 'other-chapter', '4.4 实验结果'),
                ]}
    text = ('本节从真实世界Helm Chart 数据集中选取100 个渲染后的配置样本进行自动修\n'
            '复实验。系统首先对这些样本进行扫描，共发现636 个安全问题；随后针对存在问题\n'
            '的样本生成完整修复配置，并将修复后的结果再次输入同一检测模块进行比较。实验\n'
            '结果显示，修复后仍有61 个问题未被消除，也就是说共解决了575 个问题，对应的\n'
            '问题级修复率为90.41%。这一结果说明，系统生成的修复配置在多数情况下不仅能\n'
            '够覆盖原始风险，而且能够在后续检测中稳定体现出问题消除效果。表5.5 给出了汇\n'
            '总结果。')
    result = {'block_id': 'n1144:p71:nav-section-p70-b21-l0', 'source_node_id': 'n1144',
              'section_id': 'nav-section-p70-b21-l0', 'block_type': 'Paragraph', 'page': 71,
              'text': text, 'provenance': [{'page_index': 70, 'line_id': 'p70-b22-l0',
                                         'bbox': [109.039, 574.730, 524.407, 586.934]}]}
    table = {'table_id': 'p72-t1', 'section_id': result['section_id'], 'page': 72,
             'source_node_ids': ['n1148'], 'bbox': [200, 100, 400, 240],
             'caption': 'Table 5.5 Summary of the Helm Chart Repair Experiment',
             'matrix': [['统计项', '数值'], ['参与实验样本数', '100'], ['首检发现问题总数', '636'],
                        ['修复后仍存在问题数', '61'], ['已解决问题数', '575'], ['问题级修复率', '90.41%']],
             'column_headers': ['统计项', '数值'], 'reliability': 'reliable', 'limitations': []}
    model = {'sections': sections, 'blocks': [
        {'block_id': 'detection-data', 'source_node_id': 'detection-data', 'section_id': 'detection',
         'block_type': 'Paragraph', 'page': 65, 'text': 'Kalm-Benchmark 检测F1分数91.22%。'}, result],
        'tables': [table]}
    declaration = {'id': 'd2', 'metric': '问题级修复率', 'number': 90.41, 'unit': '%',
                   'comparison': 'absolute', 'method': '基于大语言模型的Kubernetes误配置检测修复方法',
                   'dataset': '真实世界Helm Chart数据集', 'condition': '真实世界Helm Chart数据集',
                   'text': '该方法的问题级修复率达到90.41%'}
    mapping = {'declaration_id': 'd2', 'chapter_id': 'n875', 'experiment_section_ids': ['detection']}
    return model, declaration, mapping


def test_recall_preserves_original_result_and_table_when_method_is_a_system_reference():
    model, declaration, mapping = repair_experiment()
    original = copy.deepcopy((model, declaration, mapping))
    candidates, diagnostics = n.retrieve_candidates([declaration], [mapping], model)
    result = next((c for c in candidates if c['source_node_id'] == 'n1144'), None)
    assert result is not None, 'The native repair experiment was lost outside the mapped detection section'
    assert result['text'] == model['blocks'][1]['text']
    assert result['page'] == 71 and result['is_primary']
    assert result['provenance'] == model['blocks'][1]['provenance']
    table = next((c for c in candidates if c['block_id'] == 'p72-t1'), None)
    assert table is not None, 'The table in the recalled result section must reach the verifier'
    assert table['page'] == 72 and '90.41%' in table['text']
    prompt = n.verifier_prompt({'declarations': [declaration], 'mappings': [mapping]}, candidates)
    assert '5.5 自动修复实验' in prompt and '575' in prompt and '90.41%' in prompt
    assert diagnostics[0]['chapter_recall']['primary_block_ids'] == [result['block_id']]
    assert not any('status' in c for c in candidates)
    assert (model, declaration, mapping) == original


def test_recall_does_not_require_equality_with_the_abstract():
    model, declaration, mapping = repair_experiment()
    model['blocks'][1]['text'] = model['blocks'][1]['text'].replace('90.41%', '89.00%')
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model)
    result = next((c for c in candidates if c['source_node_id'] == 'n1144'), None)
    assert result is not None and '89.00%' in result['text']
    assert '90.41%' not in result['text']


def test_named_dataset_prefix_does_not_bind_a_different_dataset():
    model, declaration, mapping = repair_experiment()
    declaration['dataset'] = 'Dataset-A'
    model['blocks'][1]['text'] = model['blocks'][1]['text'].replace('真实世界Helm Chart 数据集', 'Dataset-A-extra 数据集')
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model)
    assert not any(c['source_node_id'] == 'n1144' for c in candidates)


@pytest.mark.parametrize('change', ['dataset', 'metric', 'chapter', 'background', 'method_reference', 'no_dataset'])
def test_same_number_without_dataset_metric_and_native_experiment_scope_is_not_recalled(change):
    model, declaration, mapping = repair_experiment()
    result = model['blocks'][1]
    if change == 'dataset':
        result['text'] = result['text'].replace('真实世界Helm Chart 数据集', '其他Benchmark数据集')
    elif change == 'metric':
        result['text'] = result['text'].replace('问题级修复率', '检测精确率')
    elif change == 'chapter':
        result['section_id'] = 'other-result'
    elif change == 'background':
        model['sections']['nav-section-p69-b4-l0']['title'] = '5.5 相关工作'
    elif change == 'method_reference':
        result['text'] = result['text'].replace('系统', 'Baseline-X')
    else:
        declaration['dataset'] = ''
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model)
    assert not any(c['source_node_id'] == 'n1144' for c in candidates)
    assert not any(c['block_id'] == 'p72-t1' for c in candidates)


def test_actual_83_page_trace_recalls_native_repair_evidence():
    # Optional full-trace replay in acceptance QA; the small fixture above runs in CI.
    root = Path(__file__).resolve().parents[2] / 'output/external-release-acceptance-20261202'
    if not (root / 'chinese-paper-model.json').exists():
        pytest.skip('Local archived-paper acceptance trace is not installed')
    model = n.source_model(json.loads((root / 'chinese-paper-model.json').read_text(encoding='utf-8')))
    report = json.loads((root / 'report-0.json').read_text(encoding='utf-8'))
    params = next(run['params'] for run in report['result']['rule_runs'] if run['rule_id'] == n.RULE)
    declaration = next(d for d in params['declarations'] if d['id'] == 'd2')
    mapping = next(m for m in params['mappings'] if m['declaration_id'] == 'd2')
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model)
    result = next((c for c in candidates if c['source_node_id'] == 'n1144'), None)
    assert result is not None and result['page'] == 71 and '90.41%' in result['text']
