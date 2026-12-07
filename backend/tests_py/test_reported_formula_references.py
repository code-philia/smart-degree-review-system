"""Regressions for long display equations and explicit source formula references."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line, detect_lines


def line(page, text, y, left=85, right=525):
    return Line(page, text, (left, y, right, y + 14), 595, 842)


def test_full_width_display_equation_proves_its_number_without_promoting_prose():
    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '𝑥̇ = 𝑓(𝑥) + Δ𝑦(𝑡) − 𝛼 sin(𝑥) + Δ𝑦(𝑡) (5-12)', 160),
        line(1, 'x=1+2 is the setup count for this analysis (5-99)', 220),
        line(2, '依据式（5-12）求得候选时滞。', 300),
        line(2, '另按式（5-99）计算。', 330),
    ]
    result = detect_lines(lines, [18])['18']
    assert result['status'] == 'completed'
    assert [finding['token'] for finding in result['findings']] == ['5-99']


def test_standalone_arithmetic_with_a_chinese_label_proves_its_equation_number():
    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '(2-1)', 95, left=480),
        line(2, '数值按式（3-1）计算。', 390),
        line(2, '二期样本占比 = （25 + 75）/ 250 × 100% = 40% （3-1）', 425, left=130, right=520),
        line(2, '按原始记录核查每组分子。', 457),
        line(2, '另按式（3-2）、式（3-3）计算。', 478),
        line(2, '当前口径的样本占比 = 40%（详见原记录）（3-2）', 500, left=130, right=520),
        line(2, '口径列表占比 = 40%–50% （3-3）', 528, left=130, right=520),
    ]
    result = detect_lines(lines, [18])['18']
    assert result['status'] == 'completed'
    assert [finding['token'] for finding in result['findings']] == ['3-2', '3-3']


@pytest.mark.parametrize(('expression', 'left', 'right'), [
    ('(1/v) ∂ψ(r,t)/∂t = Ω·∇(D) − Σψ + Q', 110, 526),
    ('v = C₀ · j + α, j = jg + jl', 228, 407),
])
def test_native_display_expression_proves_its_label(expression, left, right):
    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '(2-1)', 100, left=480),
        line(1, expression + '  (2-2)', 160, left=left, right=right),
        line(1, 'x = the result is expressed by · a factor (2-3)', 195, left=left, right=right),
        line(1, '分别根据式（2-2）和式（2-3）计算。', 230),
    ]
    result = detect_lines(lines, [18])['18']
    assert [finding['token'] for finding in result['findings']] == ['2-3']


def test_period_before_native_formula_tag_keeps_adjacent_expression_identity():
    def math(text, bounds):
        return Line(1, text, bounds, 595, 842, math_ranges=((0, len(text)),))

    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '(3-1)', 90, left=480),
        math('𝑝𝑞=𝑃𝑞/∑', (90, 150, 136, 161)),
        math('𝑞′', (136, 153, 143, 161)),
        math('𝑃𝑞′', (145, 150, 157, 162)),
        line(1, '。（3-3）', 149, left=158, right=196),
        math('𝑝𝑞=𝑃𝑞/∑', (90, 185, 136, 196)),
        line(1, '补充说明。', 184, left=136, right=195),
        line(1, '。（3-4）', 184, left=197, right=235),
        math('𝑝𝑞=𝑃𝑞/∑', (90, 225, 136, 236)),
        line(1, '。（3-5）', 224, left=177, right=215),
        line(2, '依式（3-3）、式（3-4）和式（3-5）计算。', 240),
    ]
    result = detect_lines(lines, [18])['18']
    assert [finding['token'] for finding in result['findings']] == ['3-4', '3-5']


@pytest.mark.parametrize('source', [
    '见 Li 与 Zhang[16] 的2017年作者稿第12–13页，式(24)–(26)',
    '所引文献第69–72页，式(29)–(30)',
    '文献[16]中提出的式(24)',
])
def test_external_formula_attribution_preserves_later_local_references(source):
    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '(5-1)', 90, left=480),
        line(1, source + '，再依式(5-98)计算。', 160),
        line(1, '本文的作者稿第12页，式(5-99)用于比较。', 220),
    ]
    result = detect_lines(lines, [18])['18']
    assert [finding['token'] for finding in result['findings']] == ['5-98', '5-99']


def test_external_formula_footnote_does_not_require_document_local_equations():
    lines = [
        line(1, '第1章 绪论', 40),
        line(1, '见所引用文献第12页，', 650),
        line(1, '式（24）中给出了该推导。', 667),
    ]
    result = detect_lines(lines, [18])['18']
    assert result['status'] == 'completed'
    assert result['findings'] == []
