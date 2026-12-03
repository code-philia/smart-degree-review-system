"""Required core chapters must come from the actual top-level body headings."""

import pymupdf

from fast_local_detector import load_ir
from paper_compiler.local_checks import detect_ir
from test_paper_structure_compilation import thesis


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
