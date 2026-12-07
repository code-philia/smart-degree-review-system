import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize(("abstract", "wanted"), [
    ("系统在76.5%负荷下的发电效率达45.8%。", {"76.5"}),
    ("最高温度为1230～1280 K，均超过1200 K的温度上限。", {"1200"}),
    ("峰值温度不超过1200 K。", set()),
    ("实际负荷安全边界提高到76.5%。", set()),
])
def test_late_recovery_retains_resolved_outcomes_and_types_literal_comparison_operands(abstract, wanted):
    ir, _, _ = fixture()
    context = n.structure_context({"chinese_abstract": abstract}, n.source_model(ir))

    n._refine_operating_context(context)

    rows = context["numeric_candidates"]
    assert {row["value"] for row in rows if row.get("role") == "comparison_condition"} == wanted
    assert len(rows) >= len(wanted) + 1


def test_late_envelope_binds_both_power_bounds_to_the_printed_unit():
    ir, _, _ = fixture()
    abstract = "正常稳态运行时，输出功率为8.25～31.99 MW，系统效率保持在42.3%～58.8%。"
    context = n.structure_context({"chinese_abstract": abstract}, n.source_model(ir))

    n._refine_operating_context(context)

    assert {row["value"] for row in context["numeric_candidates"] if row.get("unit") == "MW"} == {"8.25", "31.99"}
