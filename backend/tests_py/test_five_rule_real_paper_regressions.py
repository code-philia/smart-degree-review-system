import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line, detect_lines


def line(page, text, y=100, x0=60, height=12):
    return Line(page, text, (x0, y, 540, y + height), 600, 800)


class RealPaperRegressionTests(unittest.TestCase):
    def test_mixed_citation_lists_and_ranges_count_as_citations(self):
        body = ('第1章 绪论',
                '已有工作[20,80]、[4,85-92]、[25,58,98]、[93,109-111]和[4,119-120]。')
        lines = [line(1, body[0], 60), line(1, body[1], 120),
                 line(2, '参考文献', 40)]
        for index, number in enumerate((80, 87, 88, 90, 98, 110, 119, 120, 130)):
            lines.append(line(2, f'[{number}] 作者. 文献标题', 80 + index * 24))
        result = detect_lines(lines, [24])['24']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['130'])

    def test_formula_hyphen_and_dot_identify_the_same_target(self):
        lines = [line(1, '第2章 方法', 60),
                 line(1, '依据公式(2-1)计算，另见公式(2-9)。', 120),
                 line(1, '(2.1)', 200, 490)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['2-9'])

    def test_unicode_dash_formula_reference_is_still_checked(self):
        lines = [line(1, '第2章 方法', 60),
                 line(1, '依据公式(2–1)计算，另见公式(2—9)。', 120),
                 line(1, '(2.1)', 200, 490)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['2—9'])

    def test_centered_equation_with_inline_number_counts_as_a_target(self):
        lines = [line(1, '第2章 方法', 60),
                 line(1, '采用公式(2-2)和公式(2-3)，另见公式(2-9)。', 120),
                 line(1, '(2-1)', 150, 490),
                 Line(1, 'Arel = Aset / Aref （2-2）', (247, 190, 383, 204), 600, 800),
                 Line(1, 'q = m × v （2-3）', (264, 218, 366, 232), 600, 800),
                 Line(1, '结果使用另一组样本（2-9）', (243, 248, 387, 262), 600, 800)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['2-9'])

    def test_wide_display_equation_with_encoded_subscript_counts_as_a_target(self):
        def wide_row(text, y):
            return Line(2, text, (86, y, 527, y + 15), 600, 800,
                        ((0, 2, 12), (2, 5, 8.52), (5, len(text), 12)))

        lines = [line(1, '第1章 方法', 60),
                 line(1, '按式（5.3）计算，与式（5.8）及式（5.9）对比。', 120),
                 line(1, '(5.1)', 150, 490),
                 wide_row('𝛥𝐷ୱୣୡ(𝑐) = 𝐷(𝑎) − 𝐷(𝑏)(5.3)', 145),
                 wide_row('𝛥𝐷ୱୣୡ(𝑐) = 𝐷(𝑎) − 𝐷(𝑏) 用于比较（5.9）', 190)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['5.8', '5.9'])

    def test_wrapped_display_equation_with_native_chinese_subscripts_counts_as_a_target(self):
        def equation_row(text, bbox, subscript):
            start = text.index(subscript)
            end = start + len(subscript)
            return Line(1, text, bbox, 600, 800,
                        ((0, start, 12), (start, end, 8.4), (end, len(text), 12)))

        lines = [line(1, '第4章 方法', 60),
                 line(1, '依据公式(4-6)计算，另见公式(4-9)。', 120),
                 line(1, '(4-1)', 150, 490),
                 equation_row('Q(t) = bD组别 +', (145, 193, 512, 210), '组别'),
                 equation_row('cD变化 × u + v（4-6）', (110, 224, 561, 241), '变化'),
                 equation_row('Q(t) = kD组别 +', (145, 330, 512, 347), '组别'),
                 Line(1, 'cD是正文 × u（4-9）', (110, 360, 561, 377), 600, 800)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['4-9'])

    def test_spaced_labels_on_fragmented_equations_normalize_math_italic_suffixes(self):
        lines = [line(1, 'Chapter 2 Methods', 60),
                 Line(1, '𝑞𝑡 + 𝜀𝑡\u2001(2𝑎)', (200, 180, 277, 195), 600, 800),
                 Line(1, '𝑞𝑡 + 𝜈𝑡\u2001(2𝑏)', (200, 210, 277, 225), 600, 800),
                 line(1, 'The study uses three cohorts\u2001(2c)', 240),
                 line(1, '(2-1)', 270, 490),
                 line(2, 'Equation (2a) and equation (2b) give the estimates. See equation (2c).', 120)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['2c'])

    def test_model_qualified_local_equation_number_requires_matching_display_label(self):
        lines = [line(1, 'Chapter 3 Methods', 60),
                 Line(1, 'Model 3, eq. (2)', (288, 115, 359, 127), 600, 800),
                 Line(1, 'Model 3, eq. (9)', (288, 140, 359, 152), 600, 800),
                 Line(1, 'Model 4, eq. (2)', (288, 165, 359, 177), 600, 800),
                 line(1, 'For our separate calculation see equation (2).', 190),
                 line(2, '(3.2)', 225, 490)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['text_excerpt'] for item in result['findings']],
                         ['Model 3, eq. (9)', 'Model 4, eq. (2)',
                          'For our separate calculation see equation (2).'])

    def test_math_font_fragments_can_identify_numbered_display_equations(self):
        lines = [line(1, '第4章 方法', 60),
                 line(1, '依据式（4-8）、式（4-9）和式（4-10）计算，另见式（4-11）。', 120),
                 line(1, '(4-1)', 150, 490),
                 Line(1, 'in =', (292, 186, 320, 218), 600, 800),
                 Line(1, 'Ƹ Ǜǎ푖ႅ（4-8）', (334, 181, 409, 232), 600, 800, math_ranges=((0, 7),)),
                 Line(1, 'ƻ푖 = min 1, Ǚ푖（4-9）', (252, 270, 378, 315), 600, 800,
                      math_ranges=((0, 2), (12, 14))),
                 Line(1, '采用另一组样本（4-10）', (247, 330, 380, 350), 600, 800),
                 Line(1, 'Ƹ Ǜǎ푖ႅ（4-11）', (334, 375, 409, 425), 600, 800, math_ranges=((0, 7),))]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['4-10', '4-11'])

    def test_malformed_numeric_bracket_does_not_crash_detection(self):
        lines = [line(1, '第1章 绪论', 60),
                 line(1, '范围[1-3-5]不是文献引用，已有研究[1]。', 100),
                 line(2, '参考文献', 40),
                 line(2, '[1] 作者. 文献', 80),
                 line(2, '[2] 作者. 文献', 110)]
        result = detect_lines(lines, [22])['22']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_array_indexes_are_not_missing_bibliography_citations(self):
        lines = [line(1, '第1章 绪论', 60),
                 line(1, '已有研究[99]提出方法。', 100),
                 line(1, 'Root = Lh [0] (4.13)', 130),
                 line(1, 'a=[0]*n; i=0', 160),
                 line(2, '参考文献', 40),
                 line(2, '[1] 作者. 已引用文献', 80),
                 line(2, '[2] 作者. 另一文献', 110)]
        result = detect_lines(lines, [22])['22']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['99'])

    def test_code_index_does_not_count_as_reference_use(self):
        lines = [line(1, '第1章 绪论', 60),
                 line(1, '已有研究[2]提出方法。', 100),
                 line(1, 'a[1] = value', 130),
                 line(2, '参考文献', 40),
                 line(2, '[1] 作者. 未引用文献', 80),
                 line(2, '[2] 作者. 已引用文献', 110)]
        result = detect_lines(lines, [24])['24']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['token'] for item in result['findings']], ['1'])

    def test_prose_citations_after_model_names_percent_and_slash_are_kept(self):
        lines = [line(1, '第1章 绪论', 60),
                 line(1, 'Hibernus++[56]和Conformer[75]已有相关研究。', 100),
                 line(1, '性能提升40%[46]，另见I/O调度[69]。', 130),
                 line(2, '参考文献', 40)]
        for index, number in enumerate((46, 56, 69, 75)):
            lines.append(line(2, f'[{number}] 作者. 文献', 80 + index * 25))
        result = detect_lines(lines, [24])['24']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_exact_chapter_heading_beats_earlier_prefix_description(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 9):
            title = f'第{logical}章 章节{logical}'
            lines.append(line(1, f'{title}........{logical}', 75 + logical * 22))
            lines.append(line(logical + 2, title, 90, height=17))
        lines.append(line(4, '第3章 章节3：概览', 110, height=12))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_chapter_name_inside_overview_figure_is_not_heading(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 9):
            title = f'第{logical}章 章节{logical}'
            lines.append(line(1, f'{title}........{logical}', 75 + logical * 22))
            lines.append(line(logical + 2, title, 90, height=17))
        lines.append(line(4, '第3章 章节3', 430, height=6))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])


if __name__ == '__main__':
    unittest.main()
