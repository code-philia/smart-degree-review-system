"""Regressions for reported funding, output-list and native citation markers."""
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line, detect_lines, detect_pdf, extract_lines, reference_usage_context


def line(page, text, y=100):
    return Line(page, text, (70, y, 530, y + 12), 600, 800)


def bibliography():
    return [line(2, '参考文献', 50), line(2, '[1] Author. First work.', 100),
            line(2, '[2] Author. Unused work.', 130)]


def test_zero_superscript_on_math_variable_is_an_index_unless_linked_as_a_citation():
    mathematical_index = '令初始种群为𝑿[0]，并进行更新。'
    plain_marker = '前人称该方法为X[0]，并进行比较。'
    rows = [line(1, '第1章 绪论', 50)]
    for text, y, linked in [(mathematical_index, 100, False), (mathematical_index, 130, True),
                            (plain_marker, 160, False)]:
        start = text.index('[')
        spans = ((0, start, 12), (start, start + 3, 8), (start + 3, len(text), 12))
        rows.append(Line(1, text, (70, y, 530, y + 12), 600, 800, spans,
                         ((start + 1, start + 2),) if linked else (), ((start, start + 3),)))
    result = detect_lines(rows + bibliography(), [22])['22']
    assert [(f['token'], f['bbox'][1]) for f in result['findings']] == [('0', 130), ('0', 160)]


def test_funding_identifiers_do_not_hide_genuine_missing_citations():
    lines = [line(1, '第1章 绪论', 50),
             line(1, '已有研究[1]，另见文献[99]。', 100),
             line(1, '本研究由国家自然科学基金项目[62192731]资助。', 140)]
    result = detect_lines(lines + bibliography(), [22, 24])
    assert [f['token'] for f in result['22']['findings']] == ['99']
    assert [f['token'] for f in result['24']['findings']] == ['2']


def test_bulleted_project_ids_in_academic_outputs_are_not_citations():
    lines = [line(1, '第1章 绪论'), line(1, '已有工作[1]。', 130)]
    lines += bibliography()
    lines += [line(3, '个人简历以及在校期间成果', 50),
              line(3, '研究课题', 100),
              line(3, '• [62192731] 国家自然科学基金重大项目。', 140),
              line(3, '• [62192733] 自然科学基金重大项目子课题。', 170)]
    result = detect_lines(lines, [22, 24])
    assert result['22']['findings'] == []
    assert [f['token'] for f in result['24']['findings']] == ['2']


def test_awards_and_patents_do_not_extend_bibliography_or_count_as_use():
    lines = [line(1, '第1章 绪论'), line(1, '已有研究[1]，另见[99]。', 130)]
    lines += bibliography()
    lines += [line(3, '作者在学期间取得的学术成果', 50),
              line(3, '发表的学术论文', 80), line(3, '[2] Author. Own paper.', 110),
              line(4, '竞赛获奖', 50), line(4, '[1] 2024年竞赛一等奖。', 100),
              line(4, '[3] 2025年竞赛二等奖。', 130),
              line(4, '授权专利', 170), line(4, '[4] 一种专利。', 210)]
    result = detect_lines(lines, [22, 24])
    assert [f['token'] for f in result['22']['findings']] == ['99']
    assert [f['token'] for f in result['24']['findings']] == ['2']


def test_fullwidth_bibliography_labels_and_citations_are_supported():
    lines = [line(1, '第1章 绪论'), line(1, '已有研究［1］，另见［99］。', 130),
             line(2, '参考文献', 50), line(2, '［1］Author. First work.', 100),
             line(2, '［2］Author. Unused work.', 130),
             line(3, '攻读博士学位期间取得创新性成果', 50),
             line(3, '［3］Author. Own paper.', 100)]
    result = detect_lines(lines, [22, 24])
    assert result['22']['status'] == result['24']['status'] == 'completed'
    assert [f['token'] for f in result['22']['findings']] == ['99']
    assert [f['token'] for f in result['24']['findings']] == ['2']

@pytest.mark.parametrize('reference_page', [1, 2])
def test_table_reference_column_remains_in_citation_scope(reference_page):
    lines = [
        line(1, '第1章 绪论', 50),
        Line(1, '材料', (82, 150, 126, 162), 600, 800),
        Line(1, '研究结果', (212, 150, 266, 162), 600, 800),
        Line(1, '参考文献', (428, 152, 472, 164), 600, 800),
        Line(1, '[3]', (441, 176, 459, 187), 600, 800),
        Line(1, '[4]', (441, 196, 459, 207), 600, 800),
        line(1, '参见文献[99]。', 240),
        line(reference_page, '参考文献', 300),
        line(reference_page, '[3] Author. First work.', 340),
        line(reference_page, '[4] Author. Second work.', 370),
        line(reference_page, '[5] Author. Unused work.', 400),
    ]
    result = detect_lines(lines, [22, 24])
    assert result['22']['status'] == result['24']['status'] == 'completed'
    assert [f['token'] for f in result['22']['findings']] == ['99']
    assert [f['token'] for f in result['24']['findings']] == ['5']


def test_aligned_score_intervals_are_not_citations_but_the_adjacent_column_is():
    def cell(text, x, y, width=46):
        return Line(1, text, (x, y, x + width, y + 12), 600, 800)

    lines = [line(1, '第1章 绪论', 50),
             cell('评分等级', 85, 142), cell('分数区间', 222, 142), cell('参考文献', 440, 142),
             cell('低', 85, 162), cell('[26, 50]', 222, 162), cell('[1]', 440, 162),
             cell('中等', 85, 182), cell('[51, 75]', 222, 182), cell('[11, 90]', 440, 182),
             cell('高', 85, 202), cell('[76, 100]', 222, 202), cell('[1]', 440, 202),
             line(1, '后续正文另见文献[51, 77]。', 265),
             line(2, '参考文献', 50), line(2, '[1] Author. First work.', 100),
             line(2, '[11] Author. Second work.', 120), line(2, '[26] Author. Unused work.', 140),
             line(2, '[50] Author. Unused work.', 160), line(2, '[51] Author. Work cited in prose.', 180),
             line(2, '[63] Author. Last work.', 200)]
    result = detect_lines(lines, [22, 24])
    assert [f['token'] for f in result['22']['findings']] == ['90', '77']
    assert [f['token'] for f in result['24']['findings']] == ['26', '50', '63']


@pytest.mark.parametrize('context', [
    'Previous studies cover a range of representation choices',
    'Prior authors discuss image sizes, and we use the same model',
])
def test_ordinary_prose_about_ranges_keeps_bibliographic_citations(context):
    lines = [line(1, 'Chapter 1 Introduction', 50),
             line(1, f'{context} [32,\u00a033].', 100),
             line(1, 'The confidence interval is [32, 95].', 130),
             line(1, 'The valid range is set to [33, 96].', 160),
             line(1, 'The range of valid scores is [33, 97].', 190),
             line(1, 'See reference [98] for more details.', 220),
             line(2, 'References', 50),
             line(2, '[32] Author. First cited work.', 100),
             line(2, '[33] Author. Second cited work.', 130),
             line(2, '[34] Author. Unused work.', 160)]
    rules = detect_lines(lines, [22, 24])
    assert [finding['token'] for finding in rules['24']['findings']] == ['34']
    assert [finding['token'] for finding in rules['22']['findings']] == ['98']


@pytest.mark.parametrize('marked_reference', [False, True])
def test_appendix_defect_record_codes_do_not_hide_real_citations(marked_reference):
    description = '[MOD] [0189] Control response failed; see [5].'
    first = description.index('[0189]')
    raised = ((first, first + len('[0189]')),) if marked_reference else ()
    lines = [line(1, '第1章 绪论', 50), line(1, '已有研究[1]，亦见文献[0077]。', 100),
             line(2, '参考文献', 50), line(2, '[1] Author. First work.', 100),
             line(2, '[5] Author. Work cited by the appendix.', 120), line(2, '[12] Author. Unused work.', 140),
             line(3, '附录1 缺陷记录', 50),
             Line(3, '序号', (80, 100, 110, 112), 600, 800),
             Line(3, '缺陷摘要', (185, 100, 230, 112), 600, 800),
             Line(3, '1', (80, 120, 90, 132), 600, 800),
             Line(3, 'An earlier defect description', (185, 120, 465, 132), 600, 800),
             Line(3, 'continues on the next line.', (185, 132, 465, 144), 600, 800),
             Line(3, '2', (80, 151, 90, 163), 600, 800),
             Line(3, description, (185, 151, 465, 163), 600, 800, superscript_ranges=raised),
             Line(3, '3', (80, 171, 90, 183), 600, 800),
             Line(3, '[MOD] [0012] Status flag delayed.', (185, 171, 465, 183), 600, 800),
             line(3, '附录正文参见文献[0115]。', 215)]
    result = detect_lines(lines, [22, 24])
    assert [f['token'] for f in result['22']['findings']] == (['77', '189', '115'] if marked_reference else ['77', '115'])
    assert [f['token'] for f in result['24']['findings']] == ['12']


def test_native_citation_destination_recovers_bare_number_only(tmp_path):
    path = tmp_path / 'linked-citation.pdf'
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((70, 90), 'Introduction', fontsize=16)
    page.insert_text((70, 140), 'GPT-Neo 126 initializes the model. Plain experiment 127.', fontsize=12)
    rect = page.search_for('126')[0]
    page = pdf.new_page()
    page.insert_text((70, 90), 'References', fontsize=16)
    page.insert_text((70, 140), '[126] Author. Model paper.', fontsize=12)
    page.insert_text((70, 170), '[127] Author. Unused paper.', fontsize=12)
    target_xref = pdf.page_xref(1)
    pdf.xref_set_key(pdf.pdf_catalog(), 'Names',
                     '<</Dests <</Names [(cite.0@GPT-Neo) [%d 0 R /XYZ 70 700 null]]>>>>' % target_xref)
    pdf[0].insert_link({'kind': pymupdf.LINK_GOTO, 'from': rect, 'page': 1, 'to': pymupdf.Point(70, 140)})
    pdf.reload_page(pdf[0])
    links = pdf[0].get_links()
    pdf.xref_set_key(links[0]['xref'], 'A', '<</S /GoTo /D (cite.0@GPT-Neo)>>')
    pdf.save(path)
    pdf.close()
    result = detect_pdf(path, [22, 24])['rules']
    assert result['22']['findings'] == []
    assert [f['token'] for f in result['24']['findings']] == ['127']


def test_miller_plane_direction_pairs_are_not_reference_numbers():
    text = '计算跨层滑移 (1\u030502)[211] 路径上的能量，并参见文献[211]。'
    lines = [line(1, '第1章 绪论', 50), line(1, text, 100), line(1, '(1\u030502) [211]', 140),
             line(1, '（1\u030505）［501］', 180), line(1, 'The (001)[110] slip direction was used.', 220)]
    expected = text.rindex('[211]')
    rule = detect_lines(lines + bibliography(), [22])['22']
    assert [(f['token'], f['text_range']) for f in rule['findings']] == [('211', [expected, expected + 5])]


def test_miller_direction_does_not_count_as_use_of_an_existing_reference():
    lines = [line(1, '第1章 绪论', 50), line(1, '采用已有模型[1]。', 100),
             line(1, '(1\u030502) [211]', 140),
             line(2, '参考文献', 50), line(2, '[1] First work.', 100), line(2, '[211] Unused work.', 130)]
    rule = detect_lines(lines, [24])['24']
    assert [f['token'] for f in rule['findings']] == ['211']


@pytest.mark.parametrize('citation_proof', ['superscript', 'linked'])
def test_genuine_native_citation_after_a_miller_plane_is_still_reported(citation_proof):
    text = '(1\u030502) [211]'
    start = text.index('[')
    marker_size = 8 if citation_proof == 'superscript' else 12
    links = ((start + 1, len(text) - 1),) if citation_proof == 'linked' else ()
    styled = Line(1, text, (70, 100, 200, 112), 600, 800,
                  ((0, start, 12), (start, len(text), marker_size)), links)
    result = detect_lines([line(1, '第1章 绪论', 50), styled] + bibliography(), [22])['22']
    assert [f['token'] for f in result['findings']] == ['211']


@pytest.mark.parametrize('left,right', [('[', ']'), ('［', '］')])
@pytest.mark.parametrize('data', ['X{left}999{right}', 'F1-score 0.56{left}99{right}',
                                  '{left}2,2{right}', 'THIS{left}0{right}, THIS{left}1{right}'])
def test_bracket_width_does_not_change_numeric_data_classification(left, right, data):
    text = data.format(left=left, right=right)
    lines = [line(1, '第1章 绪论', 50), line(1, '已有研究[1]。', 80),
             line(1, text, 110)] + bibliography()
    result = detect_lines(lines, [22, 24])
    assert result['22']['findings'] == []
    assert [f['token'] for f in result['24']['findings']] == ['2']


@pytest.mark.parametrize('left,right', [('[', ']'), ('［', '］')])
def test_wrapped_citations_use_both_bracket_widths_and_stop_at_closer(left, right):
    lines = [line(1, '第1章 绪论', 50),
             line(1, f'已有研究{left}1,', 100),
             line(1, f'99{right}，另见{left}100{right}。', 120),
             line(1, f'继续引用{left}2{right}。', 140)] + bibliography()
    result = detect_lines(lines, [22, 24])
    assert sorted(f['token'] for f in result['22']['findings']) == ['100', '99']
    assert result['24']['findings'] == []


@pytest.mark.parametrize('left,right', [('[', ']'), ('［', '］')])
def test_genuine_missing_citation_preserves_marker_and_original_offsets(left, right):
    marker = f'{left}99{right}'
    text = f'已有研究[1]，另见文献{marker}。'
    result = detect_lines([line(1, '第1章 绪论', 50), line(1, text, 100)]
                          + bibliography(), [22, 24])
    finding, = result['22']['findings']
    assert finding['token'] == '99'
    assert finding['text_range'] == [text.index(marker), text.index(marker) + len(marker)]
    assert marker in finding['message']
    assert [f['token'] for f in result['24']['findings']] == ['2']


def test_repeated_appendix_running_header_does_not_end_the_bibliography(tmp_path):
    path = tmp_path / 'appendix-running-header.pdf'
    appendix = 'Appendix A Research Methods'
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((70, 90), 'Introduction', fontsize=16)
        page.insert_text((70, 130), 'Prior studies [1,2,3] and missing work [98].', fontsize=12)
        page = pdf.new_page()
        page.insert_text((402, 80), appendix, fontsize=9)
        page.insert_text((270, 140), 'References', fontsize=16)
        page.insert_text((70, 180), '[1] Author. First work.', fontsize=12)
        page.insert_text((70, 204), '[2] Author. Second work.', fontsize=12)
        page = pdf.new_page()
        page.insert_text((402, 80), appendix, fontsize=9)
        page.insert_text((70, 140), '[3] Author. Third work.', fontsize=12)
        page.insert_text((70, 164), '[4] Author. Fourth work.', fontsize=12)
        page.insert_text((70, 188), '[5] Author. Unused work.', fontsize=12)
        page = pdf.new_page()
        page.insert_text((402, 80), appendix, fontsize=9)
        page.insert_text((200, 117), appendix, fontsize=16)
        page.insert_text((70, 160), '[99] is cited alongside work [4].', fontsize=12)
        pdf.save(path)

    rules = detect_pdf(path, [22, 24])['rules']
    assert [(f['page'], f['token']) for f in rules['22']['findings']] == [(1, '98'), (4, '99')]
    assert [f['token'] for f in rules['24']['findings']] == ['5']
    lines, page_count = extract_lines(path)
    usage = reference_usage_context(lines, 4, page_count)
    assert usage['status'] == 'citation_found'
    assert usage['entry_page'] == 3


@pytest.mark.parametrize('equation, rhs', [('V=', ''), ('=[0.2,0.8] ×', '=74')])
def test_native_transposed_vector_is_not_a_citation(tmp_path, equation, rhs):
    path = tmp_path / 'transposed-vector.pdf'
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((70, 90), 'Introduction', fontsize=16)
        expression = f'{equation}[10,90]'
        page.insert_text((140, 130), expression, fontsize=12)
        end = 140 + pymupdf.get_text_length(expression, fontsize=12)
        page.insert_text((end, 126), 'T', fontsize=8)
        page.insert_text((end + pymupdf.get_text_length('T', fontsize=8), 130),
                         f'{rhs}; see source [2,92].', fontsize=12)
        page.insert_text((70, 170), 'Other observations refer to [2,90].', fontsize=12)
        page.insert_text((70, 210), 'The previous works [1,83] validate the formula.', fontsize=12)
        page.insert_text((70, 250), 'Source list = [2,91] T is discussed here.', fontsize=12)
        page = pdf.new_page()
        page.insert_text((70, 90), 'References', fontsize=16)
        page.insert_text((70, 130), '[1] Author. First work.', fontsize=12)
        page.insert_text((70, 154), '[2] Author. Second work.', fontsize=12)
        page.insert_text((70, 178), '[10] Author. Unused work.', fontsize=12)
        page.insert_text((70, 202), '[83] Author. Validation method.', fontsize=12)
        pdf.save(path)

    rules = detect_pdf(path, [22, 24])['rules']
    assert [(f['token'], f['text_excerpt']) for f in rules['22']['findings']] == [
        ('92', f'{expression}T{rhs}; see source [2,92].'),
        ('90', 'Other observations refer to [2,90].'),
        ('91', 'Source list = [2,91] T is discussed here.')]
    assert [f['token'] for f in rules['24']['findings']] == ['10']


@pytest.mark.parametrize('left,right', [('[', ']'), ('［', '］')])
def test_hidden_layer_configuration_is_not_a_citation(left, right):
    layers = f'{left}48,48,32{right}'
    text = f'隐藏层统一为 {layers}，另参见文献[46,47]。'
    rows = [line(1, '第1章 绪论', 50),
            line(1, '已有研究[1]支持该做法。', 80),
            line(1, text, 110),
            line(2, '参考文献', 50),
            line(2, '[1] Author. Example method.', 100),
            line(2, '[32] Author. Unused method.', 130),
            line(2, '[46] Author. Earlier method.', 160)]
    rules = detect_lines(rows, [22, 24])
    assert [(f['token'], f['text_range']) for f in rules['22']['findings']] == [
        ('47', [text.index('[46,47]'), text.index('[46,47]') + 7])]
    assert [f['token'] for f in rules['24']['findings']] == ['32']


@pytest.mark.parametrize('marker_support', ['superscript', 'linked'])
def test_native_citation_proof_survives_hidden_layer_prefix(marker_support):
    text = '隐藏层统一为 [48,49,32]'
    start = text.index('[')
    support = ((start, len(text)),)
    styled = Line(1, text, (70, 100, 200, 112), 600, 800,
                  ((0, start, 12), (start, len(text), 8 if marker_support == 'superscript' else 12)),
                  support if marker_support == 'linked' else (),
                  support if marker_support == 'superscript' else ())
    rows = [line(1, '第1章 绪论', 50), styled,
            line(2, '参考文献', 50),
            line(2, '[1] Author. Example method.', 100),
            line(2, '[32] Author. Relevant method.', 130)]
    # Adjust the bibliography maximum so the marker cannot be rejected as an
    # implausibly large reference number by the existing numeric-data heuristic.
    rows.append(line(2, '[45] Author. Additional work.', 160))
    rule = detect_lines(rows, [22])['22']
    assert [f['token'] for f in rule['findings']] == ['48', '49']
