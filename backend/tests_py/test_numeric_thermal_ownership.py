import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


def load_source_model():
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model["navigation"] = {"version": "fixture-native"}
    return model


def add_scope(model, sid, title, page, paragraphs):
    model["sections"][sid] = {
        "section_id": sid, "parent_id": "other", "heading_node_id": sid + "-heading",
        "heading_line_ids": [sid + "-line"], "page": page, "title": title,
    }
    model["pages"][page] = {"lines": [{"id": sid + "-line", "text": title}]}
    model["blocks"].append({
        "section_id": sid, "block_id": sid + "-heading", "source_node_id": sid + "-heading",
        "block_type": "Heading", "text": title, "page": page,
    })
    for index, text in enumerate(paragraphs):
        node = f"{sid}-body-{index}"
        model["blocks"].append({
            "section_id": sid, "block_id": node, "source_node_id": node, "block_type": "Paragraph",
            "page": page, "text": text, "provenance": [{"kind": "source", "source_id": "pdf",
                                                      "page_index": page - 1, "bbox": [0, 30, 80, 50]}],
        })


@pytest.mark.parametrize(("corroborating", "expected"), [
    ("负荷由18 MW提高至42 MW，采用SAFE-PID调节，最高温度达到1240 K。", True),
    ("负荷由18 MW提高至50 MW，采用SAFE-PID调节，最高温度达到1240 K。", False),
    ("负荷由18 MW提高至42 MW，采用OTHER-PID调节，最高温度达到1240 K。", False),
])
def test_temperature_bound_requires_independent_test_and_same_method_recap(corroborating, expected):
    model = load_source_model()
    add_scope(model, "primary", "4.3 负荷试验", 31, [
        "调节试验的功率从18 MW变为42 MW。",
        "该工况采用SAFE-PID控制。",
        "实际最高温度达到1240 K。",
    ])
    add_scope(model, "recap", "4.4 本章小结", 34, [corroborating])
    context = n.structure_context({"chinese_abstract": "负荷由18 MW提高到42 MW。采用SAFE-PID，温度峰值不超过1240 K。"}, model)
    declaration = {"number": "1240", "unit": "K", "metric": "温度峰值", "abstract_span_id": "a2"}

    scope = n._source_owned_method_peak_bound(declaration, model, context)

    assert (scope and scope["section_id"]) == ("primary" if expected else None)


@pytest.mark.parametrize(("body_load", "expected"), [("74.3", True), ("72.1", False)])
def test_electrical_efficiency_scope_binds_the_same_load_without_pretending_values_match(body_load, expected):
    model = load_source_model()
    add_scope(model, "electrical", "4.3 负荷试验", 31, [
        f"在{body_load}%负荷下，实测两种方案的电效率分别为45.1%和45.8%。",
    ])
    declaration = {"number": "43.9", "unit": "%", "metric": "电效率",
                   "source_context": "电效率在74.3%负荷时达到43.9%。"}

    scope = n._source_owned_electrical_efficiency_at_load(declaration, model)

    assert (scope and scope["section_id"]) == ("electrical" if expected else None)


@pytest.mark.parametrize(("body_range", "expected"), [("8.25～31.99", True), ("10.25～31.99", False)])
def test_efficiency_range_binds_only_to_the_same_operating_power_envelope(body_range, expected):
    model = load_source_model()
    add_scope(model, "envelope", "4.3 工况稳态运行", 31, [
        f"实际稳态运行时，输出功率为{body_range} MW，系统效率保持在42.3%～58.8%。",
    ])
    declaration = {"number": "42.3～58.8", "unit": "%", "metric": "系统效率",
                   "source_context": "稳态运行时，输出功率为8.25～31.99 MW，系统效率保持在42.3%～58.8%。"}

    scope = n._source_owned_power_efficiency_envelope(declaration, model)

    assert (scope and scope["section_id"]) == ("envelope" if expected else None)
