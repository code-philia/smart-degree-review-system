import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line, detect_lines, detect_pdf


def line(page, text, y=100, x0=60):
    return Line(page, text, (x0, y, 540, y + 12), 600, 800)


class FiveRuleDetectorTests(unittest.TestCase):
    def test_external_equation_attribution_preserves_missing_local_target(self):
        body = [line(1, '第1章 绪论', 50), line(1, '文献[2]式（7）给出了边界条件。', 100),
                line(1, '采用所引版本第 7 页', 125), line(1, '式（8）中的表达。', 145),
                line(1, '本文式（9）给出了验证结果。', 185),
                Line(1, '(1-1)', (475, 250, 520, 262), 600, 800)]
        findings = detect_lines(body, [18])['18']['findings']
        self.assertEqual([item['token'] for item in findings], ['9'])

    def test_declared_symbolic_display_has_a_native_equation_target(self):
        body = [line(1, '第1章 绪论', 50), line(1, '指令写为（1-1）：', 100),
                line(1, 'PROC_101[AXIS_3]/2-[#59][Trace](1-1)', 129),
                line(1, '本文基于式（1-1）和式（1-2）继续计算。', 145)]
        findings = detect_lines(body, [18])['18']['findings']
        self.assertEqual([item['token'] for item in findings], ['1-2'])

    def test_legal_publication_year_and_docket_are_not_reference_numbers(self):
        body = [line(1, '第1章 绪论', 50), line(1, 'Commission Decision, [1999] OJ L53/1.', 100),
                line(1, 'Example v Commission, [2007] ECR II-3601.', 120),
                line(1, '参见某机关处理字[2015]15 号行政处罚决定。', 140),
                line(1, '另见本文讨论对应的参考文献[99]。', 160)]
        bibliography = [line(2, '参考文献', 60), line(2, '[1] First author. Title. 2024.', 120),
                        line(2, '[2] Second author. Title. 2025.', 145)]
        findings = detect_lines(body + bibliography, [22])['22']['findings']
        self.assertEqual([item['token'] for item in findings], ['99'])

    def test_native_detached_contents_numbers_form_a_contents_page(self):
        from five_rule_detector import _detached_toc_rows, _toc_pages

        rows = [Line(2, '目', (270, 95, 282, 107), 600, 800),
                Line(2, '录', (310, 95, 322, 107), 600, 800)]
        for idx in range(1, 6):
            y = 140 + 24 * idx
            rows.extend([Line(2, f'{idx} 方法说明', (85, y, 180, y+12), 600, 800),
                         Line(2, str(idx), (485, y, 493, y+12), 600, 800)])
        self.assertEqual(_toc_pages(rows, 10), {2})
        self.assertEqual(len(_detached_toc_rows(rows)), 5)
        self.assertEqual(_toc_pages(rows[2:], 10), set())

    def test_numbered_bibliography_title_with_bold_overprints(self):
        body = [line(1, '第1章 绪论'), line(1, '已有研究见文献[1]及文献[9]。', 140)]
        references = [line(2, '[1] Chen. First published work. 2023.', 154),
                      line(2, '[2] Wu. Second published work. 2025.', 178)]
        for overprinted in (True, False):
            with self.subTest(overprinted=overprinted):
                offsets = (0, -.2, .2) if overprinted else (0, -100, 100)
                headings = [Line(2, '参考⽂献', (265 + dx, 98, 329 + dx, 120), 600, 800)
                            for dx in offsets]
                result = detect_lines(body + headings + references, [22, 24])
                if overprinted:
                    self.assertEqual(result['22']['status'], 'completed')
                    self.assertEqual([item['token'] for item in result['22']['findings']], ['9'])
                    self.assertEqual(result['24']['status'], 'completed')
                    self.assertEqual([item['token'] for item in result['24']['findings']], ['2'])
                else:
                    self.assertEqual(result['22']['status'], 'unsupported')
                    self.assertEqual(result['24']['status'], 'unsupported')

    def test_rule_6_finds_three_consecutive_copied_abstract_lines(self):
        copied = [
            '随着移动网络和云计算技术快速发展各种设备可以在移动网络下互联',
            '这些设备在运行过程中不断产生传感器数据和监控数据并传输',
            '远程服务器负责存储管理并为上层复杂应用提供决策分析支持',
        ]
        lines = [line(1, '摘要', 40)] + [line(1, t, 80 + i * 16) for i, t in enumerate(copied)]
        lines += [line(1, '关键词：网络', 200), line(2, '目录', 40), line(3, '第1章 绪论', 50)]
        lines += [line(3, t, 100 + i * 16) for i, t in enumerate(copied)]
        result = detect_lines(lines, [6])['6']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['findings'][0]['page'], 1)
        self.assertEqual(result['findings'][0]['related_page'], 3)

    def test_rule_18_finds_reference_without_displayed_formula(self):
        lines = [line(1, '第1章 绪论'), line(1, '依据公式(9.9)进行计算', 140),
                 line(1, '(3.1)', 180, 480), line(1, '使用公式(3.1)验证', 230)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['9.9'])

    def test_rule_18_finds_formula_reference_wrapped_to_next_line(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '具体的计算过程见公式', 120),
                 line(1, '(9-99)，然后继续分析。', 140),
                 line(1, '(2-26)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['9-99'])
        self.assertEqual(result['findings'][0]['page'], 1)
        self.assertEqual(result['findings'][0]['text_range'], [0, 6])

    def test_rule_18_finds_wrapped_reference_after_short_indented_line(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '其中Q的值由公式', 120, 306),
                 line(1, '(9-99)计算得到。', 140, 90),
                 line(1, '(2-19)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['9-99'])

    def test_rule_18_does_not_join_an_identifier_suffix_to_a_list_number(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '(2.1)', 100, 480),
                 line(1, 'static +nreq', 120, 320),
                 line(1, '(3) 依据作业量估算组织进度。', 140, 110),
                 line(1, 'The derivation uses Eq.', 200),
                 line(1, '(4) to estimate the remaining time.', 220),
                 line(1, '同一段文字仍可能正确引用Eq.(5)。', 260)]

        result = detect_lines(lines, [18])['18']

        self.assertEqual([f['token'] for f in result['findings']], ['4', '5'])

    def test_rule_18_suggests_using_one_number_per_equation(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '(1.1)', 100, 480),
                 line(1, '根据式（1）计算，并根据式（1.1）验证。', 140)]

        result = detect_lines(lines, [18])['18']

        self.assertEqual([f['token'] for f in result['findings']], ['1'])
        self.assertIn('请确认同一个公式在全文只使用一个编号（避免同时出现式1和式1.1的情况）。',
                      result['findings'][0].get('suggestion', ''))

    def test_rule_18_supports_single_number_formula_references_and_labels(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '按式（17）计算，另见如下式（99）。', 120),
                 line(2, '(17)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['99'])

    def test_rule_18_third_person_source_does_not_hide_local_reference(self):
        lines = [line(1, '第1章 绪论', 50),
                 line(1, '已有研究[2]在', 120),
                 line(1, '其加性模型（该文式(7)）中分解响应，本文式(9)用于验证。', 140),
                 line(1, '其他研究[3]采用相同方案，按式(11)计算。', 180),
                 line(1, '(1.1)', 220, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['9', '11'])

    def test_rule_18_does_not_treat_unrelated_wrapped_number_as_reference(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '实验分组及样本数量如下', 120),
                 line(1, '(9-99)组用于试验。', 140),
                 line(1, '(2-26)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])
    def test_rule_18_ignores_numbered_list_after_training_way_colon(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '训练可分为两种方式：', 120),
                 line(1, '(1) 联合训练：同时优化参数。', 140),
                 line(1, '(2-26)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_rule_18_ignores_numbered_list_after_model_mode_colon(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '具体实现分为两种模式：(1) 联合训练。', 120),
                 line(1, '(2-26)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])
    def test_rule_18_ignores_numbered_prose_form(self):
        lines = [line(1, '第2章 方法', 50),
                 line(1, '现有研究分为三种形式：（1）第一类。', 120),
                 line(1, '另外一种范式(2)也可用于分析。', 140),
                 line(1, '(2-26)', 180, 480)]
        result = detect_lines(lines, [18])['18']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_rules_22_and_24_compare_body_citations_with_bibliography(self):
        lines = [line(1, '第1章 绪论'), line(1, '已有研究[1]提出方法，另见[0]', 140),
                 line(2, '参考文献', 40), line(2, '[1]', 100), line(2, '作者. 文献一', 115),
                 line(2, '[2]', 145), line(2, '作者. 文献二', 160)]
        result = detect_lines(lines, [22, 24])
        self.assertEqual([f['token'] for f in result['22']['findings']], ['0'])
        self.assertEqual([f['token'] for f in result['24']['findings']], ['2'])
        self.assertEqual(result['24']['findings'][0]['page'], 2)

    def test_spaces_inside_bibliography_labels_keep_citation_targets(self):
        lines = [line(1, '第1章 绪论'), line(1, '已有研究[1]、[2]和[3]提出方法，另见[9]。', 140),
                 line(2, '参考文献', 65), line(2, '[1] 作者. 文献一', 100),
                 line(2, '[ 2 ] 作者. 文献二', 125), line(2, '［ 3 ］', 150),
                 line(2, '作者. 文献三', 150, 100), line(2, '[ 4 ] 作者. 文献四', 175)]
        result = detect_lines(lines, [22, 24])
        self.assertEqual([f['token'] for f in result['22']['findings']], ['9'])
        self.assertEqual([f['token'] for f in result['24']['findings']], ['4'])

    def test_rule_28_uses_consensus_offset_to_find_wrong_toc_page(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 9):
            name = f'{logical} 测试章节{logical}'
            shown = 3 if logical == 1 else logical
            lines.append(line(1, f'{name}........................{shown}', 80 + logical * 20))
            lines.append(line(logical + 2, name, 90))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['findings'][0]['page'], 1)
        self.assertEqual(result['findings'][0]['actual_page'], 1)

    def test_rule_28_requires_independent_page_numbers_when_inferred_offsets_compete(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 11):
            name = f'{logical} 测试章节{logical}'
            shown = logical if logical <= 4 else logical + 1
            physical = logical + 2
            lines.extend((line(1, f'{name}...............{shown}', 80 + logical * 20),
                          line(physical, name, 90)))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'unsupported')
        self.assertEqual(result['findings'], [])

        printed = [line(physical, str(physical - 2), 750, 295) for physical in range(3, 13)]
        result = detect_lines(lines + printed, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([item['actual_page'] for item in result['findings']], list(range(5, 11)))

    def test_rule_28_uses_native_link_to_disambiguate_duplicate_body_heading(self):
        for shown in (2, 8):
            with self.subTest(shown=shown), tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / 'toc-link.pdf'
                with pymupdf.open() as pdf:
                    for _ in range(9):
                        pdf.new_page(width=600, height=800)
                    toc = pdf[0]
                    toc.insert_text((60, 50), 'Contents', fontsize=16)
                    for logical in range(1, 7):
                        name = f'{logical}. Study stage {chr(64 + logical)}'
                        y = 75 + logical * 25
                        toc.insert_text((60, y), f'{name} .................... {shown if logical == 2 else logical}')
                        body = pdf[logical + 1]
                        body.insert_text((60, 100), name, fontsize=16)
                        body.insert_text((290, 750), str(logical), fontsize=12)
                        if logical == 2:
                            pdf[2].insert_text((210, 400), name, fontsize=16)
                        toc.insert_link({'kind': pymupdf.LINK_GOTO, 'from': pymupdf.Rect(55, y-15, 360, y+4),
                                         'page': logical + 1, 'to': pymupdf.Point(60, 85)})
                    pdf.save(source)
                result = detect_pdf(source, [28])['rules']['28']
                self.assertEqual(result['status'], 'completed')
                self.assertEqual([(item['actual_page'], item['body_pdf_page']) for item in result['findings']],
                                 [] if shown == 2 else [(2, 4)])

    def test_rule_28_ignores_word_joiner_before_toc_page_number(self):
        lines = [line(1, 'Contents', 40)]
        for logical in range(1, 9):
            name = f'{logical} Section{logical}'
            shown = 3 if logical == 1 else logical
            lines.append(line(1, f'{name}........\u2060{shown}', 80 + logical * 20))
            lines.append(line(logical + 2, name, 90))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([finding['actual_page'] for finding in result['findings']], [1])

    def test_rule_28_reads_terminal_dots_in_numbered_toc_headings(self):
        headings = ['1. 绪论', '1.1. 研究背景', '1.1.1. 研究目标',
                    '1.2．研究方法', '2． 结果', '2.1． 结果分析']
        body = [item for page, heading in enumerate(headings, 1)
                for item in (line(page + 4, heading, 90),
                             line(page + 4, str(page), 728, 295))]
        for wrong_page in (False, True):
            with self.subTest(wrong_page=wrong_page):
                contents = [line(2, '目 录', 40)]
                for page, heading in enumerate(headings, 1):
                    shown = 4 if wrong_page and page == 3 else page
                    contents.append(line(2, f'{heading}........{shown}', 80 + page * 20))
                result = detect_lines(contents + body, [28])['28']
                self.assertEqual(result['status'], 'completed')
                self.assertEqual([(f['token'], f['actual_page']) for f in result['findings']],
                                 [('4', 3)] if wrong_page else [])

    def test_rule_28_still_requires_five_entries_beside_lists_of_figures_and_tables(self):
        contents = [line(2, '目 录', 40)]
        body = []
        for page in range(1, 5):
            title = f'{page}. 章节{page}'
            contents.append(line(2, f'{title}........{page}', 80 + page * 20))
            body.append(line(page + 4, title, 90))
        contents.extend(line(3, f'{kind}{page}.1 插图或表格........{page}', 80 + page * 20)
                        for page, kind in enumerate('图图表表', 1))
        result = detect_lines(contents + body, [28])['28']
        self.assertEqual(result['status'], 'unsupported')
        self.assertEqual(result['findings'], [])

    def test_rule_28_resolves_duplicate_subsections_within_their_numbered_parent(self):
        headings = [('2.7 前章小结', 1), ('3.1 研究背景', 2), ('3.5 机理分析', 4),
                    ('3.5.1 电压异常分析', 4), ('3.5.2 自放电分析', 5),
                    ('3.5.3 漏液失效分析', 6), ('3.6 本章小结', 7)]
        body = [line(page + 4, str(page), 728, 295) for page in range(1, 8)]
        for index, (title, page) in enumerate(headings):
            y = 90 + (index % 2) * 30
            body.append(Line(page + 4, title, (85, y, 240, y + 15), 600, 800))
            if title.startswith('3.5.'):
                y = 400 + index * 20
                body.extend([line(5, '表格内的同一方法', y, 100),
                             line(5, title, y, 320)])

        for wrong_page in (False, True):
            with self.subTest(wrong_page=wrong_page):
                contents = [line(2, '目录', 40)]
                for index, (title, page) in enumerate(headings):
                    shown = 1 if wrong_page and title.startswith('3.5.2 ') else page
                    contents.append(line(2, f'{title}........{shown}', 80 + index * 20))
                result = detect_lines(contents + body, [28])['28']
                self.assertEqual(result['status'], 'completed')
                self.assertEqual([(f['token'], f['actual_page']) for f in result['findings']],
                                 [('1', 5)] if wrong_page else [])

    def test_rule_28_matches_repeated_bibliographies_in_document_order(self):
        headings = ['第1章 绪论', '1.1 研究背景', '参考文献', '第2章 研究方法',
                    '2.1 实验与分析', '参考文献', '第3章 结论']
        physical_pages = [4, 5, 6, 7, 8, 9, 10]
        body = [line(physical, heading, 90)
                for heading, physical in zip(headings, physical_pages)]
        # Add a same-title body candidate outside the chapter's neighboring
        # heading boundaries. It cannot steal a bibliography occurrence.
        body.append(line(15, '参考文献', 90))
        for misprint in (None, 3, 8):
            with self.subTest(misprint=misprint):
                contents = [line(1, '目录', 40)]
                for logical, heading in enumerate(headings, 1):
                    shown = misprint if misprint is not None and logical == 6 else logical
                    contents.append(line(1, f'{heading}........{shown}', 80 + logical * 20))
                result = detect_lines(contents + body, [28])['28']
                self.assertEqual(result['status'], 'completed')
                self.assertEqual(
                    [(f['token'], f['actual_page'], f['body_pdf_page']) for f in result['findings']],
                    [] if misprint is None else [(str(misprint), 6, 9)])

    def test_rule_28_skips_ambiguous_repeated_heading_without_hiding_verified_misprint(self):
        headings = ['第1章 绪论', '1.1 研究背景', '参考文献', '第2章 研究方法',
                    '2.1 实验与分析', '参考文献', '第3章 结论']
        physical_pages = [4, 5, 6, 8, 9, 10, 11]
        printed_pages = [1, 2, 3, 5, 6, 7, 8]
        body = [item
                for heading, physical, printed in zip(headings, physical_pages, printed_pages)
                for item in (line(physical, heading, 90), line(physical, str(printed), 740, 298))]
        body.append(line(7, '参考文献', 90))
        contents = [line(1, '目录', 40)]
        for idx, (heading, printed) in enumerate(zip(headings, printed_pages)):
            contents.append(line(1, f'{heading}........{9 if idx in (2, 3, 5) else printed}', 100 + idx * 20))
        result = detect_lines(contents + body, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([(f['token'], f['actual_page']) for f in result['findings']], [('9', 5), ('9', 7)])

    def test_missing_bibliography_is_unsupported_not_clean(self):
        result = detect_lines([line(1, '第1章 绪论'), line(1, '已有研究[1]')], [22, 24])
        self.assertEqual(result['22']['status'], 'unsupported')
        self.assertEqual(result['24']['status'], 'unsupported')


    def test_split_chinese_abstract_heading_is_supported(self):
        lines = [line(1, '摘', 40), line(1, '要', 40, 90),
                 line(1, '这是一段正常摘要，用于描述研究背景和实验设计。', 100),
                 line(1, '我们构建了实验平台并比较了不同方法的运行结果。', 116),
                 line(1, '实验结果说明该方法具有良好的稳定性和适应性。', 132),
                 line(1, '关键词：实验', 150), line(2, '第1章 绪论', 50),
                 line(2, '本文介绍研究背景和实验设计。', 100)]
        result = detect_lines(lines, [6])['6']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_numeric_interval_is_not_a_bibliographic_citation(self):
        lines = [line(1, '第1章 绪论'), line(1, '取值范围为[0, 500]，已有研究[1]。', 140),
                 line(2, '参考文献', 40), line(2, '[1] Wang. First paper.', 100),
                 line(2, '[2] Li. Second paper.', 140)]
        result = detect_lines(lines, [22])['22']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['findings'], [])

    def test_toc_matches_split_heading_with_small_vertical_shift(self):
        lines = [line(1, '目录', 40), line(1, '第1章 绪论........3', 80),
                 line(3, '第1章 绪论', 90)]
        for index in range(1, 8):
            shown = index + 1
            lines.append(line(1, f'1.{index} 背景研究{index}........{shown}', 80 + index * 20))
            # PDF extraction order follows reading order; title glyphs can sit 2 pt higher.
            lines.append(line(index + 3, f'1.{index}', 102))
            lines.append(line(index + 3, f'背景研究{index}', 100, 120))
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['findings'][0]['actual_page'], 1)

    def test_toc_entries_split_into_visual_fragments(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 9):
            y = 80 + logical * 20
            lines.extend([line(1, f'{logical} 章节{logical}', y, 60),
                          line(1, '. . . . . . . . . .', y + 2, 300),
                          line(1, '3' if logical == 1 else str(logical), y + 1, 520),
                          line(logical + 2, f'{logical} 章节{logical}', 90)])
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)

    def test_figure_list_citation_is_checked_but_not_treated_as_toc(self):
        lines = [line(1, '目录', 40), line(2, '插图目录', 40),
                 line(2, '图1.1 研究方法[99]........4', 80),
                 line(2, '图1.2 分析结果[1]........5', 100),
                 line(2, '图1.3 系统架构[1]........6', 120),
                 line(3, '第1章 绪论', 40),
                 line(4, '参考文献', 40), line(4, '[1] Wang. First paper.', 80),
                 line(4, '[2] Li. Second paper.', 100)]
        result = detect_lines(lines, [22])['22']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([f['token'] for f in result['findings']], ['99'])
        self.assertEqual(result['findings'][0]['page'], 2)


    def test_numbered_abstract_contributions_do_not_start_body_before_toc(self):
        copied = ['连续复制的正文第一行说明研究场景与总体方法具有明确意义',
                  '连续复制的正文第二行说明系统实现过程和关键技术的关系',
                  '连续复制的正文第三行说明实验结论和性能分析得到结果']
        lines = [line(1, '摘要', 40)]
        lines += [line(1, text, 80 + i * 16) for i, text in enumerate(copied)]
        lines += [line(1, '1. 本文首先提出一种实验方法。', 150),
                  line(1, '关键词：系统', 200), line(2, '目录', 40),
                  line(2, '第1章 绪论........1', 80),
                  line(2, '1.1 研究背景........1', 100),
                  line(2, '1.2 研究方法........2', 120),
                  line(3, '第1章 绪论', 40)]
        lines += [line(3, text, 90 + i * 16) for i, text in enumerate(copied)]
        result = detect_lines(lines, [6])['6']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)


    def test_toc_continuation_page_and_back_matter_heading_are_checked(self):
        lines = [line(1, '目录', 40)]
        for logical in range(1, 6):
            lines.append(line(1, f'第{logical}章 章节{logical}........{logical}', 80 + logical * 20))
            lines.append(line(logical + 2, f'第{logical}章 章节{logical}', 90))
        lines += [line(2, '目录', 40), line(2, '致谢........11', 120),
                  line(8, '参考文献', 40), line(8, '[1]', 90), line(8, '[2]', 120),
                  line(12, '致谢', 90)]
        result = detect_lines(lines, [28])['28']
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['findings'][0]['page'], 2)
        self.assertEqual(result['findings'][0]['actual_page'], 10)


if __name__ == '__main__':
    unittest.main()
