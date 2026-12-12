"""Native heading style and running-header regressions, without model calls."""
import pytest

from paper_compiler.document_admission import assess_document_pages
from paper_compiler.structure import has_bilingual_abstract_bodies


def line(text, *, y=132, size=16, bold=True, x=180):
    return {"text": text, "bbox": [x, y, x + 210, y + size],
            "font_size": size, "is_bold": bold}


def native_thesis(*, body_bold=True, running_intro=False):
    zh = "本文研究软件分析方法，并通过真实实验验证所提出方法的有效性。" * 12
    en = "We propose a software analysis method and evaluate the effectiveness of its experimental results. " * 12
    headings = ["博士学位论文", "摘要", "Abstract", "目录", "第一章 绪论",
                "第二章 方法研究", "第三章 结论", "参考文献"]
    pages = []
    for index, heading in enumerate(headings):
        rows = [line(heading, bold=body_bold if index == 5 else True),
                line(en if index == 2 else zh, y=180, size=12, bold=False, x=90),
                line(en if index == 2 else zh, y=210, size=12, bold=False, x=90),
                line(en if index == 2 else zh, y=240, size=12, bold=False, x=90)]
        if index in {1, 2}:
            rows.append(line("Keywords: software; analysis" if index == 2 else "关键词：软件；分析",
                             y=690, size=12, bold=False, x=90))
        if running_intro:
            rows.insert(0, line("第一章 绪论", y=92, size=12, bold=False, x=420))
        pages.append({"page_index": index, "height": 842, "width": 595, "lines": rows})
    return pages


def test_prominent_peer_chapter_does_not_require_intro_bold_style():
    result = assess_document_pages(native_thesis(body_bold=False))
    assert result["status"] == "accepted"
    assert result["structure"]["observed_sections"]["主体"] is True


@pytest.mark.parametrize("heading", [
    "第三章 研究结论与相关建议",
    "第 3 章 主要结论、创新点与展望",
    "第3章 全文讨论与结论",
    "第3章 研究结论与政策建议",
    "第 3 章 讨论与全文总结",
    "第 3 章 研究结论、启示与展望",
    "第 3 章 全文总结与工作展望",
    "第 3 章 总体讨论与展望",
    "第 3 章 结论、适用边界与研究展望",
    "Chapter 3 Conclusions, Recommendations and Future Work",
])
def test_composite_conclusion_is_recognized_as_core_chapter(heading):
    pages = native_thesis()
    pages[6]["lines"][0] = line(heading)
    result = assess_document_pages(pages)
    assert result["status"] == "accepted"
    assert result["structure"]["observed_sections"]["结论"] is True


@pytest.mark.parametrize("heading", [
    "第三章 本章小结", "第三章 主要结论、创新点与展望如下", "第三章 讨论与结论将在后文给出",
    "第三章 研究结论与政策建议的验证方法",
    "第三章 研究结论、启示与展望的研究方法",
    "第三章 全文总结与工作展望如下",
])
def test_summary_and_heading_mentions_do_not_supply_a_missing_conclusion(heading):
    pages = native_thesis()
    pages[6]["lines"][0] = line(heading)
    assert "结论" in assess_document_pages(pages)["missing_sections"]


def test_repeated_low_running_intro_header_does_not_hide_bilingual_abstracts():
    pages = native_thesis(running_intro=True)
    result = assess_document_pages(pages)
    assert result["status"] == "accepted"
    assert result["structure"]["abstract_sections"]["摘要"]["page_number"] == 2
    assert result["structure"]["abstract_sections"]["英文摘要"]["page_number"] == 3
    assert has_bilingual_abstract_bodies(pages) is True


def test_running_intro_header_cannot_supply_removed_actual_intro():
    pages = native_thesis(running_intro=True)
    pages[4]["lines"] = [row for row in pages[4]["lines"] if row["bbox"][1] != 132]
    result = assess_document_pages(pages)
    assert "引言" in result["missing_sections"]


def test_preface_is_the_opening_chapter_after_contents():
    pages = native_thesis()
    pages[4]["lines"][0] = line("第一章 前 言")
    result = assess_document_pages(pages)
    assert result["stage"] == "complete"
    assert result["structure"]["observed_sections"]["引言"]


@pytest.mark.parametrize("heading", ["导论", "第一章 绪论与研究设计"])
def test_chinese_introduction_heading_variants(heading):
    pages = native_thesis()
    pages[4]["lines"][0] = line(heading)
    assert assess_document_pages(pages)["structure"]["observed_sections"]["引言"]


def test_preface_contents_entry_and_longer_title_do_not_supply_introduction():
    pages = native_thesis()
    pages[3]["lines"].append(line("第一章 前 言 ............ 1", y=172))
    pages[4]["lines"][0] = line("第一章 前言所用数据说明")
    assert "引言" in assess_document_pages(pages)["missing_sections"]


def test_unnumbered_front_matter_preface_does_not_replace_a_missing_introduction():
    pages = native_thesis()
    pages[4]["lines"].pop(0)
    pages.insert(1, {"height": 842, "width": 595, "lines": [
        line("前 言"), line("论文写作的起因与说明。", y=172, size=12, bold=False),
    ]})
    result = assess_document_pages(pages)
    assert "引言" in result["missing_sections"]
    assert "摘要" not in result["missing_sections"]
    assert "英文摘要" not in result["missing_sections"]


@pytest.mark.parametrize("body_present", [True, False])
def test_chapter_bibliography_does_not_truncate_remaining_body_chapters(body_present):
    pages = native_thesis()
    if not body_present:
        pages[5]["lines"].pop(0)
    pages.insert(5, {"height": 842, "width": 595, "lines": [
        line("参考文献"), line("[1] Research publication.", y=180, size=12, bold=False),
    ]})
    result = assess_document_pages(pages)
    assert result["structure"]["observed_sections"]["主体"] is body_present


def test_peer_chapter_body_still_requires_actual_heading():
    pages = native_thesis(body_bold=False)
    pages[5]["lines"] = [row for row in pages[5]["lines"] if row["bbox"][1] != 132]
    assert "主体" in assess_document_pages(pages)["missing_sections"]


@pytest.mark.parametrize("page_index, missing", [(1, "摘要"), (2, "英文摘要")])
def test_running_header_does_not_restore_removed_abstract_heading(page_index, missing):
    pages = native_thesis(running_intro=True)
    pages[page_index]["lines"] = [row for row in pages[page_index]["lines"] if row["bbox"][1] != 132]
    assert missing in assess_document_pages(pages)["missing_sections"]


def test_normal_size_numbered_chapter_mention_is_not_a_prominent_body_heading():
    pages = native_thesis(body_bold=False)
    pages[5]["lines"][0] = line("第二章 方法研究", size=12, bold=False)
    assert "主体" in assess_document_pages(pages)["missing_sections"]


def test_split_native_chapter_title_tolerates_font_bbox_ascent_difference():
    pages = native_thesis(body_bold=False, running_intro=True)
    for page_index, number, title in [(4, "第1 章", "绪论"), (5, "第2 章", "方法研究"),
                                      (6, "第3 章", "结论")]:
        page = pages[page_index]
        page["lines"][1:2] = [line(number, x=210),
                              line(title, x=280, y=136, bold=page_index != 5)]
        page["lines"][1]["bbox"][2] = 260
    assert assess_document_pages(pages)["status"] == "accepted"


def thesis_with_unnumbered_chapter_titles():
    pages = native_thesis()
    for index, title, subsection in [(4, "绪论", "1.1 研究背景"),
                                     (5, "静态程序的语义建模", "2.1 模型构建"),
                                     (6, "结论与展望", "3.1 主要结论")]:
        pages[index]["lines"][:1] = [line("学位论文", x=85, y=72, size=9, bold=False),
                                     line(title, x=149, y=110),
                                     line(subsection, x=85, y=154, size=14)]
    pages[3]["lines"].extend([line("绪论 .......... 1"),
                              line("静态程序的语义建模 .......... 19"),
                              line("结论与展望 .......... 31")])
    return pages


def test_unnumbered_peer_heading_with_first_subsection_supplies_main_body():
    assessment = assess_document_pages(thesis_with_unnumbered_chapter_titles())
    assert assessment["stage"] == "complete"
    assert assessment["structure"]["observed_sections"]["主体"] is True


@pytest.mark.parametrize("altered_subsection", [None, "1.1 研究背景", "1.2 研究设计", "3.1 主要结论", "2.2 模型讨论"])
def test_unnumbered_title_and_contents_entry_alone_do_not_supply_main_body(altered_subsection):
    pages = thesis_with_unnumbered_chapter_titles()
    pages[5]["lines"][2:3] = [line(altered_subsection, x=85, y=154, size=14)] if altered_subsection else []
    assert assess_document_pages(pages)["missing_sections"] == ["主体"]


def test_body_prose_and_a_later_caption_do_not_supply_an_unnumbered_main_chapter():
    pages = thesis_with_unnumbered_chapter_titles()
    earlier_prose = line("这段解释没有独立的章标题，仍属于前一章。", x=90, y=86, size=12, bold=False)
    pages[5]["lines"].insert(1, earlier_prose)
    assert assess_document_pages(pages)["missing_sections"] == ["主体"]


@pytest.mark.parametrize('real_body', [True, False])
def test_reference_column_heading_does_not_end_the_core_body_scope(real_body):
    pages = native_thesis()
    for text, left, right in [('参考文献', 95, 138), ('方法', 264, 286), ('报告结果', 444, 488)]:
        item = line(text, y=620, size=10.5, x=left)
        item['bbox'][2] = right
        pages[4]['lines'].append(item)
    if not real_body:
        del pages[5]

    assessment = assess_document_pages(pages)
    assert assessment['structure']['observed_sections']['主体'] is real_body


def test_split_bilingual_bibliography_title_still_supplies_reference_evidence():
    pages = native_thesis()
    left = line('参考文献', x=160)
    left['bbox'][2] = 225
    pages[-1]['lines'][:1] = [left, line('References', x=243)]

    assert assess_document_pages(pages)['structure']['observed_sections']['参考文献'] is True


def thesis_with_centered_unnumbered_chapter_titles():
    pages = thesis_with_unnumbered_chapter_titles()
    for index, width in [(4, 34), (5, 174), (6, 82)]:
        page = pages[index]
        box = page['lines'][1]['bbox']
        box[0], box[2] = (page['width'] - width) / 2, (page['width'] + width) / 2
        page['lines'].insert(1, line("学位论文页眉", x=360, y=72, size=10.5, bold=False))
    return pages


def test_centered_unnumbered_chapter_titles_use_their_physical_centers():
    assessment = assess_document_pages(thesis_with_centered_unnumbered_chapter_titles())
    assert assessment["stage"] == "complete"
    assert assessment["structure"]["observed_sections"]["主体"] is True


@pytest.mark.parametrize("evidence", ["metadata_only", "off_center", "same_chapter"])
def test_centered_unnumbered_body_still_requires_a_peer_opening(evidence):
    pages = thesis_with_centered_unnumbered_chapter_titles()
    rows = pages[5]["lines"]
    if evidence == "metadata_only":
        rows[2:4] = [line("0 静态程序的语义建模", x=210, y=72, size=10.5, bold=False)]
    elif evidence == "off_center":
        rows[2]["bbox"][0::2] = [120, 294]
    else:
        rows[3]["text"] = "1.1 模型构建"

    assert assess_document_pages(pages)["missing_sections"] == ["主体"]


@pytest.mark.parametrize("ending", ["第三章 研究结论、对策建议与展望", "第三章 总讨论与结论"])
def test_final_chapter_combining_conclusions_with_discussion_or_recommendations(ending):
    pages = native_thesis()
    pages[6]["lines"][0] = line(ending)
    assert assess_document_pages(pages)["structure"]["observed_sections"]["结论"] is True


@pytest.mark.parametrize("actual_intro", [True, False])
def test_chapter_one_combined_introduction_and_literature_review(actual_intro):
    pages = native_thesis()
    pages[4]["lines"][0] = line(
        "Chapter 1 Introduction and Literature Review" if actual_intro else "Chapter 1 Literature Review")
    assert assess_document_pages(pages)["structure"]["observed_sections"]["引言"] is actual_intro


@pytest.mark.parametrize("aligned", [True, False])
def test_split_last_glyph_of_numbered_introduction(aligned):
    pages = native_thesis()
    left = {**line("第1章 绪", x=245, y=102), "bbox": [245, 102, 317, 118]}
    right_y = 102 if aligned else 144
    right = {**line("论", x=333, y=right_y), "bbox": [333, right_y, 349, right_y + 16]}
    pages[4]["lines"][:1] = [left, right]
    assert assess_document_pages(pages)["structure"]["observed_sections"]["引言"] is aligned
