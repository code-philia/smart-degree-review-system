from pathlib import Path
import sys

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line, detect_lines, detect_pdf


def row(page, text, y, left=85, right=525, *, size=(), math=()):
    return Line(page, text, (left, y, right, y + 13), 612, 842,
                span_sizes=size, math_ranges=math)


@pytest.mark.parametrize('marker_size', [8, 12])
def test_cross_page_raised_citation_uses_physical_page_of_missing_number(marker_size):
    first = '已有研究提出了基线[185,'
    second = '186,187]。后续研究重复了该过程。'
    opening = first.index('[')
    closing = second.index(']') + 1
    lines = [row(1, '第1章 绪论', 120),
             row(1, first, 701, size=((0, opening, 12), (opening, len(first), marker_size))),
             row(1, '41', 748, 302, 315), row(2, '学位论文', 72),
             row(2, second, 104, size=((0, closing, marker_size), (closing, len(second), 12))),
             row(3, '参考文献', 120), row(3, '[185] Author. Study one.', 160),
             row(3, '[186] Author. Study two.', 190)]
    results = detect_lines(lines, [22, 24])
    missing = results['22']['findings']
    unused = results['24']['findings']
    if marker_size == 8:
        assert [(f['token'], f['page']) for f in missing] == [('187', 2)]
        start, end = missing[0]['text_range']
        assert second[start:end] == '187'
        assert unused == []
    else:
        assert missing == []
        assert [f['token'] for f in unused] == ['185', '186']


@pytest.mark.parametrize('font_name', ['symb', 'tiro'])
def test_number_bracketed_by_native_curves_proves_its_formula_target(tmp_path, font_name):
    pdf = tmp_path / 'outlined-equation.pdf'
    with pymupdf.open() as source:
        page = source.new_page(width=612, height=842)
        page.insert_text((85, 120), 'Chapter 1 Methods')
        page.insert_text((195, 220), 'x = a + b', fontname='symb')
        page.insert_text((500, 220), '5.3', fontname=font_name, fontsize=12)
        page.insert_text((500, 260), '5.4', fontname=font_name, fontsize=12)

        def parenthesis(x, y, sign):
            shape = page.new_shape()
            shape.draw_bezier((x, y - 9), (x + 4 * sign, y - 7),
                              (x + 4 * sign, y), (x, y + 2))
            shape.draw_bezier((x, y + 2), (x + 3 * sign, y),
                              (x + 3 * sign, y - 7), (x, y - 9))
            shape.finish(fill=(0, 0, 0), color=None)
            shape.commit()

        parenthesis(499.8, 220, -1)
        parenthesis(500.2 + pymupdf.get_text_length('5.3', fontname=font_name, fontsize=12), 220, 1)
        parenthesis(499.8, 260, -1)
        page.insert_text((85, 320), 'Apply equation (5.3) and check equation (5.4).')
        source.save(pdf)

    rule = detect_pdf(pdf, [18])['rules']['18']
    assert rule['status'] == 'completed'
    assert [f['token'] for f in rule['findings']] == ['5.4']


def test_formula_word_inside_a_margin_tag_requires_adjacent_math():
    lines = [row(1, '第1章 绪论', 40), row(1, '(2-1)', 90, 480),
             row(1, '𝑥=', 160, 185, 212, math=((0, 2),)),
             row(1, '𝑎+𝑏', 160, 220, 270, math=((0, 3),)),
             row(1, '（式4-6）', 160, 465, 525),
             row(1, '这一段仅为说明。', 190), row(1, '（式4-7）', 190, 465, 525),
             row(1, '采用式（4-6）和式（4-7）计算。', 240)]
    rule = detect_lines(lines, [18])['18']
    assert [f['token'] for f in rule['findings']] == ['4-7']


def test_centered_tag_below_fragmented_multiline_display_proves_formula_target():
    lines = [row(1, '第1章 绪论', 40), row(1, '(1)', 90, 480),
             row(1, '=', 220, 156, 162, math=((0, 1),)),
             row(1, '+', 220, 340, 347, math=((0, 1),)),
             row(1, '+', 248, 114, 121, math=((0, 1),)),
             row(1, '−', 248, 236, 243, math=((0, 1),)),
             row(1, '−', 268, 200, 206, math=((0, 1),)),
             row(1, '(49)', 294, 295, 315),
             row(1, '采用式（49）计算。', 315),
             row(1, '序号居中展示，不对应公式。', 374),
             row(1, '(50)', 393, 295, 315), row(1, '另查式（50）。', 420)]
    rule = detect_lines(lines, [18])['18']
    assert [f['token'] for f in rule['findings']] == ['50']


def test_circular_chart_counts_do_not_become_references(tmp_path):
    pdf = tmp_path / 'chart-counts.pdf'
    with pymupdf.open() as source:
        page = source.new_page(width=612, height=842)
        page.insert_text((85, 120), 'Chapter 1 Methods')
        page.insert_text((85, 150), 'Earlier studies [1] describe the approach.')
        for i, (x, y, angle) in enumerate(((245, 221, 65), (348, 225, -65),
                                          (245, 341, -65), (347, 340, 65), (349, 280, 0))):
            point = pymupdf.Point(x, y)
            page.insert_text(point, f'[{500+i}]', fontsize=5, morph=(point, pymupdf.Matrix(angle)))
        page.insert_text((260, 250), '[25.25%]', fontsize=5)
        page.insert_text((288, 282), '[74.75%]', fontsize=5)
        page.insert_text((85, 380), 'Figure 1. Count distribution from [99].')
        refs = source.new_page(width=612, height=842)
        refs.insert_text((85, 100), 'References')
        refs.insert_text((85, 130), '[1] Author. Example study.')
        refs.insert_text((85, 155), '[502] Author. A different study.')
        source.save(pdf)

    results = detect_pdf(pdf, [22, 24])['rules']
    assert [f['token'] for f in results['22']['findings']] == ['99']
    assert [f['token'] for f in results['24']['findings']] == ['502']
