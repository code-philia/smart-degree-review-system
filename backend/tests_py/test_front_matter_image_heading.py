'''Regression coverage for a thesis abstract whose heading is printed as an image.'''
from pathlib import Path
import sys

import pymupdf
import pytest

from paper_compiler.document_admission import assess_pdf
from paper_compiler.local_checks import core_parts, detect_ir
from test_paper_structure_compilation import PROSE, thesis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_paper_document import check_document
from fast_local_detector import load_ir
from paper_model_bilingual_rules import extract_bilingual_facts


@pytest.mark.parametrize('case', ['complete', 'no-image', 'no-prose', 'no-keywords', 'after-contents', 'decorative-image'])
def test_english_abstract_with_bitmap_heading_uses_native_prose_and_keywords(tmp_path, case):
    source = thesis(tmp_path, missing='Abstract')
    path = tmp_path / 'bitmap-abstract.pdf'
    with pymupdf.open(source) as document, pymupdf.open() as image_document:
        image = image_document.new_page(width=90, height=20)
        image.insert_text((2, 16), 'ABSTRACT', fontsize=17, fontname='hebo')
        page = document.new_page(pno=2)
        if case != 'no-image':
            box = (35, 113, 125, 133) if case == 'decorative-image' else (252, 113, 342, 133)
            page.insert_image(pymupdf.Rect(box), pixmap=image.get_pixmap())
        prose = ('We evaluate our document analysis method on a scholarly corpus. '
                 'Figure 4 explains the search strategy. ') * 12
        if case != 'no-prose':
            assert page.insert_textbox((80, 160, 505, 650), prose, fontsize=12) >= 0
        continuation = document.new_page(pno=3)
        if case != 'no-prose':
            assert continuation.insert_textbox((80, 120, 505, 415), prose, fontsize=12) >= 0
        if case != 'no-keywords':
            if case == 'after-contents':
                continuation.insert_text((252, 100), 'Contents', fontsize=16)
            continuation.insert_text((80, 430), 'Keywords: analysis; corpora; evaluation', fontsize=12)
        document.save(path)

    proof = check_document(path)
    analysis = assess_pdf(path)
    ir = load_ir(path, allow_incomplete_structure=True)
    complete = case == 'complete'
    assert proof['compiled'] is True
    assert ('英文摘要' not in proof['structure']['missing_sections']) is complete
    assert ('英文摘要' not in analysis['structure']['missing_sections']) is complete
    assert core_parts(ir)['英文摘要'] is complete
    assert ('英文摘要' not in [f['token'] for f in detect_ir(ir, [34])['34']['findings']]) is complete
    if complete:
        assert proof['structure']['abstract_sections']['英文摘要']['page_number'] == 3
        flags = detect_ir(ir, [37])['37']['findings']
        assert {f['location']['page_number'] for f in flags if f['token'] == 'Figure 4'} == {3, 4}
        facts = extract_bilingual_facts(ir)
        assert 'We evaluate our document analysis method' in facts['english_abstract']
        assert facts['locations']['english_abstract']['page_number'] == 3

        removed = {node['id'] for node in ir['nodes']
                   if any(span.get('page_index') in {2, 3} for span in node['provenance'])}
        ir['nodes'] = [node for node in ir['nodes'] if node['id'] not in removed]
        for node in ir['nodes']:
            node['children'] = [child for child in node['children'] if child not in removed]
        assert core_parts(ir)['英文摘要'] is False


@pytest.mark.parametrize('final_title', ['第 4 章 研究结论与政策启示', '第 4 章 实验分析'])
def test_policy_implications_conclusion_requires_the_actual_chapter(tmp_path, final_title):
    path = tmp_path / 'policy-implications.pdf'
    with pymupdf.open(thesis(tmp_path, missing='第四章 结论')) as document:
        page = document.new_page(pno=8)
        page.insert_text((190, 145), final_title, fontname='china-s', fontsize=16)
        page.insert_text((80, 198), '4.1 研究结论', fontname='china-s', fontsize=14)
        page.insert_textbox((80, 237, 520, 650), PROSE, fontname='china-s', fontsize=12)
        document.save(path)

    expected = '政策启示' in final_title
    proof = check_document(path)
    assert proof['compiled'] is True
    assert ('结论' not in proof['structure']['missing_sections']) is expected
    ir = load_ir(path, allow_incomplete_structure=True)
    assert core_parts(ir)['结论'] is expected
    assert ('结论' not in [f['token'] for f in detect_ir(ir, [34])['34']['findings']]) is expected
