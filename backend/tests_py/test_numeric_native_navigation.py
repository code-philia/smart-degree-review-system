"""Numeric-only regressions from native thesis line geometry and PDF outlines."""
import copy
import pytest
from numeric_navigation import attach_navigation, navigation_model


def native_ir(monkeypatch, rows, outline=()):
    # Tuples: page, native text, x0, y0, font size, x1, font.
    import pymupdf
    class Doc:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get_toc(self, **kwargs): return list(outline)
    monkeypatch.setattr(pymupdf, 'open', lambda *args: Doc())
    pages, nodes = {}, [{'id': 'body', 'kind': 'Body', 'children': [], 'attrs': {}}]
    for i, (page, text, x, y, size, right, font) in enumerate(rows):
        lid, nid, sid = f'p{page}-l{i}', f'h{i}', f's{i}'
        box = [x, y, right, y+size]
        line = {'id': lid, 'text': text, 'bbox': box, 'font_size': size,
                'chars': [{'text': c, 'size': size, 'font': font} for c in text]}
        pages.setdefault(page, {'page_index': page-1, 'width': 595, 'height': 842, 'lines': []})['lines'].append(line)
        kind = 'Heading' if ('Bold' in font or size >= 14) else 'Paragraph'
        nodes.append({'id': nid, 'kind': kind, 'text': text, 'children': [], 'attrs': {},
                      'provenance': [{'line_id': lid, 'page_index': page-1, 'bbox': box,
                                      'node_text_start': 0, 'node_text_end': len(text)}]})
        if kind == 'Heading':
            nodes.append({'id': sid, 'kind': 'Section', 'children': [nid], 'attrs': {'level': 1}})
            nodes[0]['children'].append(sid)
        else: nodes[0]['children'].append(nid)
    return {'nodes': nodes, 'layout': {'pages': list(pages.values())}}


def row(page, text, x=85, y=125, size=16, right=350, font='FandolHei-Bold'):
    return (page, text, x, y, size, right, font)


def chapters():
    return [row(2, '第1 章', 230, right=278), row(2, '绪论', 294, right=326),
            row(2, '这是一段普通正文，用来说明所采用方法及其具体实验条件。', y=170, size=12, right=524, font='FandolSong-Regular'),
            row(3, '第2 章', 230, right=278), row(3, '融合模型', 294, right=358)]


def test_chinese_section_ordinals_bind_only_catalogued_native_headings(monkeypatch):
    rows = [
        row(1, '目录', 270, right=325),
        row(1, '第一章 绪论....................1', y=155, size=12),
        row(1, '第一节 背景....................1', y=175, size=12),
        row(1, '第二章 融合模型....................2', y=195, size=12),
        row(1, '第一节 数据描述....................2', y=215, size=12),
        *chapters(),
        row(2, '第一节 背景', y=205, size=14),
        row(3, '第一节', x=208, y=195, size=14, right=250),
        row(3, '数据描述', x=263, y=195, size=14, right=319),
        row(3, '模型核验的计量记录为42个，原始结果与清单对应。', y=228, size=12, font='Song-Regular'),
        row(3, '第二节 目录中没有的标题', y=345, size=14),
    ]
    ir = native_ir(monkeypatch, rows)

    attach_navigation('unused.pdf', ir)

    model = navigation_model(ir)
    sections = list(model['sections'].values())
    assert [section['title'] for section in sections] == [
        '第1 章 绪论', '第一节 背景', '第2 章 融合模型', '第一节 数据描述',
    ]
    assert sections[1]['parent_id'] == sections[0]['section_id']
    assert sections[3]['parent_id'] == sections[2]['section_id']
    assert any('42个' in b['text'] and b['section_id'] == sections[3]['section_id'] for b in model['blocks'])


@pytest.mark.parametrize('catalog_title', ['融合模型', '校验模型'])
def test_catalog_and_native_typography_bind_a_chapter_begun_midpage(monkeypatch, catalog_title):
    rows = [row(1, '目录', 270, y=125, right=325),
            row(1, '第1章 绪论....................1', y=155, size=12, font='Song-Regular'),
            row(1, f'第2章 {catalog_title}....................2', y=176, size=12, font='Song-Regular'),
            *chapters()[:3],
            row(3, '第2 章', 215, y=450, right=267), row(3, '融合模型', 277, y=450, right=380),
            row(3, '2.1 模型核验', y=493, size=14),
            row(3, '模型核验的计量记录为42个，原始结果与清单对应。', y=520, size=12, font='Song-Regular')]
    ir = native_ir(monkeypatch, rows)
    attach_navigation('unused.pdf', ir)
    if catalog_title != '融合模型':
        assert 'numeric_navigation' not in ir
        return
    sections = list(navigation_model(ir)['sections'].values())
    assert [s['title'] for s in sections] == ['第1 章 绪论', '第2 章 融合模型', '2.1 模型核验']
    assert sections[-1]['parent_id'] == sections[-2]['section_id']


@pytest.mark.parametrize('title', ['第 2 章 融合模型', '第 二 章 融合模型'])
def test_native_outline_accepts_a_numbered_chapter_with_pdf_whitespace(monkeypatch, title):
    outline = [(1, '第2章 融合模型', 3), (2, '2.1 实验结果', 3), (2, '2.2 小结', 4)]
    rows = [row(3, title), row(3, '2.1 实验结果', y=220, size=14),
            row(4, '16.64 表格中的数值', y=125, size=12, font='FandolSong-Regular'),
            row(4, '测试的正确率为95%。', y=155, size=12, font='FandolSong-Regular'),
            row(4, '2.2 小结', y=240, size=14)]
    ir = native_ir(monkeypatch, rows, outline)
    attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' in ir
    model = navigation_model(ir)
    sections = list(model['sections'].values())
    assert [s['title'] for s in sections] == [title, '2.1 实验结果', '2.2 小结']
    assert sections[1]['parent_id'] == sections[0]['section_id']
    witness = next(b for b in model['blocks'] if b['text'] == '测试的正确率为95%。')
    assert witness['section_id'] == sections[1]['section_id'] and witness['page'] == 4


@pytest.mark.parametrize(('prefix', 'prefix_size', 'bookmark', 'accepted'), [
    ('第二章 ', 0.96, '第2章 融合模型', True),
    ('第二章 ', 16, '第2章 融合模型', False),
    ('第三章 ', 0.96, '第2章 融合模型', False),
    ('第二章 ', 0.96, '第3章 融合模型', False),
])
def test_outline_recovers_only_tiny_matching_duplicate_chapter_labels(
        monkeypatch, prefix, prefix_size, bookmark, accepted):
    visible = '第2 章 融合模型'
    rows = [row(3, prefix + visible), row(3, '2.1 实验结果', y=220, size=14),
            row(3, '实验测得准确率为95%。', y=260, size=12, font='FandolSong-Regular')]
    ir = native_ir(monkeypatch, rows, [(1, bookmark, 3), (2, '2.1 实验结果', 3)])
    chapter_line = ir['layout']['pages'][0]['lines'][0]
    for char in chapter_line['chars'][:len(prefix)]:
        char['size'] = prefix_size

    attach_navigation('unused.pdf', ir)

    assert ('numeric_navigation' in ir) == accepted
    if accepted:
        model = navigation_model(ir)
        chapter, experiment = model['sections'].values()
        assert chapter['title'] == visible
        assert experiment['parent_id'] == chapter['section_id']
        assert any(block['section_id'] == experiment['section_id'] and '95%' in block['text']
                   for block in model['blocks'])
        assert chapter_line['text'] == prefix + visible


@pytest.mark.parametrize(('native_title', 'bookmark'), [
    ('2.1 实验结果', '2.1 实验结果'),
    ('第 2 章 实验结果', '第3章 实验结果'),
])
def test_native_outline_does_not_promote_subsections_or_conflicting_numbers(monkeypatch, native_title, bookmark):
    ir = native_ir(monkeypatch, [row(3, native_title)], [(1, bookmark, 3)])
    attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' not in ir


@pytest.mark.parametrize('title', ['2 Methods', 'CHAPTER 2 Methods', 'Introduction'])
def test_outline_preserves_existing_root_title_styles(monkeypatch, title):
    ir = native_ir(monkeypatch, [row(3, title)], [(1, title, 3)])
    attach_navigation('unused.pdf', ir)
    assert [s['title'] for s in ir['numeric_navigation']['sections']] == [title]


@pytest.mark.parametrize('end_title', ['参考文献', '附录 A'])
def test_numbered_first_subsection_misleveled_as_bookmark_root_keeps_chapter_results(monkeypatch, end_title):
    chapter = '第五章 实证评估'
    first = '5.1 实验数据'
    child_one = '5.1.1 数据来源'
    child_two = '5.1.2 数据清理'
    results = '5.2 结果验证'
    outline = [(1, chapter, 3), (1, first, 3), (2, child_one, 3), (2, child_two, 4),
               (2, results, 5), (1, '第六章 结论', 6), (1, end_title, 7)]
    rows = [row(3, chapter), row(3, first, y=165), row(3, child_one, y=210, size=14),
            row(4, child_two, size=14), row(5, results, size=14),
            row(5, '原文记录准确率为91.34%。', y=180, size=12, font='SimSun'),
            row(6, '第六章 结论'), row(7, end_title),
            row(7, '正文范围之外的数值为78.19%。', y=180, size=12, font='SimSun')]
    ir = native_ir(monkeypatch, rows, outline); original = copy.deepcopy(ir)

    attach_navigation('unused.pdf', ir)

    nav = ir['numeric_navigation']
    assert nav['end_boundaries'] == [{'page': 7, 'y': 125}]
    model = navigation_model(ir)
    sections = {s['title']: s for s in model['sections'].values()}
    assert (sections[first]['level'], sections[first]['parent_id']) == (2, sections[chapter]['section_id'])
    for title in (child_one, child_two):
        assert (sections[title]['level'], sections[title]['parent_id']) == (3, sections[first]['section_id'])
    assert sections[results]['parent_id'] == sections[chapter]['section_id']
    assert any('91.34%' in b['text'] and b['section_id'] == sections[results]['section_id'] for b in model['blocks'])
    assert not any('78.19%' in b['text'] for b in model['blocks'])
    assert ir['nodes'] == original['nodes'] and ir['layout'] == original['layout']


def test_top_level_numbered_bookmark_cannot_attach_to_a_different_chapter(monkeypatch):
    outline = [(1, '第四章 基础方法', 3), (1, '5.1 实验数据', 3), (1, '附录 A', 4)]
    rows = [row(3, '第四章 基础方法'), row(3, '5.1 实验数据', y=165), row(4, '附录 A')]
    ir = native_ir(monkeypatch, rows, outline)

    attach_navigation('unused.pdf', ir)

    nav = ir['numeric_navigation']
    assert [s['title'] for s in nav['sections']] == ['第四章 基础方法']
    assert nav['end_boundaries'][-1] == {'page': 4, 'y': 125}


def test_outline_keeps_split_chapter_number_even_when_title_is_closer_to_destination(monkeypatch):
    from pymupdf import Point

    rows = [row(14, '第1 章 绪论'),
            row(33, '第2 章', 145, y=122.54, right=193),
            row(33, '试验组检测研究', 209, y=122.91, right=464),
            row(65, '第3 章', 202, y=122.54, right=251),
            row(65, '实验机理分析', 267, y=122.91, right=408),
            row(73, '3.2', 85, y=98.99, size=14, right=109),
            row(73, '结果与分析', 121, y=99.26, size=14, right=250),
            row(79, '3.2.5', 85, y=98.99, size=12, right=109),
            row(79, '实验结果', 121, y=99.26, size=12, right=250),
            row(79, '实验报告共发现986条记录。', y=140, size=12, font='SimSun'),
            row(89, '参考文献', y=125),
            row(89, '引文中的数值99.9%。', y=160, size=12, font='SimSun')]
    outline = [(1, '第 1 章　绪论', 14),
               (1, '第 2 章　试验组检测研究', 33, {'to': Point(145, 123.2)}),
               (1, '第 3 章　实验机理分析', 65, {'to': Point(202, 123.2)}),
               (2, '3.2 结果与分析', 73, {'to': Point(85, 99.2)}),
               (3, '3.2.5 实验结果', 79, {'to': Point(85, 99.2)}), (1, '参考文献', 89)]
    ir = native_ir(monkeypatch, rows, outline)

    attach_navigation('unused.pdf', ir)

    nav = ir['numeric_navigation']
    assert [s['page'] for s in nav['sections'] if s['level'] == 1] == [14, 33, 65]
    assert [end['page'] for end in nav['end_boundaries']] == [89]
    model = navigation_model(ir)
    parent, child = [s for s in model['sections'].values() if s['level'] in {2, 3}]
    assert child['parent_id'] == parent['section_id'] and child['page'] == 79
    assert parent['title'] == '3.2 结果与分析' and child['title'] == '3.2.5 实验结果'
    assert len(parent['heading_line_ids']) == len(child['heading_line_ids']) == 2
    assert any('986' in block['text'] and block['section_id'] == child['section_id'] for block in model['blocks'])
    assert not any('99.9%' in block['text'] for block in model['blocks'])


@pytest.mark.parametrize(('number', 'x', 'y', 'size'), [
    ('第3 章', 145, 122.54, 16), ('第2 章', 145, 72, 9), ('第2 章', 65, 122.54, 16),
])
def test_chapter_bookmark_cannot_borrow_a_conflicting_header_or_remote_number(monkeypatch, number, x, y, size):
    from pymupdf import Point

    rows = [row(14, '第1 章 绪论'), row(33, number, x, y=y, size=size, right=x + 48),
            row(33, '实验机理分析', 209, y=122.91, right=464), row(65, '第3 章 总结')]
    outline = [(1, '第 1 章　绪论', 14), (1, '第 2 章　实验机理分析', 33, {'to': Point(145, 123.2)}),
               (1, '第 3 章　总结', 65)]
    ir = native_ir(monkeypatch, rows, outline)

    attach_navigation('unused.pdf', ir)

    nav = ir['numeric_navigation']
    assert [s['page'] for s in nav['sections']] == [14, 65]
    assert nav['end_boundaries'] == []
    assert any(s['page'] == 33 for s in nav['unresolved'])


def test_recovers_same_visual_row_number_and_experiment_title(monkeypatch):
    rows = chapters() + [row(3, '2.1', y=220, size=14, right=103),
                         row(3, '实验评估', 117, y=219, size=14, right=173),
                         row(3, '2.1.1', y=280, size=12, right=115),
                         row(3, 'WDNN 模型训练', 127, y=279, size=12, right=220),
                         row(3, '实验准确率为98.5%。', y=320, size=12, right=240, font='FandolSong-Regular')]
    ir = native_ir(monkeypatch, rows); before = copy.deepcopy(ir)
    attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' in ir
    sections = ir['numeric_navigation']['sections']
    root = next(s for s in sections if s['title'] == '第2 章 融合模型')
    experiment = next(s for s in sections if s['title'] == '2.1 实验评估')
    nested = next(s for s in sections if s['title'] == '2.1.1 WDNN 模型训练')
    assert experiment['parent_id'] == root['section_id']
    assert nested['parent_id'] == experiment['section_id']
    assert experiment['section_id'] == 's6'  # Preserve the semantic heading's original ID.
    assert ir['nodes'] == before['nodes'] and ir['layout'] == before['layout']
    model = navigation_model(ir)
    assert any('98.5%' in b['text'] and b['section_id'] == nested['section_id'] for b in model['blocks'])


def test_recovers_wrapped_chapter_title_without_absorbing_prose(monkeypatch):
    rows = chapters()[:3] + [row(3, '第2 章', 85, right=133),
                            row(3, '基于大语言模型的Kubernetes 误配置检测与修复方法', 149, right=524),
                            row(3, '设计', 280, y=149, right=312),
                            row(3, '本章对本文提出的方法及其原型实现进行实验评估。', y=195, size=12, right=524, font='FandolSong-Regular')]
    ir = native_ir(monkeypatch, rows); attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' in ir
    title = ir['numeric_navigation']['sections'][-1]['title']
    assert title.endswith('修复方法 设计') and '本章' not in title


def test_long_english_chapter_does_not_discard_the_complete_native_chain(monkeypatch):
    title = ('Decrypting Interfacial Water Dynamics and Lattice Oxygen Mechanism in '
             'Multimetallic Transition Metal Selenides for Enhanced Water Splitting')
    first, second = title.split('Multimetallic', 1)
    rows = chapters()[:3] + [row(3, 'CHAPTER 2 ' + first, y=125, size=16, right=524),
        row(3, 'Multimetallic' + second, y=153, size=16, right=524),
        row(3, '2.1 Experimental Results', y=210, size=14),
        row(3, 'This paragraph describes the measured experimental results.', y=250,
            size=12, font='TimesNewRomanPSMT')]
    ir = native_ir(monkeypatch, rows); original = copy.deepcopy(ir)
    attach_navigation('unused.pdf', ir)
    sections = ir['numeric_navigation']['sections']
    root = next(s for s in sections if s['title'] == 'CHAPTER 2 ' + title)
    assert next(s for s in sections if s['title'] == '2.1 Experimental Results')['parent_id'] == root['section_id']
    assert ir['nodes'] == original['nodes'] and ir['layout'] == original['layout']


def test_native_english_number_and_title_can_have_distinct_bold_font_sizes(monkeypatch):
    rows = chapters() + [row(3, '2.1', x=72, y=220, size=15.96, right=96.5, font='Arial-BoldMT'),
        row(3, 'Results and Discussion', x=108, y=222, size=14.04, right=248, font='TimesNewRomanPS-BoldMT'),
        row(3, '2.1.1 Electrochemical Performance', y=280, size=12, font='TimesNewRomanPS-BoldMT')]
    ir = native_ir(monkeypatch, rows); attach_navigation('unused.pdf', ir)
    sections = ir['numeric_navigation']['sections']
    parent = next(s for s in sections if s['title'] == '2.1 Results and Discussion')
    assert next(s for s in sections if s['title'] == '2.1.1 Electrochemical Performance')['parent_id'] == parent['section_id']


@pytest.mark.parametrize('title_size,title_font,title_x,numeric_tail', [
    (12, 'TimesNewRomanPSMT', 108, False),
    (14.04, 'TimesNewRomanPSMT', 108, False),
    (10, 'TimesNewRomanPS-BoldMT', 108, False),
    (14.04, 'TimesNewRomanPS-BoldMT', 300, False),
    (14.04, 'TimesNewRomanPS-BoldMT', 108, True),
])
def test_mixed_size_support_keeps_prose_table_and_spacing_guards(monkeypatch, title_size, title_font, title_x, numeric_tail):
    rows = chapters() + [row(3, '2.1', x=72, y=220, size=15.96, right=96.5, font='Arial-BoldMT'),
        row(3, 'Accuracy', x=title_x, y=222, size=title_size, right=title_x+90, font=title_font)]
    if numeric_tail: rows.append(row(3, '98.5', x=210, y=222, size=14.04, right=240, font=title_font))
    ir = native_ir(monkeypatch, rows); attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2


@pytest.mark.parametrize('noise', [
    [row(1, '第1 章 绪论....................................1', y=160, size=16)],
    [row(2, '第1 章', 400, y=74, size=9, right=427, font='FandolSong-Regular'), row(2, '绪论', 436, y=74, size=9, right=454, font='FandolSong-Regular')],
    [row(3, '1515 (1x)', y=350, size=12, right=150), row(3, '547.35 (2.77x)', 220, y=350, size=12, right=310)],
    [row(3, '2.82 倍的性能提升', y=350, size=12, right=280)],
    [row(3, '1', 280, y=350, size=12, right=286), row(3, 'exp(x)', 300, y=350, size=12, right=340)],
    [row(3, '2.1', y=350, size=14, right=103), row(3, 'Accuracy', 117, y=350, size=14, right=180), row(3, '98.5', 300, y=350, size=14, right=330)],
])
def test_ignores_toc_headers_table_cells_formulas_and_decimals(monkeypatch, noise):
    ir = native_ir(monkeypatch, sorted(chapters() + noise, key=lambda r: (r[0], r[3], r[2])))
    attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' in ir
    assert len(ir['numeric_navigation']['sections']) == 2


def test_ambiguous_number_is_recorded_without_guessing_parent(monkeypatch):
    rows = chapters() + [row(3, '2.1 实验评估', y=220, size=14),
                         row(3, '2.1 另一实验', y=280, size=14),
                         row(3, '2.1.1 设置', y=340, size=12)]
    ir = native_ir(monkeypatch, rows); attach_navigation('unused.pdf', ir)
    assert 'numeric_navigation' in ir
    nav = ir['numeric_navigation']
    assert len(nav['sections']) == 2
    assert nav['unresolved']


def test_no_complete_numbered_chapter_chain_leaves_ir_unchanged(monkeypatch):
    ir = native_ir(monkeypatch, [row(1, '2.82 倍的性能提升', size=16), row(2, '第3章 实验', size=16)])
    original = copy.deepcopy(ir); attach_navigation('unused.pdf', ir)
    assert ir == original


def test_existing_verified_navigation_is_preserved(monkeypatch):
    ir = native_ir(monkeypatch, chapters())
    ir['numeric_navigation'] = {'version': 'verified', 'sections': [{'section_id': 'existing'}]}
    original = copy.deepcopy(ir); attach_navigation('unused.pdf', ir)
    assert ir == original


@pytest.mark.parametrize('number_size,title_size', [(14, 13.16), (12, 11.28)])
def test_native_mixed_latin_and_cjk_font_sizes_preserve_numbered_heading(monkeypatch, number_size, title_size):
    rows = chapters() + [row(3, '2.1', y=220, size=number_size, right=103),
                         row(3, 'Postman 协议概述', 117, y=219, size=title_size, right=240)]
    ir = native_ir(monkeypatch, rows)
    title = next(l for p in ir['layout']['pages'] for l in p['lines'] if l['text'] == 'Postman 协议概述')
    # Native line.font_size is the dominant Latin font, while the same line's
    # CJK characters and its number retain the nominal 12/14 pt heading size.
    title['chars'][-1]['size'] = number_size
    attach_navigation('unused.pdf', ir)
    assert any(s['title'] == '2.1 Postman 协议概述' for s in ir['numeric_navigation']['sections'])



def test_outline_toc_keeps_section_entries_and_filters_numbered_figure_and_table_lists(monkeypatch):
    entries = [row(1, '目录'), row(1, '2.1 图像实验............3', y=180),
               row(2, '图2-1 图像实验流程............4', y=180),
               row(2, 'Table 2-1 Experimental results............4', y=200),
               row(3, '第2章 图像分析'), row(3, '2.1 图像实验', y=190, size=14)]
    outline = [(1, '第2章 图像分析', 3), (2, '2.1 图像实验', 3)]
    ir = native_ir(monkeypatch, entries, outline)

    attach_navigation('unused.pdf', ir)

    assert [line['text'] for line in navigation_model(ir)['toc']] == ['2.1 图像实验............3']


def test_visible_toc_page_without_dot_leaders_cannot_supply_body_chapters(monkeypatch):
    ir = native_ir(monkeypatch, [row(1, '目录'), row(1, '第1章 绪论', y=180), row(1, '第2章 实验评估', y=240)])
    original = copy.deepcopy(ir); attach_navigation('unused.pdf', ir)
    assert ir == original


def test_compact_table_numeric_tail_is_not_a_numbered_subsection(monkeypatch):
    ir = native_ir(monkeypatch, chapters() + [row(3, '2.1', y=220, size=14, right=103),
                                             row(3, 'Accuracy', 117, y=220, size=14, right=180),
                                             row(3, '98.5', 190, y=220, size=14, right=230)])
    attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2



@pytest.mark.parametrize('role', ['running_header', 'running_footer', 'page_number'])
def test_confirmed_page_furniture_cannot_supply_native_section(monkeypatch, role):
    ir = native_ir(monkeypatch, chapters() + [row(4, '2.1 实验评估', y=92, size=12)])
    node = next(n for n in ir['nodes'] if n.get('text') == '2.1 实验评估')
    node['kind'] = 'UnknownBlock'; node['attrs']['role'] = role
    attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2



def test_same_page_back_matter_boundary_cannot_supply_numeric_evidence(monkeypatch):
    ir = native_ir(monkeypatch, chapters() + [row(3, '方法准确率为98.5%。', y=300, size=12, font='FandolSong-Regular'),
                                             row(3, '参考文献', y=350),
                                             row(3, '其他论文报告准确率为99.9%。', y=400, size=12, font='FandolSong-Regular')])
    attach_navigation('unused.pdf', ir)
    text = '\n'.join(b['text'] for b in navigation_model(ir)['blocks'])
    assert '98.5%' in text and '99.9%' not in text



def test_number_prefix_cannot_reopen_a_closed_native_chapter(monkeypatch):
    ir = native_ir(monkeypatch, chapters() + [row(2, '1.1 研究背景', y=220, size=14),
                                             row(3, '1.2 旧章编号示例', y=220, size=14)])
    attach_navigation('unused.pdf', ir)
    nav = ir['numeric_navigation']
    assert not any(s['title'].startswith('1.2') for s in nav['sections'])
    assert any(s['title'].startswith('1.2') for s in nav['unresolved'])



@pytest.mark.parametrize('opening,closing', [('“', '”'), ('‘', '’'), ('「', '」'), ('『', '』'), ('"', '"'), ("'", "'")])
def test_numbered_heading_without_space_before_opening_quote_keeps_following_siblings(monkeypatch, opening, closing):
    title = '2.1' + opening + 'System 模型' + closing + '总体架构'
    ir = native_ir(monkeypatch, chapters() + [row(3, title, y=220, size=14),
                                             row(3, '2.2 流程设计', y=280, size=14),
                                             row(3, '2.3 服务集成', y=340, size=14)])
    original = copy.deepcopy(ir)
    attach_navigation('unused.pdf', ir)
    nav = ir['numeric_navigation']
    recovered = [s for s in nav['sections'] if s['level'] == 2]
    assert [s['title'] for s in recovered] == [title, '2.2 流程设计', '2.3 服务集成']
    assert len({s['parent_id'] for s in recovered}) == 1
    assert nav['unresolved'] == []
    assert ir['nodes'] == original['nodes'] and ir['layout'] == original['layout']


@pytest.mark.parametrize('noise', [
    [row(3, '2.1“此处仅引用正文中的方法名称”', y=220, size=12, font='FandolSong-Regular')],
    [row(3, '2.1"Accuracy"', y=220, size=14, right=180), row(3, '98.5', 190, y=220, size=14, right=230)],
    [row(3, '2.82“倍性能提升”', y=220, size=14)],
    [row(3, '2.1“x = y”', y=220, size=14)],
])
def test_opening_quote_support_does_not_admit_prose_table_decimal_or_formula(monkeypatch, noise):
    ir = native_ir(monkeypatch, chapters() + noise)
    attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2


@pytest.mark.parametrize('font', ['SimHei', 'ABCDEF+SimHei', 'STHeiti', 'Heiti SC', '黑体'])
def test_explicit_chinese_black_font_recovers_body_sized_nested_native_heading(monkeypatch, font):
    rows = chapters() + [row(3, '2.1 定位误差', y=220, size=14),
                         row(3, '2.1.1 实验总结', y=593, size=12, font=font)]
    ir = native_ir(monkeypatch, rows); original = copy.deepcopy(ir)
    attach_navigation('unused.pdf', ir)
    sections = ir['numeric_navigation']['sections']
    parent = next(s for s in sections if s['title'] == '2.1 定位误差')
    nested = next(s for s in sections if s['title'] == '2.1.1 实验总结')
    assert nested['level'] == 3 and nested['parent_id'] == parent['section_id']
    assert ir['nodes'] == original['nodes'] and ir['layout'] == original['layout']


@pytest.mark.parametrize('font', ['SimSun', 'MicrosoftYaHei', 'NotSimHei', 'SimHeiFake'])
def test_chinese_black_family_recognition_does_not_accept_other_body_fonts(monkeypatch, font):
    ir = native_ir(monkeypatch, chapters() + [row(3, '2.1 实验总结', y=220, size=12, font=font)])
    attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2


@pytest.mark.parametrize('noise', [
    [row(1, '2.1 实验总结...........................46', y=220, size=12, font='SimHei')],
    [row(3, '2.1 实验总结', y=74, size=12, font='SimHei')],
    [row(3, '2.82 倍的性能提升', y=220, size=12, font='SimHei')],
    [row(3, '2.1', y=220, size=12, right=103, font='SimHei'), row(3, 'Accuracy', x=117, y=220, size=12, right=180, font='SimHei'), row(3, '98.5', x=190, y=220, size=12, right=230, font='SimHei')],
    [row(3, '2.1 x = y', y=220, size=12, font='SimHei')],
    [row(3, '2.1.1 实验总结', y=220, size=12, font='SimHei')],
])
def test_chinese_black_heading_keeps_toc_header_table_formula_and_parent_guards(monkeypatch, noise):
    ir = native_ir(monkeypatch, chapters() + noise)
    attach_navigation('unused.pdf', ir)
    assert len(ir['numeric_navigation']['sections']) == 2


def test_unresolved_bookmarks_fall_back_to_native_body_headings(monkeypatch):
    outline = [(1, 'OLE_LINK1', 1), (1, 'OLE_LINK2', 3)]
    rows = [
        row(1, '目录'),
        row(1, '第2章 融合模型 ................................. 3', y=192),
        *chapters(),
        row(3, '2.1 实证分析', y=215, size=14),
        row(3, '2023 −155,40', y=250, size=14),
        row(3, '实证分析中报告的资本回报率为11.73%。', y=285, size=12, font='SimSun'),
    ]
    ir = native_ir(monkeypatch, rows, outline)
    original = copy.deepcopy(ir)

    attach_navigation('unused.pdf', ir)

    assert ir['numeric_navigation']['source'] == 'native_numbered_headings'
    assert ir['numeric_navigation']['toc_visible_page'] == 1
    model = navigation_model(ir)
    intro, chapter, result = model['sections'].values()
    assert (intro['page'], chapter['page'], result['page']) == (2, 3, 3)
    assert result['title'] == '2.1 实证分析'
    assert result['parent_id'] == chapter['section_id']
    witness = next(block for block in model['blocks'] if '11.73%' in block['text'])
    assert witness['section_id'] == result['section_id']
    assert ir['nodes'] == original['nodes'] and ir['layout'] == original['layout']


def test_no_outline_recovers_spelled_english_chapters_and_ignores_running_numbers(monkeypatch):
    rows = [
        row(1, 'Table of Contents'),
        row(1, 'Chapter Two Results ................................. 31', y=182),
        row(2, 'Chapter One Introduction', font='TimesNewRoman-Bold'),
        row(2, 'The text describes the purpose and design of this field study.', y=171,
            size=12, font='TimesNewRoman-Regular'),
        row(3, 'Chapter Two Results', font='TimesNewRoman-Bold'),
        row(3, '2.1 Summary of results', y=220, size=14, font='TimesNewRoman-Bold'),
        row(3, '22 /', y=250, size=14, font='TimesNewRoman-Bold'),
        row(4, '2.2 Seasonal effects', y=220, size=14, font='TimesNewRoman-Bold'),
        row(4, 'Seasonal results show an increase of 0.4 percentage points.', y=250,
            size=12, font='TimesNewRoman-Regular'),
    ]
    ir = native_ir(monkeypatch, rows)
    attach_navigation('unused.pdf', ir)
    model = navigation_model(ir)
    intro, results, summary, seasonal = model['sections'].values()
    assert (intro['title'], results['title']) == ('Chapter One Introduction', 'Chapter Two Results')
    assert summary['parent_id'] == seasonal['parent_id'] == results['section_id']
    assert any('0.4 percentage' in block['text'] and block['section_id'] == seasonal['section_id']
               for block in model['blocks'])


def test_native_numbered_headings_just_below_verified_running_header_are_body(monkeypatch):
    rows = [
        *chapters()[:3],
        row(3, '学位论文 第二章 材料测试', x=70, y=44, size=10, font='SimSun'),
        row(3, '第二章 基于多组试件的材料表面与力学性能', x=73, y=80, right=522),
        row(3, '研究', x=280, y=111, right=315),
        row(3, '2.1 测试条件', y=165, size=14),
        row(4, '学位论文 第二章 材料测试', x=70, y=44, size=10, font='SimSun'),
        row(4, '2.2 实验结果', y=74, size=12, font='SimHei'),
        row(4, '实验显示平均强度为96 MPa。', y=118, size=12, font='SimSun'),
    ]
    ir = native_ir(monkeypatch, rows)
    for item in ir['nodes']:
        if item.get('text') == '学位论文 第二章 材料测试':
            item['attrs']['role'] = 'running_header'
    attach_navigation('unused.pdf', ir)
    model = navigation_model(ir)
    _, chapter, methods, experiment = model['sections'].values()
    assert chapter['title'].endswith('性能 研究')
    assert methods['parent_id'] == experiment['parent_id'] == chapter['section_id']
    assert any('96 MPa' in block['text'] and block['section_id'] == experiment['section_id'] for block in model['blocks'])
