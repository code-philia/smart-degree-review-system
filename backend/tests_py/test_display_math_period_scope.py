"""Display equations do not exempt ordinary source prose punctuation."""
import copy
import unittest
from paper_compiler.local_checks import detect_ir


def native_ir(lines, merge_groups=()):
    """lines = (text, bbox, block_id); real source offsets retain physical rows."""
    page = {'page_index': 0, 'width': 595.28, 'height': 841.89, 'images': [], 'lines': []}
    nodes = []
    for i, (text, box, block_id) in enumerate(lines):
        lid = f'p0-b{block_id}-l{i}'
        page['lines'].append({'id': lid, 'text': text, 'bbox': list(box), 'block_id': block_id,
                              'chars': [], 'font_size': 12, 'direction': [1, 0]})
        nodes.append({'id': f'n{i}', 'kind': 'Paragraph', 'text': text, 'children': [], 'attrs': {},
                      'provenance': [{'kind': 'source', 'page_index': 0, 'line_id': lid,
                                      'bbox': list(box), 'text_offsets': [0, len(text)],
                                      'node_text_start': 0, 'node_text_end': len(text)}]})
    for group in merge_groups:
        target = nodes[group[0]]
        text, sources = '', []
        for idx in group:
            part = nodes[idx]
            if text:
                text += '\n'
            source = copy.deepcopy(part['provenance'][0])
            source['node_text_start'] = len(text)
            source['node_text_end'] = len(text) + len(part['text'])
            sources.append(source)
            text += part['text']
        target['text'], target['provenance'] = text, sources
    removed = {idx for g in merge_groups for idx in g[1:]}
    return {'nodes': [n for i, n in enumerate(nodes) if i not in removed], 'layout': {'pages': [page]}, 'coverage': {'pages': {'status': 'complete'}}}


def unnumbered(annotation='𝑞∼p𝑄为当前样本的取值.'):
    return native_ir([
        ('𝑄∼p𝑄,', [189, 200, 230, 213], 8),
        (annotation, [255, 199, 392, 213], 8),
    ])


def findings(ir):
    return detect_ir(ir, [35])['35']['findings']


class DisplayMathPeriodScopeTests(unittest.TestCase):
    def _math_display(self, lines, *, prose_font='SimSun'):
        ir = native_ir([*lines, ('正文确实用了英文句号.', [85, 324, 250, 336], 20)])
        for row in ir['layout']['pages'][0]['lines']:
            left, top, right, _ = row['bbox']
            width = (right - left) / len(row['text'])
            row['chars'] = [
                {'text': char, 'start': i, 'end': i + 1, 'size': 12,
                 'font': 'NewTXMI' if char in '.;,' or 0x1D400 <= ord(char) <= 0x1D7FF else prose_font,
                 'bbox': [left + i * width, top, left + (i + 1) * width, top + 12]}
                for i, char in enumerate(row['text'])
            ]
        return ir

    def test_attached_math_period_requires_aligned_display_or_numbered_row(self):
        cases = [
            ('centered calculation', [
                ('𝑂(𝑥+𝑦+𝑧) 千克.', [178, 250, 431, 262], 8),
            ]),
            ('numbered row with embedded ellipsis', [
                ('𝐾=ℓ(𝐺),', [100, 198, 150, 210], 5),
                ('𝑅=𝐺+1,', [177, 198, 274, 210], 5),
                ('𝑏1, . . . , 𝑏𝑘为𝑉(𝐺) 的标准基.', [300, 198, 452, 210], 5),
                ('(3.26)', [481, 198, 510, 210], 5),
            ]),
        ]
        for name, lines in cases:
            with self.subTest(name=name):
                ir = self._math_display(lines)
                self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [324])

    def test_math_period_can_follow_a_fragmented_unnumbered_display(self):
        lines = [
            ('𝑂', [179, 274, 188, 286], 8),
            ('\x12', [192, 258, 196, 270], 9),
            ('\x13', [363, 258, 368, 270], 10),
            ('𝑦+𝑧', [235, 266, 331, 278], 12),
            ('千克.', [373, 274, 401, 286], 14),
        ]
        for missing_delimiter in (False, True):
            with self.subTest(missing_delimiter=missing_delimiter):
                ir = self._math_display(lines[:2] + lines[3:] if missing_delimiter else lines)
                for row in ir['layout']['pages'][0]['lines']:
                    if row['text'] in ('\x12', '\x13'):
                        row['chars'][0]['font'] = 'txexs'
                expected = [274, 324] if missing_delimiter else [324]
                self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], expected)

    def test_math_period_can_finish_the_last_aligned_case_condition(self):
        lines = [
            ('𝐿(𝑗−1)𝑣,', [163, 266, 354, 278], 7),
            ('按固定规则选取,', [367, 266, 478, 278], 7),
            ('𝐿(𝑗+1)𝑤,', [163, 286, 288, 298], 9),
            ('按剩余目标选取.', [367, 286, 478, 298], 9),
        ]
        ir = self._math_display(lines)
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [324])

    def test_math_font_alone_does_not_exempt_prose_near_an_equation(self):
        lines = [
            ('根据𝑥+𝑦确定估计值.', [85, 142, 340, 154], 5),
            ('𝑥+𝑦', [195, 180, 259, 192], 8),
            ('正常中文语句结束.', [370, 180, 478, 192], 9),
            ('𝐿(𝑗+1)𝑤,', [160, 286, 288, 298], 12),
            ('按某个规则收尾.', [367, 286, 478, 298], 12),
        ]
        ir = self._math_display(lines)
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [142, 180, 286, 324])

    def test_terminal_math_glyph_in_a_separate_display_annotation(self):
        for expression, tail in [('𝑢−→𝑣', '于每个有限阶空间.'), ('2+𝑔/𝑢,', 'S不可行.')]:
            for font, block, expected in [('NewTXMI', 8, 1), ('SimSun', 8, 2), ('NewTXMI', 9, 2)]:
                with self.subTest(expression=expression, font=font, block=block):
                    ir = native_ir([
                        (expression, [224, 200, 287, 212], 8),
                        (tail, [301, 199, 377, 212], block),
                        ('正文确实用了英文句号.', [85, 229, 250, 242], 10),
                    ])
                    left, annotation, _ = ir['layout']['pages'][0]['lines']
                    offset = next(i for i, char in enumerate(expression) if char in '𝑢𝑔')
                    left['chars'] = [{'text': expression[offset], 'start': offset, 'end': offset + 1,
                                      'font': 'NewTXMI', 'size': 12, 'bbox': [224, 200, 233, 212]}]
                    annotation['chars'] = [{'text': '.', 'start': len(tail) - 1, 'end': len(tail),
                                            'font': font, 'size': 12, 'bbox': [374, 200, 377, 212]}]
                    self.assertEqual(len(findings(ir)), expected)

    def paired_numbered_hypotheses(self, *, tag_block=8, math_font='NewTXMI', subscript_size=8):
        ir = native_ir([
            ('H0 : 没有目标反射回波,', [194, 476, 366, 490], 8),
            ('H1 : 存在目标反射回波和背景杂波.', [194, 493, 415, 507], 8),
            ('(5.1)', [501, 485, 525, 497], tag_block),
            ('正文确实使用了英文句号.', [85, 519, 275, 531], 9),
        ], merge_groups=[(0, 1)])
        for row, digit, mark in zip(ir['layout']['pages'][0]['lines'], '01', ',.'):
            x0, y0, x1, _ = row['bbox']
            offset = len(row['text']) - 1
            row['chars'] = [
                {'text': 'H', 'start': 0, 'end': 1, 'font': 'txsys', 'size': 12,
                 'bbox': [x0, y0, x0 + 10, y0 + 12]},
                {'text': digit, 'start': 1, 'end': 2, 'font': 'TeXGyreTermesX-Regular', 'size': subscript_size,
                 'bbox': [x0 + 10, y0 + 5, x0 + 14, y0 + 13]},
                {'text': mark, 'start': offset, 'end': offset + 1, 'font': math_font, 'size': 12,
                 'bbox': [x1 - 3, y0, x1, y0 + 12]},
            ]
        return ir

    def test_numbered_aligned_hypotheses_exempt_math_period_only(self):
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(self.paired_numbered_hypotheses())], [519])

    def test_hypothesis_prose_requires_native_math_glyph_subscript_and_same_block_tag(self):
        for options in ({'tag_block': 9}, {'math_font': 'TimesNewRoman'}, {'subscript_size': 12}):
            with self.subTest(options=options):
                self.assertEqual([f['location']['bounding_rect']['y1']
                                  for f in findings(self.paired_numbered_hypotheses(**options))], [493, 519])

    def fragmented_math_glyph(self, *, label_size=8, tag_box=(490, 198, 517, 211),
                              relation='𝑥=𝑦−', glyph_font='CambriaMath'):
        ir = native_ir([
            (relation, [202, 198, 253, 212], 7),
            ('𝑧+𝑣', [275, 198, 344, 212], 8),
            ('上界.', [345, 195, 368, 212], 9),
            ('       （5-2）', [369, 198, 517, 212], 9),
            ('正文确实用了英文句号.', [78, 228, 249, 241], 10),
        ])
        left, middle, tail, tag, _ = ir['layout']['pages'][0]['lines']
        for line in (left, middle):
            x0, y0, x1, y1 = line['bbox']
            step = (x1 - x0) / len(line['text'])
            line['chars'] = [{'text': char, 'start': i, 'end': i + 1, 'size': 12,
                              'font': 'CambriaMath', 'bbox': [x0 + i * step, y0, x0 + (i + 1) * step, y1]}
                             for i, char in enumerate(line['text'])]
        tail['chars'] = [
            {'text': char, 'start': i, 'end': i + 1, 'size': label_size, 'font': 'SimSun',
             'bbox': [345 + i * 8, 195, 353 + i * 8, 195 + label_size]} for i, char in enumerate('上界')
        ] + [{'text': '.', 'start': 2, 'end': 3, 'size': 12, 'font': glyph_font, 'bbox': [362, 198, 368, 212]}]
        tag['chars'] = [{'text': '（', 'start': 7, 'end': 8, 'size': 12, 'font': 'SimSun', 'bbox': tag_box}]
        return ir

    def test_math_font_period_mapping_with_superscript_and_native_equation_tag(self):
        ir = self.fragmented_math_glyph()
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [228])

    def test_prose_period_cannot_borrow_a_neighboring_formula(self):
        for evidence in ({'label_size': 12}, {'tag_box': (388, 198, 415, 211)},
                         {'relation': '仅作说明'}, {'glyph_font': 'TimesNewRoman'}):
            with self.subTest(evidence=evidence):
                self.assertEqual(len(findings(self.fragmented_math_glyph(**evidence))), 2)

    def test_centered_full_prose_without_comma_is_not_an_infix_expression(self):
        ir = native_ir([
            ('采用x−y计算本轮结果并执行下一轮更新.', [190, 200, 405, 213], 2),
            ('x≈y', [70, 200, 110, 213], 1),
            ('(1)', [487, 200, 510, 213], 2),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_prose_list_cannot_borrow_distant_other_column_relation(self):
        ir = native_ir([
            ('x≈y', [70, 200, 130, 213], 1),
            ('1,', [340, 200, 350, 213], 2),
            ('本文继续使用该方法.', [360, 200, 480, 213], 2),
            ('(1)', [500, 200, 525, 213], 2),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_independent_right_column_formula_cannot_exempt_left_prose(self):
        ir = native_ir([
            ('α为学习率，本实验中保持不变.', [70, 200, 267, 213], 1),
            ('x≈y', [350, 200, 420, 213], 2),
            ('(1)', [500, 200, 525, 213], 2),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_minus_inside_full_chinese_statement_remains_prose(self):
        ir = native_ir([
            ('该差值采用x−y计算，下一轮使用相同参数.', [70, 200, 440, 213], 1),
            ('x≈y', [70, 199, 110, 212], 2),
            ('(1)', [500, 200, 525, 213], 2),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_unrelated_tag_cannot_establish_infix_display(self):
        ir = native_ir([
            ('输入状态≡系统状态.', [184, 200, 396, 213], 2),
            ('(7.4)', [487, 200, 510, 213], 3),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_numbered_equivalence_terminal_dot_is_formula(self):
        ir = native_ir([
            ('输入状态≡系统状态≡可观测状态.', [184, 200, 396, 213], 2),
            ('(7.4)', [487, 200, 510, 213], 2),
        ])
        self.assertEqual(findings(ir), [])

    def test_numbered_piecewise_branch_terminal_dot_is_formula(self):
        ir = native_ir([
            ('𝑣∼p', [166, 200, 205, 213], 2),
            ('1,', [216, 191, 225, 204], 3),
            ('若类别为甲,', [237, 191, 414, 204], 3),
            ('0,', [216, 209, 225, 222], 3),
            ('其他情况.', [237, 209, 285, 222], 3),
            ('(7.4)', [487, 200, 510, 213], 3),
        ])
        self.assertEqual(findings(ir), [])

    def test_piecewise_condition_column_can_be_more_than_four_em_from_value(self):
        ir = native_ir([
            ('𝑣∼p', [201, 200, 235, 213], 2),
            ('0,', [246, 210, 255, 223], 3),
            ('其他情况.', [309, 210, 357, 222], 3),
            ('(7.4)', [487, 200, 510, 213], 4),
        ])
        self.assertEqual(findings(ir), [])

    def test_multiline_piecewise_formula_keeps_terminal_period_in_its_last_branch(self):
        ir = native_ir([
            ('𝑎𝑖𝑗=', [173, 590, 197, 603], 22),
            ('{1,', [201, 573, 216, 595], 23),
            ('活动甲需要使用活动乙输出的信息,', [231, 582, 415, 596], 23),
            ('0,', [207, 597, 216, 610], 23),
            ('不存在经过证据确认的该项信息依赖.', [226, 596, 421, 609], 23),
            ('(3-3)', [492, 590, 516, 602], 23),
            ('下一段正文确实用了英文句号.', [103, 618, 296, 632], 24),
        ])
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [618])

    def test_unrelated_paragraph_cannot_borrow_multiline_case_structure(self):
        ir = native_ir([
            ('𝑎𝑖𝑗=', [173, 590, 197, 603], 22),
            ('{1,', [201, 573, 216, 595], 23),
            ('活动甲需要使用活动乙输出的信息,', [231, 582, 415, 596], 23),
            ('0,', [207, 597, 216, 610], 23),
            ('不存在经过证据确认的该项信息依赖.', [226, 596, 421, 609], 24),
            ('(3-3)', [492, 590, 516, 602], 23),
        ])
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [596])

    def split_typographic_case(self, *, tail_block=7, brace_font='txexs', close=True, tag=True):
        rows = [
            ('𝑧(ℎ) =', [188, 165, 221, 177], 4),
            ('conﬁrmed,', [231, 148, 285, 160], 7),
            ('𝑃(ℎ),', [315, 148, 370, 160], 7),
            ('rejected,', [231, 165, 275, 177], 7),
            ('¬𝑃(ℎ) ∧ 𝑁(ℎ),', [315, 165, 389, 177], 7),
            ('inconclusive,', [231, 182, 298, 194], 7),
            ('其他情况.', [315, 182, 378, 194], tail_block),
            ('\uf8f1\uf8f4\uf8f2', [224, 143, 230, 166], 8),
            ('\uf8f4\uf8f3' if close else '\uf8f4', [224, 172, 230, 199], 8),
            ('在正文中须根据原文核实.', [80, 210, 271, 222], 10),
        ]
        if tag:
            rows.append(('(4.16)', [489, 165, 523, 177], 6))
        ir = native_ir(rows)
        for fragment in ir['layout']['pages'][0]['lines'][7:9]:
            fragment['chars'] = [{'text': g, 'font': brace_font} for g in fragment['text']]
        return ir

    def test_piecewise_text_states_with_a_split_tex_brace_and_tag(self):
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(self.split_typographic_case())], [210])

    def test_partial_or_unrelated_fragments_do_not_protect_prose_periods(self):
        for options in ({'tail_block': 9}, {'brace_font': 'UnknownFont'}, {'close': False}, {'tag': False}):
            with self.subTest(options=options):
                self.assertEqual([f['location']['bounding_rect']['y1']
                                  for f in findings(self.split_typographic_case(**options))], [182, 210])

    def test_numbered_optimization_annotation_terminal_dot_is_formula(self):
        ir = native_ir([
            ('max', [143, 270, 164, 282], 3),
            ('𝑔𝑐∈G𝑐, 𝐿𝑅2(y, b−𝑐+r𝑐),', [120, 260, 345, 290], 3),
            ('b−𝑐𝑚在本区段冻结.', [359, 269, 461, 283], 3),
            ('(4.22)', [495, 270, 525, 282], 3),
            ('变量b−𝑐𝑚保持不变.', [109, 302, 249, 316], 4),
        ])
        self.assertEqual([f['location']['bounding_rect']['y1'] for f in findings(ir)], [302])

    def test_separate_optimization_block_does_not_hide_prose_dot(self):
        ir = native_ir([
            ('𝑔𝑐∈G𝑐, 𝐿𝑅2(y, b−𝑐+r𝑐),', [120, 260, 345, 290], 2),
            ('b−𝑐𝑚在本区段冻结.', [359, 269, 461, 283], 3),
            ('(4.22)', [495, 270, 525, 282], 3),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_numbered_fraction_denominator_terminal_dot_is_formula(self):
        ir = native_ir([
            ('归一化量= 数据值−下界', [214, 194, 362, 214], 4),
            ('上界−下界.', [277, 202, 366, 222], 5),
            ('(7.4)', [481, 202, 510, 214], 5),
        ])
        self.assertEqual(findings(ir), [])

    def test_unnumbered_centered_two_math_fragments_terminal_dot_is_formula(self):
        self.assertEqual(findings(unnumbered()), [])

    def test_inline_relation_in_ordinary_prose_remains_reported(self):
        ir = native_ir([('观测变量𝑞∼p𝑄是本段定义.', [70, 200, 400, 213], 8)])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_centered_ordinary_prose_with_relation_remains_reported(self):
        ir = native_ir([('我们令𝑞∼p𝑄来计算当前样本.', [184, 200, 410, 213], 8)])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_left_aligned_two_fragments_do_not_establish_display_math(self):
        ir = unnumbered()
        ir['layout']['pages'][0]['lines'][0]['bbox'] = [70, 200, 111, 213]
        ir['layout']['pages'][0]['lines'][1]['bbox'] = [136, 199, 510, 213]
        for n, l in zip(ir['nodes'], ir['layout']['pages'][0]['lines']):
            n['provenance'][0]['bbox'] = l['bbox']
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_formula_and_following_prose_in_same_paragraph_keep_prose_dot(self):
        ir = native_ir([
            ('𝑄∼p𝑄,', [189, 200, 230, 213], 8),
            ('𝑞∼p𝑄为当前样本的取值.', [255, 199, 392, 213], 8),
            ('随后是真正的中文说明.', [70, 240, 510, 253], 9),
        ], merge_groups=[(1, 2)])
        got = findings(ir)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['location']['bounding_rect']['y1'], 240)

    def test_formula_and_prose_in_same_source_line_keep_later_dot(self):
        got = findings(unnumbered('𝑞∼p𝑄为当前样本。随后是真正的中文说明.'))
        self.assertEqual([f['token'] for f in got], ['.'])

    def test_ascii_sentence_boundary_in_source_line_is_not_whole_line_exemption(self):
        got = findings(unnumbered('𝑞∼p𝑄为当前样本.随后是真正的中文说明.'))
        self.assertEqual(len(got), 2)

    def test_true_halfwidth_comma_inside_display_annotation_is_still_reported(self):
        got = findings(unnumbered('𝑞∼p𝑄为当前样本,取值保持稳定。'))
        self.assertEqual([f['token'] for f in got], [','])

    def test_math_unicode_alone_does_not_prove_formula(self):
        ir = native_ir([('当前𝑞是本次采样的变量.', [184, 200, 410, 213], 8)])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_numbered_math_neighbor_does_not_exempt_plain_chinese_sentence(self):
        ir = native_ir([
            ('𝑄∼p𝑄,', [189, 200, 230, 213], 8),
            ('这里是真正的中文说明.', [255, 199, 410, 213], 8),
            ('(7.4)', [487, 200, 510, 213], 8),
        ])
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_missing_layout_line_cannot_exempt_source(self):
        ir = unnumbered()
        ir['layout']['pages'][0]['lines'] = []
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])

    def test_missing_math_partner_cannot_exempt_source(self):
        ir = unnumbered()
        ir['nodes'] = ir['nodes'][1:]
        ir['layout']['pages'][0]['lines'] = ir['layout']['pages'][0]['lines'][1:]
        self.assertEqual([f['token'] for f in findings(ir)], ['.'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
