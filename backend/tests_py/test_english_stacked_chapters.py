"""Recognize English chapter titles across source layouts and separators."""

from pathlib import Path

import pymupdf

from paper_compiler.frontend import build_paper
from paper_compiler.local_checks import detect_ir


PROSE = 'We analyze a document processing method and compare its accuracy across different samples.'


def english_thesis(path: Path, *, visible_conclusion=True, chapter_separator=None, conclusion_title=None):
    with pymupdf.open() as doc:
        def text_page(heading):
            page = doc.new_page()
            page.insert_text((56, 120), heading, fontsize=16)
            for i in range(8):
                page.insert_text((56, 165 + 20 * i), PROSE, fontsize=10)
            return page

        text_page('A Thesis')
        abstract = text_page('Abstract')
        abstract.insert_text((56, 355), 'Keywords: processing; analysis', fontsize=10)
        toc = doc.new_page()
        toc.insert_text((56, 115), 'Contents', fontsize=16)
        for i, label in enumerate(('Introduction', 'Comparative Study', conclusion_title or 'Conclusion', 'References')):
            toc.insert_text((56, 165 + 20 * i), f'{label} ......................... {i + 1}', fontsize=10)

        def chapter(number, title, subsection=None, *, displayed=True):
            page = doc.new_page()
            if chapter_separator is None:
                page.insert_text((56, 229), f'Chapter {number}', fontsize=20 if displayed else 8)
                page.insert_text((56, 295), title, fontsize=25 if displayed else 9)
            else:
                page.insert_text((56, 229), f'Chapter {number}{chapter_separator} {title}', fontsize=20)
            if subsection:
                page.insert_text((56, 355), subsection, fontsize=14)
            for i in range(8):
                page.insert_text((56, 380 + 20 * i), PROSE, fontsize=10)

        if chapter_separator is None:
            chapter(1, 'Introduction and Thesis Overview', '1.1 Scope')
        else:
            chapter(1, 'Introduction', '1.1 Research Background')
        chapter(2, 'Comparative Study', '2.1 Background')
        chapter(3, conclusion_title or ('Thesis Conclusion' if chapter_separator is None else 'Conclusion'),
                displayed=visible_conclusion)
        text_page('References')
        doc.save(path)
    return path


def test_stacked_english_chapter_headings_preserve_peer_body_and_conclusion(tmp_path):
    ir = build_paper(english_thesis(tmp_path / 'stacked.pdf'), include_citations=False,
                     allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['stage'] == 'complete'
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    assert not findings & {'引言', '主体', '结论'}


def test_small_stacked_labels_do_not_supply_a_missing_english_conclusion(tmp_path):
    ir = build_paper(english_thesis(tmp_path / 'stacked.pdf', visible_conclusion=False),
                     include_citations=False, allow_incomplete_structure=True)
    assert '结论' in ir['metadata']['document_admission']['structure']['missing_sections']


def test_selected_core_rule_accepts_native_conclusion_and_future_research(tmp_path):
    pdf = english_thesis(tmp_path / 'conclusion.pdf', chapter_separator='.',
                         conclusion_title='CONCLUSION AND FUTURE RESEARCH')
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)

    assert ir['metadata']['document_admission']['stage'] == 'complete'
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    assert '结论' not in findings
    assert '学术论文和科研成果目录' in findings


def test_selected_core_rule_does_not_accept_prose_about_conclusion_and_future_research(tmp_path):
    pdf = english_thesis(tmp_path / 'conclusion-mentioned.pdf', chapter_separator='.',
                         conclusion_title='CONCLUSION AND FUTURE RESEARCH WILL BE DISCUSSED SEPARATELY')
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)

    assert '结论' in ir['metadata']['document_admission']['structure']['missing_sections']
    assert '结论' in {item['token'] for item in detect_ir(ir, [34])['34']['findings']}


def test_terminal_period_after_english_chapter_number_preserves_intro(tmp_path):
    pdf = english_thesis(tmp_path / 'numbered.pdf', chapter_separator='.')
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['stage'] == 'complete'
    assert '引言' not in {item['token'] for item in detect_ir(ir, [34])['34']['findings']}


def test_decimal_chapter_label_does_not_supply_a_top_level_intro(tmp_path):
    pdf = english_thesis(tmp_path / 'decimal.pdf', chapter_separator='.1')
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    assert '引言' in ir['metadata']['document_admission']['structure']['missing_sections']
    assert '引言' in {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
