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


def test_planned_counts_and_position_ranges_are_not_observed_counts():
    abstract = '计划鉴定出5 个异常条目，对编号 A12—A20 的位置索引进行记录。'
    admitted, _ = numeric.numeric_candidates(abstract)
    assert admitted == []
