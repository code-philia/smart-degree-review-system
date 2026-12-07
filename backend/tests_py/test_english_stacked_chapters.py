"""Recognize English chapter titles across source layouts and separators."""

from pathlib import Path

import pymupdf
import pytest

import run_bilingual_semantic_lint as semantic
from run_bilingual_semantic_lint import BILINGUAL_RULES, run
from paper_compiler.frontend import build_paper
from paper_compiler.local_checks import detect_ir


PROSE = 'We analyze a document processing method and compare its accuracy across different samples.'


def english_thesis(path: Path, *, visible_conclusion=True, chapter_separator=None,
                   conclusion_title=None, chapter_numbers=(1, 2, 3), native_intro=True,
                   chinese_abstract=True, chinese_abstract_title='摘要', contents_title='Contents'):
    with pymupdf.open() as doc:
        def text_page(heading):
            page = doc.new_page()
            page.insert_text((56, 120), heading, fontsize=16)
            for i in range(8):
                page.insert_text((56, 165 + 20 * i), PROSE, fontsize=10)
            return page

        text_page('A Thesis')
        if chinese_abstract:
            page = doc.new_page()
            page.insert_text((56, 120), chinese_abstract_title, fontsize=16, fontname='china-s')
            page.insert_text((56, 165), '本文比较不同样本中的文档处理方法，并验证识别准确率。', fontname='china-s')
            page.insert_text((56, 205), '关键词：文档处理；准确率', fontname='china-s')
        abstract = text_page('Abstract')
        abstract.insert_text((56, 355), 'Keywords: processing; analysis', fontsize=10)
        toc = doc.new_page()
        toc.insert_text((56, 115), contents_title, fontsize=16)
        for i, label in enumerate(('Introduction', 'Comparative Study', conclusion_title or 'Conclusion', 'References')):
            toc.insert_text((56, 165 + 20 * i), f'{label} ......................... {i + 1}', fontsize=10)

        def chapter(number, title, subsection=None, *, displayed=True):
            page = doc.new_page()
            if chapter_separator is None:
                page.insert_text((56, 229), f'Chapter {number}', fontsize=20 if displayed else 8)
                page.insert_text((56, 295), title, fontsize=25 if displayed else 9)
            elif displayed:
                page.insert_text((56, 229), f'Chapter {number}{chapter_separator} {title}', fontsize=20,
                                 fontname='china-s' if '—' in chapter_separator else 'helv')
            if subsection:
                page.insert_text((56, 355), subsection, fontsize=14)
            for i in range(8):
                page.insert_text((56, 380 + 20 * i), PROSE, fontsize=10)

        if chapter_separator is None:
            chapter(chapter_numbers[0], 'Introduction and Thesis Overview', '1.1 Scope', displayed=native_intro)
        else:
            chapter(chapter_numbers[0], 'Introduction', '1.1 Research Background', displayed=native_intro)
        chapter(chapter_numbers[1], 'Comparative Study', '2.1 Background')
        chapter(chapter_numbers[2], conclusion_title or ('Thesis Conclusion' if chapter_separator is None else 'Conclusion'),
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


@pytest.mark.parametrize('native_body', [True, False])
def test_stacked_background_intro_scopes_only_native_body_chapters(tmp_path, native_body):
    original = english_thesis(tmp_path / 'original.pdf')
    pdf = tmp_path / 'background-intro.pdf'
    with pymupdf.open(original) as doc:
        intro = doc[4]
        intro.add_redact_annot(pymupdf.Rect(52, 255, 560, 305))
        intro.apply_redactions()
        intro.insert_text((56, 310.5), 'Introduction and Background', fontsize=25)
        body = doc[5]
        if not native_body:
            body.add_redact_annot(pymupdf.Rect(52, 195, 560, 320))
            body.apply_redactions()
        body.insert_text((92, 345), 'Introduction', fontsize=14)
        body.insert_text((92, 550), 'Summary', fontsize=14)
        doc.save(pdf)

    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    admission = ir['metadata']['document_admission']
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    expected_missing = [] if native_body else ['主体']
    assert admission['structure']['missing_sections'] == expected_missing
    assert findings & {'引言', '主体', '结论'} == set(expected_missing)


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


@pytest.mark.parametrize('separator', [' -', ':', '.', ' —'])
def test_roman_numbered_english_body_chapters_supply_core_sections(tmp_path, separator):
    pdf = english_thesis(tmp_path / 'roman.pdf', chapter_separator=separator,
                         chapter_numbers=('I', 'II', 'III'))
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['stage'] == 'complete'
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}
    assert not findings & {'引言', '主体', '结论'}


def test_roman_chapter_toc_entries_cannot_supply_missing_body_titles(tmp_path):
    pdf = english_thesis(tmp_path / 'roman-missing.pdf', chapter_separator=' -',
                         chapter_numbers=('I', 'II', 'III'), native_intro=False, visible_conclusion=False)
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    assert {'引言', '结论'} <= set(ir['metadata']['document_admission']['structure']['missing_sections'])
    assert {'引言', '结论'} <= {item['token'] for item in detect_ir(ir, [34])['34']['findings']}


def test_english_thesis_requires_a_chinese_abstract(tmp_path):
    pdf = english_thesis(tmp_path / 'single-abstract.pdf', chapter_separator=':', chinese_abstract=False)
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    admission = ir['metadata']['document_admission']
    assert admission['stage'] == 'partial' and admission['structure']['profile'] == 'english-thesis'
    assert admission['structure']['missing_sections'] == ['摘要']
    assert admission['structure']['abstract_sections']['英文摘要']['status'] == 'complete'
    findings = detect_ir(ir, [34])['34']['findings']
    assert any(item['message'].startswith('缺少中文摘要') for item in findings)
    assert all('缺少英文摘要' not in item['message'] for item in findings)
    result = run(pdf, sorted(BILINGUAL_RULES), allow_incomplete_structure=True)
    assert all(rule['outcome'] == 'inconclusive' and not rule['findings'] for rule in result['rule_runs'])


def test_scan_in_english_front_matter_does_not_prove_the_second_abstract_is_absent(tmp_path):
    original = english_thesis(tmp_path / 'original.pdf', chapter_separator=':', chinese_abstract=False)
    scanned = tmp_path / 'possible-scanned-abstract.pdf'
    with pymupdf.open(original) as doc:
        page = doc.new_page(pno=2)
        raster = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
        raster.clear_with(176)
        page.insert_image(page.rect, pixmap=raster)
        doc.save(scanned)

    result = run(scanned, sorted(BILINGUAL_RULES), allow_incomplete_structure=True)
    assert all(rule['outcome'] == 'inconclusive' for rule in result['rule_runs'])


@pytest.mark.parametrize('title', ['摘要', '中文摘要'])
def test_english_thesis_with_two_abstracts_still_runs_both_comparisons(tmp_path, monkeypatch, title):
    bilingual = english_thesis(tmp_path / 'both-abstracts.pdf', chapter_separator=':', chinese_abstract_title=title)
    compared = []

    def compare_keywords(prompt, facts):
        assert facts['chinese_keywords'] and facts['english_keywords']
        compared.append('keywords')
        return {'outcome': 'consistent'}, {}

    def compare_abstracts(ir, facts):
        assert facts['chinese_abstract'] and facts['english_abstract']
        compared.append('abstracts')
        return {'execution_status': 'completed', 'outcome': 'passed', 'findings': []}

    monkeypatch.setattr(semantic, '_request_keyword_json', compare_keywords)
    monkeypatch.setattr(semantic, '_run_aligned_abstract', compare_abstracts)
    run(bilingual, sorted(BILINGUAL_RULES))
    assert sorted(compared) == ['abstracts', 'keywords']


@pytest.mark.parametrize('title, expected', [('List of Contents', True), ('List of Figures', False)])
def test_list_of_contents_title_is_typed_as_toc(tmp_path, title, expected):
    pdf = english_thesis(tmp_path / 'contents-title.pdf', contents_title=title)
    ir = build_paper(pdf, include_citations=False, allow_incomplete_structure=True)
    findings = {item['token'] for item in detect_ir(ir, [34])['34']['findings']}

    assert any(node['kind'] == 'ToC' for node in ir['nodes']) is expected
    assert ('目录' not in findings) is expected
