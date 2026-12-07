import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize(("assertion", "expected"), [
    ("综合评分达到72.44，比另一方案高4.54分。", ""),
    ("综合评分达到72.44分，比另一方案高4.54分。", "分"),
    ("综合评分达到72.44%，比另一方案高4.54分。", "分"),
    ("综合单分达到72.44，比另一方案高4.54分。", ""),
    ("综合单分达到72.44，与另一方案相似。", "分"),
])
def test_bare_score_is_independent_of_the_nearby_point_difference(assertion, expected):
    original, _, proposal = fixture()
    source = n.source_model(original)
    context = n.structure_context({"chinese_abstract": "本文比对两种方案。" + assertion}, source)
    proposal["contributions"] = [{"id": "c1", "abstract_span_id": "a1"}]
    declaration = proposal["declarations"][0]
    declaration.pop("text", None)
    metric = assertion.split("达到")[0]
    declaration.update(abstract_span_id="a2", metric=metric, number="72.44", unit="分")

    resolved = n.resolve_structure(proposal, context, source)

    assert resolved["declarations"][0]["unit"] == expected


def test_scoped_dataset_length_is_a_literal_hour_result():
    abstract = "我们整理一批录音并构建语音数据集，采集会议录音，共45.5小时及36,000条人工标注。"

    results, _ = n.numeric_candidates(abstract)

    duration = next(row for row in results if row["value"] == "45.5")
    assert duration["unit"] == "h"
    assert duration.get("role") is None


def test_fixed_recording_duration_keeps_its_setup_role():
    abstract = "为统一试验设置，在固定45.5小时的采集窗口条件下进行模拟。"

    results, _ = n.numeric_candidates(abstract)

    duration = next(row for row in results if row["value"] == "45.5")
    assert duration.get("role") == "comparison_condition"


@pytest.mark.parametrize("reported_annotations", ["36,000", "48,000"])
def test_corpus_duration_maps_to_the_collection_with_the_same_annotation_count(reported_annotations):
    original, _, proposal = fixture()
    model = n.source_model(original)
    model["navigation"] = {"version": "fixture-native"}
    title = "4.3 数据集构建与测试"
    model["sections"]["corpus"] = {
        "section_id": "corpus", "parent_id": "other", "heading_node_id": "corpus-heading",
        "heading_line_ids": ["corpus-line"], "page": 15, "title": title,
    }
    model["pages"][15] = {"lines": [{"id": "corpus-line", "text": title}]}
    model["blocks"].extend([
        {"section_id": "corpus", "block_id": "corpus-heading", "source_node_id": "corpus-heading",
         "block_type": "Heading", "text": title, "page": 15},
        {"section_id": "corpus", "block_id": "corpus-body", "source_node_id": "corpus-body",
         "block_type": "Paragraph", "page": 15,
         "text": f"采集会议录音，共45.5小时及{reported_annotations}条人工标注。",
         "provenance": [{"kind": "source", "source_id": "pdf", "page_index": 14,
                         "bbox": [0, 30, 80, 50]}]},
    ])
    context = n.structure_context({"chinese_abstract": "本文采集会议录音，共45.5小时及36,000条人工标注。"}, model)
    proposal["contributions"] = [{"id": "c1", "abstract_span_id": "a1"}]
    declaration = proposal["declarations"][0]
    declaration.pop("text", None)
    declaration.update(abstract_span_id="a1", metric="语料总时长", number="45.5", unit="小时", method="", dataset="")
    mapping = proposal["mappings"][0]
    mapping.pop("evidence", None)

    resolved = n.resolve_structure(proposal, context, model)

    expected_sections = ["corpus"] if reported_annotations == "36,000" else mapping["experiment_section_ids"]
    assert resolved["mappings"][0]["experiment_section_ids"] == expected_sections
