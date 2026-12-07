import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize("connector", ["在", "约"])
def test_amplitude_error_endpoints_bind_the_printed_error_range(connector):
    ir, _, proposal = fixture()
    model = n.source_model(ir)
    abstract = f"数据检出率为100%、幅度误差{connector}22−13 dB，信噪比降低10.6 dB。"
    context = n.structure_context({"chinese_abstract": abstract}, model)
    proposal["contributions"] = [{"id": "c1", "abstract_span_id": "a1"}]
    row = proposal["declarations"][0]
    row.pop("text", None)
    row.update(abstract_span_id="a1", metric="ABCSN", number="22", unit="dB", comparison="absolute")
    proposal["declarations"].extend([
        {**row, "id": "d2", "number": "13"},
        {**row, "id": "d3", "number": "10.6", "metric": "信噪比下降"},
    ])
    mapping = proposal["mappings"][0]
    proposal["mappings"].extend([{**mapping, "declaration_id": did} for did in ("d2", "d3")])

    resolved = n.resolve_structure(proposal, context, model)
    deduped, _ = n.merge_duplicate_ranges(resolved)

    assert [(q["metric"], q["number"]) for q in deduped["declarations"]] == [
        ("幅度误差", "22−13"), ("信噪比下降", "10.6"),
    ]


@pytest.mark.parametrize(("abstract", "settings"), [
    ("试验测得2.4 Hz和11.8 Hz处的信噪比分别为18.2 dB和21.9 dB。", {"2.4", "11.8"}),
    ("算法识别的模态频率分别为2.4 Hz和11.8 Hz。", set()),
])
def test_frequency_location_is_context_when_signal_to_noise_is_the_result(abstract, settings):
    rows, _ = n.numeric_candidates(abstract)

    assert {row["value"] for row in rows if row.get("role") == "comparison_condition"} == settings
