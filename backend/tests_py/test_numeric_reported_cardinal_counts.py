import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import numeric_consistency as numeric


def test_completed_count_retains_the_original_source_span():
    abstract = '对设备日志复核后鉴定获得5 个异常条目，其中2号标识用于归档。'
    admitted, _ = numeric.numeric_candidates(abstract)
    assert [(row['value'], row.get('unit'), abstract[row['start']:row['end']])
            for row in admitted] == [('5', '个', '5')]


def test_reported_total_and_directional_subtotals_keep_their_own_literal_offsets():
    abstract = '对公开植物表达数据复核后共鉴定出1,673 个差异表达基因，其中653 个上调、1,020 个下调。'
    admitted, _ = numeric.numeric_candidates(abstract)
    assert [(row['value'], row.get('unit'), abstract[row['start']:row['end']])
            for row in admitted] == [('1673', '个', '1,673'), ('653', '个', '653'), ('1020', '个', '1,020')]


def test_screening_endpoint_and_observed_functional_subset_each_require_coverage():
    abstract = ('经多级筛选，候选蛋白由数万条收敛至34 个并进入实验验\n证，'
                '最终获得26 个经纯化的蛋白，其中14 个具备水解活性。')
    admitted, _ = numeric.numeric_candidates(abstract)
    assert [(row['value'], row.get('unit'), abstract[row['start']:row['end']])
            for row in admitted] == [('34', '个', '34'), ('26', '个', '26'), ('14', '个', '14')]
    context = {'abstract': abstract, 'abstract_spans': numeric.abstract_spans(abstract), 'numeric_candidates': admitted}
    assert [row['value'] for row in numeric._uncovered_structure_candidates([], context)] == ['34', '26', '14']


def test_planned_counts_and_position_ranges_are_not_observed_counts():
    abstract = '计划鉴定出5 个异常条目，对编号 A12—A20 的位置索引进行记录。'
    admitted, _ = numeric.numeric_candidates(abstract)
    assert admitted == []


def test_planned_screening_and_inherited_input_characteristics_are_not_results():
    abstract = ('预计候选蛋白由数万条收敛至34 个并进入实验验证。'
                '取已有材料作为输入，其中14 个具有已知水解活性。')
    admitted, _ = numeric.numeric_candidates(abstract)
    assert admitted == []
