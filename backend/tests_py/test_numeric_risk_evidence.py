from copy import deepcopy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from numeric_risk_evidence import source_owned_risk_section


def native_heading(_model, section):
    return bool(section.get('heading_line_ids'))


@pytest.fixture
def risk_model():
    return {
        'sections': {
            'chapter3': {'title': '第3章 供应链风险管理', 'parent_id': None},
            'setup': {'title': '3.2 供应链各环节分解', 'parent_id': 'chapter3', 'heading_line_ids': ['setup']},
            'inventory': {'title': '3.5 供应链风险识别清单', 'parent_id': 'chapter3', 'heading_line_ids': ['inventory']},
            'chapter4': {'title': '第4章 风险模型', 'parent_id': None},
            'ranking': {'title': '4.4.1 评分与排序比较', 'parent_id': 'chapter4', 'heading_line_ids': ['ranking']},
            'chapter5': {'title': '第5章 供应链风险控制实证研究', 'parent_id': None},
            'application': {'title': '5.4 供应链风险控制实施', 'parent_id': 'chapter5', 'heading_line_ids': ['application']},
            'effects': {'title': '5.4.4 实施应用的效果验证', 'parent_id': 'application', 'heading_line_ids': ['effects']},
        },
        'blocks': [
            {'section_id': 'setup', 'block_type': 'Paragraph', 'source_node_id': 'method', 'page': 33,
             'text': '将流程划分为57项管理内容。', 'provenance': [pdf_source(33)]},
            {'section_id': 'inventory', 'block_type': 'Paragraph', 'source_node_id': 'observed_count', 'page': 43,
             'text': '经两轮筛选得到59项核心风险事件。', 'provenance': [pdf_source(43)]},
        ],
        'tables': [
            {'section_id': 'ranking', 'table_id': 'ranking-table', 'page': 64,
             'source_node_ids': ['table64'], 'reliability': 'reliable', 'native_cells_grounded': True,
             'matrix': [['风险编号', 'RPN值', '传统排序', '位置变化'], ['A1', '50%', '3', '2']]},
            {'section_id': 'effects', 'table_id': 'effect-table', 'page': 80,
             'source_node_ids': ['table80'], 'reliability': 'reliable', 'native_cells_grounded': True,
             'matrix': [['统计指标', '2023 年 业务周期', '2024 年 业务周期', '2025 年 业务周期',
                         '前三年平均值', '2026 年业务周期', '变化率'],
                        ['A 等级风险发生次数', '14', '16', '18', '16', '24', '↑50.0%'],
                        ['B 等级风险发生次数', '8', '10', '12', '10', '12', '↑20.0%'],
                        ['风险事件损失（万元）', '8', '10', '12', '10', '11', '↑10.0%'],
                        ['上年度风险隐患整改率', '17%', '12%', '29%', '19%', '50%', '163.2%']]},
        ],
    }


def pdf_source(page):
    return {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1, 'bbox': [2, 3, 4, 5]}


def inventory_declaration():
    return {'metric': '核心风险项数量', 'unit': '项', 'comparison': 'absolute', 'number': '57',
            'source_context': '经交叉识别后形成包含57项核心风险的标准化清单。'}


def performance_declaration(metric='A、B等级风险发生次数下降比例'):
    return {'metric': metric, 'unit': '%', 'comparison': 'relative', 'number': '50',
            'source_context': '对2026年主要节日期间业务周期开展实施验证，与前三年历史风控数据相比，'
                              'A、B等级风险发生次数均下降50%，风险事件总损失减少86.4%。'}


def owner(declaration, model):
    return source_owned_risk_section(declaration, model, native_heading=native_heading)


def test_inventory_owner_retrieves_native_count_even_when_it_differs_from_abstract(risk_model):
    result = owner(inventory_declaration(), risk_model)

    assert (result['chapter_id'], result['section_id'], result['source_node_id']) == (
        'chapter3', 'inventory', 'observed_count')


@pytest.mark.parametrize('metric', ['A、B等级风险发生次数下降比例', '风险事件总损失减少比例'])
def test_intervention_owner_uses_native_row_roles_period_and_change_column(risk_model, metric):
    result = owner(performance_declaration(metric), risk_model)

    assert (result['chapter_id'], result['section_id'], result['source_node_id']) == (
        'chapter5', 'effects', 'table80')


@pytest.mark.parametrize('change', ['wrong_period', 'wrong_baseline', 'missing_grade', 'not_native', 'ambiguous'])
def test_intervention_rejects_unmatched_or_ambiguous_scope(risk_model, change):
    correct = risk_model['tables'][1]
    if change == 'wrong_period':
        correct['matrix'][0][5] = '2027 年业务周期'
    elif change == 'wrong_baseline':
        correct['matrix'][0][4] = '本年度平均值'
    elif change == 'missing_grade':
        correct['matrix'].pop(2)
    elif change == 'not_native':
        correct['native_cells_grounded'] = False
    else:
        risk_model['sections']['alternative'] = {'title': '5.4.5 实施应用的效果验证',
                                                 'parent_id': 'application', 'heading_line_ids': ['alt']}
        risk_model['tables'].append(dict(deepcopy(correct), section_id='alternative', table_id='another-table'))

    assert owner(performance_declaration(), risk_model) is None


def test_inventory_does_not_use_setup_count_or_unproven_heading(risk_model):
    risk_model['sections']['inventory'].pop('heading_line_ids')
    assert owner(inventory_declaration(), risk_model) is None


def test_inventory_does_not_use_a_target_count(risk_model):
    risk_model['blocks'][1]['text'] = '预期两轮筛选得到59项核心风险事件。'
    assert owner(inventory_declaration(), risk_model) is None


def test_intervention_requires_source_period_condition(risk_model):
    declaration = performance_declaration()
    declaration['source_context'] = 'A、B等级风险发生次数均下降50%。'
    assert owner(declaration, risk_model) is None
