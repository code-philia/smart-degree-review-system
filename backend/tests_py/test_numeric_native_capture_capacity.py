import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize(("report", "expect_scope"), [
    ("情景优化结果显示，碳捕集总能力达到41.4 MtCO₂/yr。", True),
    ("情景优化结果显示，碳捕集总能力达到41.4 MtCO₂ yr-1。", True),
    ("情景优化结果显示，碳捕集总能力达到41.4 MtCO₂ yr⁻¹。", True),
    ("情景优化结果显示，碳捕集总能力达到47.8 MtCO₂/yr。", False),
    ("假设碳捕集总能力为41.4 MtCO₂/yr，其后将在新试验确认优化结果。", False),
    ("情景优化结果显示，碳捕集总能力为41.4 MtCO₂。", False),
])
def test_annual_capture_capacity_requires_unique_native_model_result(report, expect_scope):
    original, _, proposal = fixture()
    model = n.source_model(original)
    model["navigation"] = {"version": "fixture-native"}
    title = "4.3 场景量化"
    model["sections"]["capture"] = {
        "section_id": "capture", "parent_id": "other", "heading_node_id": "capture-heading",
        "heading_line_ids": ["capture-line"], "page": 15, "title": title,
    }
    model["pages"][15] = {"lines": [{"id": "capture-line", "text": title}]}
    model["blocks"].extend([
        {"section_id": "capture", "block_id": "capture-heading", "source_node_id": "capture-heading",
         "block_type": "Heading", "text": title, "page": 15},
        {"section_id": "capture", "block_id": "capture-body", "source_node_id": "capture-body",
         "block_type": "Paragraph", "page": 15, "text": report,
         "provenance": [{"kind": "source", "source_id": "pdf", "page_index": 14, "bbox": [0, 30, 80, 50]}]},
    ])
    abstract = "计算所得二氧化碳捕集能力提升至每年41.4 MtCO₂。"
    context = n.structure_context({"chinese_abstract": abstract}, model)
    proposal["contributions"] = [{"id": "c1", "abstract_span_id": "a1"}]
    declaration = proposal["declarations"][0]
    declaration.pop("text", None)
    declaration.update(abstract_span_id="a1", metric="二氧化碳捕集能力", number="41.4", unit="MtCO2/年", method="", dataset="")
    mapping = proposal["mappings"][0]
    mapping.pop("evidence", None)

    resolved = n.resolve_structure(proposal, context, model)
    recovered = {"declarations": [], "contributions": [], "mappings": [], "preconditions": resolved["preconditions"]}
    actions = n._recover_native_capture_capacity(recovered, context, model, [resolved], "")

    assert bool(actions) is expect_scope
    if expect_scope:
        assert recovered["mappings"][0]["experiment_section_ids"] == ["capture"]
        assert n.validate_structure(recovered, context, model, check_coverage=False)
