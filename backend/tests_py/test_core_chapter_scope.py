"""Required core chapters must come from the actual top-level body headings."""

import pymupdf
import pytest

from fast_local_detector import load_ir
from paper_compiler import frontend
from paper_compiler.local_checks import detect_ir
from test_paper_structure_compilation import thesis


@pytest.mark.parametrize('heading', ['⽬', '章'])
def test_split_contents_title_uses_its_visible_chinese_glyphs(tmp_path, monkeypatch, heading):
    pdf = tmp_path / 'split-contents.pdf'
    with pymupdf.open(thesis(tmp_path, missing='目录')) as doc:
        toc = doc.new_page(pno=4)
        toc.insert_text((265, 120), '目', fontname='china-s', fontsize=16)
        toc.insert_text((311, 120), '录', fontname='china-s', fontsize=16)
        doc.save(pdf)

    observe = frontend._observe

    def observe_compatibility_glyph(path):
        pages = observe(path)
        # PyMuPDF's built-in test font maps both glyphs to 目 on extraction.
        first, second = pages[4]['lines']
        assert (first['text'], second['text']) == ('目', '录')
        first['text'] = heading
        return pages

    monkeypatch.setattr(frontend, '_observe', observe_compatibility_glyph)
    ir = load_ir(pdf, allow_incomplete_structure=True)
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    assert ('目录' not in findings) is (heading == '⽬')


def test_small_organization_diagram_label_does_not_end_the_body(tmp_path):
    source = thesis(tmp_path)
    pdf = tmp_path / 'with-organization-diagram-label.pdf'
    with pymupdf.open(source) as doc:
        doc[5].insert_text((290, 689), '第四章 结论', fontname='china-s', fontsize=7)
        doc.save(pdf)
    ir = load_ir(pdf, allow_incomplete_structure=True)
    assert '主体' not in {item['token'] for item in detect_ir(ir, [34])['34']['findings']}


def test_repeated_chapter_number_does_not_hide_the_title(tmp_path):
    source = thesis(tmp_path, missing='第四章 结论')
    pdf = tmp_path / 'with-repeated-chapter-number.pdf'
    with pymupdf.open(source) as doc:
        conclusion = doc.new_page(pno=len(doc) - 1)
        conclusion.insert_text((50, 70), '第四章 第4章 全文总结', fontname='china-s', fontsize=16)
        conclusion.insert_text((50, 110), '本章汇总研究结论。', fontname='china-s', fontsize=11)
        doc.save(pdf)
    ir = load_ir(pdf, allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['stage'] == 'complete'
    assert '结论' not in {item['token'] for item in detect_ir(ir, [34])['34']['findings']}


@pytest.mark.parametrize('actual_intro', [True, False])
def test_split_chinese_intro_after_contents_requires_a_native_intro_page(tmp_path, actual_intro):
    pdf = tmp_path / 'split-intro.pdf'
    with pymupdf.open(thesis(tmp_path, missing='第一章 绪论')) as doc:
        toc = doc[4]
        toc.insert_text((110, 655), '第一章', fontname='china-s', fontsize=16)
        toc.insert_text((176, 655), '引言', fontname='china-s', fontsize=16)
        toc.insert_text((228, 655), '.........................   1', fontsize=11)
        if actual_intro:
            page = doc.new_page(pno=5)
            page.insert_text((256, 145), '第一章', fontname='china-s', fontsize=16)
            page.insert_text((320, 145), '引言', fontname='china-s', fontsize=16)
            page.insert_textbox((55, 185, 525, 700),
                                '本文说明选题背景和研究范围，并给出后续章节的研究安排。' * 15,
                                fontname='china-s', fontsize=11)
        doc.save(pdf)

    ir = load_ir(pdf, allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['structure']['observed_sections']['引言'] is actual_intro
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    assert ('引言' not in findings) is actual_intro
