"""Native section recovery for a PDF that draws headings without a character map."""

import pymupdf
import pytest

from fast_local_detector import load_ir
from paper_compiler.local_checks import detect_ir


PROSE = '本文提出文档分析方法，比较已有研究，并通过实验检验该方法的有效性。'
EMPTY_CMAP = b'''/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
endcmap
CMapName currentdict /CMap defineresource pop
end
end
'''


def thesis_with_unmapped_headings(tmp_path, *, bibliography=True, bibliography_title=True,
                                 mapped_references=False):
    path = tmp_path / 'paper.pdf'
    with pymupdf.open() as doc:
        def page_with_heading(label, rendered, body, *, damaged=True):
            page = doc.new_page()
            if label:
                page.insert_text((402, 76), label, fontname='china-s', fontsize=9)
            if rendered:
                font = 'hebo' if damaged else 'china-s'
                width = pymupdf.get_text_length(rendered, fontname=font, fontsize=16)
                page.insert_text(((page.rect.width - width) / 2, 143), rendered,
                                 fontname=font, fontsize=16)
            for index, line in enumerate(body):
                page.insert_text((85, 177 + 20 * index), line, fontname='china-s', fontsize=12)
            return page

        page_with_heading('', '硕士学位论文', [PROSE] * 4, damaged=False)
        page_with_heading('摘 要', '!@', [PROSE] * 4 + ['关键词：文档；分析'])
        page_with_heading('', 'Abstract', ['The study proposes a document analysis method.'] * 4
                          + ['Keywords: documents; analysis'], damaged=False)
        page_with_heading('目 录', '#$', [
            '摘要 .......................... 1',
            '绪论 .......................... 3',
            '方法研究 ...................... 5',
            '讨论与总结 .................... 10',
        ])
        page_with_heading('第1章 绪论', '%1?~!', ['1.1 研究背景'] + [PROSE] * 4)
        page_with_heading('第1章 绪论', '', [PROSE] * 4)
        page_with_heading('第1章 绪论', '', [PROSE] * 4)
        page_with_heading('第2章 方法研究', '%2?~!^&', ['2.1 方法'] + [PROSE] * 4)
        page_with_heading('第3章 讨论与总结', '%3?~!^&$', ['3.1 讨论'] + [PROSE] * 4)
        page_with_heading('第3章 讨论与总结', '', [PROSE] * 4)
        page_with_heading('第3章 讨论与总结', '', [PROSE] * 4)
        references = [f'[{i}] Author. Study, 202{i}.' for i in range(1, 5)]
        page_with_heading('参考文献', ('MAPS' if mapped_references else '$&!@') if bibliography_title else '',
                          references if bibliography else [PROSE] * 4, damaged=not mapped_references)
        page_with_heading('参考文献', '', references if bibliography else [PROSE] * 4)
        page_with_heading('参考文献', '', references if bibliography else [PROSE] * 4)
        page_with_heading('学术论文和科研成果目录', '!?&$*^%{~+#', [
            '已发表论文', '[1] Author. Study, 2025.',
        ])

        damaged_font = next(xref for xref, _, _, _, resource, *_ in doc[1].get_fonts()
                            if resource == 'hebo')
        cmap = doc.get_new_xref()
        doc.update_object(cmap, '<<>>')
        doc.update_stream(cmap, EMPTY_CMAP)
        doc.xref_set_key(damaged_font, 'ToUnicode', f'{cmap} 0 R')
        doc.save(path)
    return path


def test_unmapped_section_headings_use_corroborating_source_evidence(tmp_path):
    ir = load_ir(thesis_with_unmapped_headings(tmp_path), allow_incomplete_structure=True)
    assert ir['metadata']['document_admission']['stage'] == 'complete'
    result = detect_ir(ir, [34])['34']
    assert {finding['token'] for finding in result['findings']} == {
        '原创性声明', '使用授权说明',
    }


@pytest.mark.parametrize('scenario', [
    {'bibliography': False}, {'bibliography_title': False}, {'mapped_references': True},
])
def test_unmapped_heading_recovery_requires_corresponding_title_and_native_entries(tmp_path, scenario):
    ir = load_ir(thesis_with_unmapped_headings(tmp_path, **scenario), allow_incomplete_structure=True)
    assert '参考文献' in ir['metadata']['document_admission']['structure']['missing_sections']
