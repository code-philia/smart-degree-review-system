from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from numeric_operating_state_evidence import operating_state_tokens, source_owned_operating_state_section


def section(title, parent_id):
    return {'title': title, 'parent_id': parent_id, 'heading_line_ids': [title]}


def paragraph(section_id, node, page, text):
    return {'section_id': section_id, 'source_node_id': node, 'page': page,
            'text': text, 'block_type': 'Paragraph',
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'bbox': [1, 2, 3, 4]}]}


@pytest.fixture
def model():
    return {
        'sections': {
            'ch3': section('第3章 多通道滤波器', None),
            'different_parent': section('3.3 多状态可重构滤波器', 'ch3'),
            'earlier_experiment': section('3.3.3 原型实现与实验验证', 'different_parent'),
            'actual_parent': section('3.4 三级级联多状态可重构滤波器', 'ch3'),
            'configuration': section('3.4.1 通道频带配置与电路设计', 'actual_parent'),
            'actual_experiment': section('3.4.2 原型实现与实验验证', 'actual_parent'),
        },
        'blocks': [
            paragraph('different_parent', 'S1', 68, '由两个通道滤波器实现20种工作状态。'),
            paragraph('earlier_experiment', 'P1', 69, '得到20种状态下的仿真与实测传输响应。'),
            paragraph('actual_parent', 'S2', 72, '由3个通道滤波器实现18种工作状态。'),
            paragraph('configuration', 'S3', 72, '设计中计划设置20种工作状态。'),
            paragraph('actual_experiment', 'P2', 73, '得到18种状态下的仿真与实测传输响应。'),
        ],
    }


def declaration():
    return {'metric': '工作状态数', 'unit': '种', 'comparison': 'absolute', 'number': '20',
            'source_context': '由三个通道实现20 种工作状态。'}


def owner(value, model):
    return source_owned_operating_state_section(value, model,
                                                native_heading=lambda _, node: bool(node.get('heading_line_ids')))


def test_scope_tracks_channel_configuration_and_observed_states_even_with_different_value(model):
    assert owner(declaration(), model) == {
        'chapter_id': 'ch3', 'section_id': 'actual_experiment', 'source_node_id': 'P2',
        'configuration_node_id': 'S2', 'page': 73, 'kind': 'measured_operating_states',
    }


@pytest.mark.parametrize('change', ['planned', 'reported_without_count', 'non_native', 'unverified_heading', 'ambiguous'])
def test_scope_requires_observed_native_evidence_and_unique_configuration(model, change):
    if change == 'planned':
        model['blocks'][-1]['text'] = '预计得到18种状态下的仿真与实测传输响应。'
    elif change == 'reported_without_count':
        model['blocks'][-1]['text'] = '得到若干种状态下的仿真与实测传输响应。'
    elif change == 'non_native':
        model['blocks'][-1]['provenance'] = []
    elif change == 'unverified_heading':
        model['sections']['actual_parent'].pop('heading_line_ids')
    else:
        model['blocks'][0]['text'] = '由三个通道滤波器实现20种工作状态。'

    assert owner(declaration(), model) is None


def test_scope_leaves_other_numerical_metrics_unchanged(model):
    other = {'metric': '子阵级控制通道压缩率', 'unit': '%', 'comparison': 'absolute', 'number': '50',
             'source_context': '采用三个控制通道，实现50%的压缩率。'}

    assert owner(other, model) is None


def test_role_tokens_select_the_wrapped_result_and_preserve_its_offsets():
    source = '第3章中由3个通道实\n现20 种工作状态。'
    offset = source.index('20')

    assert operating_state_tokens(source) == {(offset, offset + 2)}


@pytest.mark.parametrize('source', ['预计由3个通道实现20种工作状态。',
                                    '通过三个通道可实现20种工作状态。',
                                    '划分为3个通道和20种工作状态。'])
def test_role_tokens_exclude_planned_possible_or_configured_state_counts(source):
    assert operating_state_tokens(source) == set()


@pytest.mark.parametrize('shown', ['减少49%', '增加50%'])
def test_subarray_channel_comparison_keeps_source_even_when_it_differs_from_the_claim(shown):
    import numeric_consistency as numeric

    claim = {'metric': '子阵级控制通道压缩率', 'unit': '%', 'number': '50'}
    source = {'block_type': 'Paragraph', 'text': f'相对于子阵级独立控制{shown}的通道数。',
              'provenance': [{'kind': 'source', 'source_id': 'pdf', 'bbox': [10, 20, 40, 50]}]}
    _, signals = numeric.retrieval_signals(claim, source)
    assert any(s['kind'] == 'subarray_channel_comparison' for s in signals)
    source['text'] = source['text'].replace('子阵级独立控制', '整阵独立控制')
    _, signals = numeric.retrieval_signals(claim, source)
    assert not any(s['kind'] == 'subarray_channel_comparison' for s in signals)
