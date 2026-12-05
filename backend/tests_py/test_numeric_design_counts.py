"""An experimental design is context; empty locator rows are not missing claims."""
import copy

import pytest
import numeric_consistency as n


DESIGN = ('SSMP-J 接头脱落方面，统一\n连接器规格后，用5 套工装、12 个安装角度和60 件试样做步进应力试验，'
          '经Fisher\n精确检验、Wilson 区间和Kaplan-Meier 分析确认焊锡填充不足是根本原因；随\n'
          '后增加SnBi 补锡工序，修订装配扭矩和点胶规范，并将焊锡填充、点胶覆盖、扭\n'
          '矩和扳手校准纳入控制计划。')


def context(text):
    candidates, excluded = n.numeric_candidates(text)
    return {'abstract': text, 'abstract_spans': n.abstract_spans(text),
            'numeric_candidates': candidates, 'excluded_numeric_tokens': excluded}


def test_coordinated_trial_design_counts_are_context_with_original_offsets():
    text = DESIGN + '稳定运行期一次合格率达到94.3%。'
    data = context(text)
    settings = [row for row in data['numeric_candidates'] if row['value'] in {'5', '12', '60'}]
    assert {row['value'] for row in settings} == {'5', '12', '60'}
    assert all(row.get('role') == 'comparison_condition' for row in settings)
    assert all(row.get('condition_kind') == 'experimental_design_count' for row in settings)
    assert [text[row['start']:row['end']] for row in settings] == ['5', '12', '60']
    assert n._uncovered_structure_candidates([], data) == [{'abstract_span_id': 'a2', 'value': '94.3'}]


@pytest.mark.parametrize('text', [
    '采用5套工装、12个安装角度和60件试样进行步进应力试验，准确率达到95%。',
    '使用5套专用测试工装、12个典型插头角度及60件等效试样开展振动试验，准确率达到95%。',
])
def test_design_count_classification_follows_the_setup_syntax(text):
    rows, _ = n.numeric_candidates(text)
    assert {row['value'] for row in rows if row.get('condition_kind') == 'experimental_design_count'} == {'5', '12', '60'}
    assert next(row for row in rows if row['value'] == '95').get('role') != 'comparison_condition'


@pytest.mark.parametrize('text', [
    '试验结果显示，损坏5套工装、12个角度存在异常，失效试样达到60件。',
    '仅用5套工装、12个安装角度和60件试样做步进应力试验，准确率达到95%。',
    '工装数量由8套减少至5套，覆盖12个安装角度，准确率达到95%。',
])
def test_observed_or_resource_saving_counts_are_not_silently_dismissed_as_setup(text):
    rows, _ = n.numeric_candidates(text)
    assert not any(row.get('condition_kind') == 'experimental_design_count' for row in rows)


def placeholder(source, identifier='empty'):
    return {'id': identifier, 'abstract_span_id': 'a1', 'number': '', 'metric': '', 'unit': '', 'text': source}


@pytest.mark.parametrize('source', ['本文构建质量改进模型。', DESIGN])
def test_empty_missing_metric_placeholder_can_be_retired_without_hiding_other_uncovered_results(source):
    data = context(source + '运行期一次合格率达到94.3%。')
    proposed = placeholder(data['abstract_spans'][0]['text'])
    before = copy.deepcopy((data, proposed))
    rejected = n._reject_ungrounded_proposals(
        [{'declaration_id': 'empty', 'reason': 'missing metric'}],
        [{'declarations': [proposed]}], data, [], scope_only=True)
    assert rejected == ['empty']
    assert n._uncovered_structure_candidates([], data) == [{'abstract_span_id': 'a2', 'value': '94.3'}]
    assert (data, proposed) == before


@pytest.mark.parametrize('change', ['candidate_span', 'number', 'metric', 'unit', 'forged_quote', 'unknown_span'])
def test_missing_metric_cleanup_does_not_hide_a_real_or_unproven_claim(change):
    data = context('本文提出质量改进模型。运行期一次合格率达到94.3%。')
    row = placeholder(data['abstract_spans'][0]['text'])
    if change == 'candidate_span':
        row.update(abstract_span_id='a2', text=data['abstract_spans'][1]['text'])
    elif change in {'number', 'metric', 'unit'}:
        row[change] = {'number': '94.3', 'metric': '一次合格率', 'unit': '%'}[change]
    elif change == 'forged_quote':
        row['text'] = '没有出现在原摘要中的声明'
    else:
        row['abstract_span_id'] = 'missing'
    assert n._reject_ungrounded_proposals(
        [{'declaration_id': 'empty', 'reason': 'missing metric'}],
        [{'declarations': [row]}], data, [], scope_only=True) == []
