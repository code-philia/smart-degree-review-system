import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


@pytest.mark.parametrize("text", [
    "在直径550、600 和650 mm 轨道上，病灶平均恢复系数分别为0.913、0.839\n和0.743。",
    "At trajectory diameters of 550, 600,\nand 650 mm, mean lesion recovery coefficients were 0.913, 0.839, and 0.743, respectively.",
])
def test_ordered_condition_readings_are_bound_to_their_own_coefficients(text):
    candidates, _ = n.numeric_candidates(text)
    assert [(row["value"], row.get("role"), row.get("paired_condition")) for row in candidates] == [
        ("550", "comparison_condition", None), ("600", "comparison_condition", None),
        ("650", "comparison_condition", None), ("0.913", None, "550 mm"),
        ("0.839", None, "600 mm"), ("0.743", None, "650 mm"),
    ]


def test_dont_tie_unbalanced_vectors_or_capture_dimensioned_results():
    for source in ("在直径30、40和50 mm的样品上，畸变系数分别为0.13和0.15。",
                   "在直径30和50 mm的样品上，模量系数分别为1.2和1.4 GPa。"):
        candidates, _ = n.numeric_candidates(source)
        assert not any("paired_condition" in row or row.get("condition_kind") == "paired_experiment_setting"
                       for row in candidates)


def test_source_proven_condition_is_removed_from_result_declarations():
    ir, facts, draft = fixture()
    model = n.source_model(ir)
    facts["chinese_abstract"] = "在直径550、600 和650 mm 轨道上，病灶平均恢复系数分别为0.913、0.839和0.743。"
    context = n.structure_context(facts, model)
    draft["declarations"][0].update(abstract_span_id="a1", number="650", unit="",
                                    text="在直径550、600 和650 mm 轨道上", metric="恢复系数")
    pruned, removed = n.prune_non_numeric_declarations(draft, context)
    assert not pruned["declarations"]
    assert removed[0]["reason"] == "paired_experiment_setting"


@pytest.mark.parametrize(("body_metric", "last_setting", "expected"), [
    ("RC mean", "650", True),
    ("RC peak", "650", False),
    ("RC mean", "655", False),
])
def test_paired_source_recovery_requires_the_same_metric_and_ordered_settings(body_metric, last_setting, expected):
    ir, facts, draft = fixture()
    facts["chinese_abstract"] = "在直径550、600和650 mm轨道上，病灶平均恢复系数分别为0.913、0.839和0.743。"
    counterpart = ("At trajectory diameters of 550, 600, and 650 mm, mean lesion recovery coefficients "
                   "were 0.913, 0.839, and 0.743, respectively.")
    model = n.source_model(ir)
    model["navigation"] = {"version": "test"}
    model["sections"]["exp"].update(page=8, heading_line_ids=["real-heading"])
    model["pages"][8]["lines"] = [{"id": "real-heading", "text": "3.4 实验结果"}]
    paragraph = next(block for block in model["blocks"] if block["source_node_id"] == "data")
    # The body value deliberately differs so a true numeric conflict can
    # still be inspected. Scope ownership requires only the metric and settings.
    paragraph["text"] = f"{body_metric} decreased from 0.913 at 550 mm to 0.839 at 600 mm and 0.701 at {last_setting} mm."
    paragraph["provenance"][0].update(kind="source", source_id="pdf")
    context = n.structure_context(facts, model)
    draft.update(contributions=[], declarations=[], mappings=[])

    result = n._recover_paired_measurement_claims(draft, context, model, counterpart)

    assert bool(result) == expected
    if expected:
        assert [(row["number"], row["condition"]) for row in draft["declarations"]] == [
            ("0.913", "550 mm"), ("0.839", "600 mm"), ("0.743", "650 mm"),
        ]
        assert all(row["experiment_section_ids"] == ["exp"] for row in draft["mappings"])
        assert n.validate_structure(draft, context, model)
        evidence, _ = n.retrieve_candidates(draft["declarations"], draft["mappings"], model)
        last_id = draft["declarations"][-1]["id"]
        owned = [c for c in evidence if c["declaration_id"] == last_id
                 and any(signal["kind"] == "native_result_ownership" for signal in c["matched_signals"])]
        assert len(owned) == 1 and "0.701 at 650 mm" in owned[0]["text"]
