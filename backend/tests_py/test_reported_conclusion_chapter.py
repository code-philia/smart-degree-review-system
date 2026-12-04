"""A main conclusion chapter is valid when introductions are subsections."""
from pathlib import Path
import sys

import pymupdf
import pytest

from paper_compiler.document_admission import assess_pdf
from test_paper_structure_compilation import thesis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_paper_document import check_document
from fast_local_detector import run


@pytest.mark.parametrize('native_title', [True, False])
def test_numbered_conclusion_chapter_with_numbered_subsection_introduction(tmp_path, native_title):
    path = tmp_path / 'subsection-introduction.pdf'
    with pymupdf.open(thesis(tmp_path, missing='第一章 绪论')) as doc:
        doc[5].insert_text((55, 94), '2.1 引言', fontsize=14, fontname='china-s')
        doc[6].insert_text((55, 94), '3.1 实验评估', fontsize=14, fontname='china-s')
        if native_title:
            doc[7].add_redact_annot(pymupdf.Rect(30, 40, 320, 85))
            doc[7].apply_redactions()
            doc[7].insert_text((230, 106), '第 5 章 结论与展望', fontsize=16, fontname='china-s')
        else:
            doc.delete_page(7)
            doc[4].insert_text((50, 700), '第 5 章 结论与展望 ................... 55', fontname='china-s')
            doc[6].insert_text((190, 670), '第 5 章 结论与展望', fontsize=10, fontname='china-s')
        doc.save(path)

    assessment = assess_pdf(path)
    proof = check_document(path)
    assert assessment['structure']['observed_sections']['引言']
    assert assessment['structure']['observed_sections']['结论'] is native_title
    assert ('结论' in proof['structure']['missing_sections']) is not native_title
    if native_title:
        result = run(path, [34], allow_incomplete_structure=True)['rules']['34']
        assert result['status'] == 'completed'
        assert all('缺少结论' not in finding['message'] for finding in result['findings'])
