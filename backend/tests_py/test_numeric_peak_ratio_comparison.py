import pytest

import numeric_consistency as n


ABSTRACT = ('在空气中于 220 ℃ 加热 3 h 后，Cu–La 镀层中检测到氧化物。'
            '其 Cu 2p 卫星区与主峰区的面积比增加了 0.124，'
            '低于相同条件下未掺杂铜的增量 0.286，表明掺 La 改变了表面氧化。')
SOURCE = ('在空气中 220 ℃ 加热 3 h 后，可观察到薄膜颜色改变。'
          '相同热处理条件下，Cu 对照的 Cu 2p 卫星区与主峰区面积比增加了 0.286，'
          '而 Cu–La 镀层仅增加 0.124，表面变色也较轻。')


def fixture(source, duplicate=False):
    section = 'measurement'
    title = '3.2 热处理后的表面化学态'
    native = {'section_id': section, 'source_node_id': 'B12', 'block_id': 'B12:p12', 'page': 12,
              'block_type': 'Paragraph', 'text': source,
              'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 11, 'bbox': [1, 1, 2, 2]}]}
    blocks = [native]
    sections = {'root': {'title': '第3章 表面反应', 'parent_id': None},
                section: {'title': title, 'page': 12, 'heading_line_ids': ['L12'], 'parent_id': 'root'}}
    pages = {12: {'lines': [{'id': 'L12', 'text': title}]}}
    if duplicate:
        sections['other'] = {'title': title, 'page': 13, 'heading_line_ids': ['L13'], 'parent_id': 'root'}
        blocks.append({**native, 'section_id': 'other', 'source_node_id': 'B13', 'block_id': 'B13:p13', 'page': 13,
                       'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': 12, 'bbox': [1, 1, 2, 2]}]})
        pages[13] = {'lines': [{'id': 'L13', 'text': title}]}
    model = {'navigation': True, 'sections': sections, 'blocks': blocks, 'pages': pages}
    context = {'abstract': ABSTRACT, 'abstract_spans': n.abstract_spans(ABSTRACT), 'blocks': [],
               'toc': [{'title': title}], 'main_chapter_ids': ['root'],
               'numeric_candidates': n.numeric_candidates(ABSTRACT)[0]}
    structure = {'declarations': [], 'mappings': [], 'contributions': [], 'preconditions': [
        {'id': code, 'passed': True, 'reason': '原文已提供依据', 'suggestion': ''} for code in n.CONDITIONS
    ]}
    return structure, context, model


def test_native_peak_increments_bind_both_specimens_independently():
    structure, context, model = fixture(SOURCE.replace('相同', '相\n同').replace('Cu–La 镀层', 'Cu–La\n 镀层'))
    actions = n._recover_native_peak_ratio_increments(structure, context, model)
    declarations = structure['declarations']
    assert {(row['number'], row['condition']) for row in declarations} == {('0.124', 'Cu–La 镀层'), ('0.286', 'Cu 对照')}
    assert {(row['number'], row['unit']) for row in declarations} == {('0.124', ''), ('0.286', '')}
    assert len(actions) == len(structure['mappings']) == 2
    assert all(m['evidence'][0]['source_node_id'] == 'B12' for m in structure['mappings'])
    assert all(n.numeric_values(row['number']) & n.numeric_values(row['text']) for row in declarations)
    assert not n._recover_native_peak_ratio_increments(structure, context, model)


@pytest.mark.parametrize('source,duplicate', [
    (SOURCE.replace('增加了 0.286', '增加到 0.286'), False),
    (SOURCE.replace('增加了 0.286', '增加了 0.124').replace('仅增加 0.124', '仅增加 0.286'), False),
    (SOURCE.replace('Cu 2p', 'Cu 3p'), False),
    (SOURCE.replace('220 ℃', '250 ℃'), False),
    (SOURCE.replace('加热 3 h', '加热 2 h'), False),
    (SOURCE.replace('增加了 0.286', '增加了 0.286%'), False),
    (SOURCE.replace('Cu–La 镀层', 'Cu–Ce 镀层'), False),
    (SOURCE.replace('相同热处理条件下', '前人研究报告相同热处理条件下'), False),
    (SOURCE, True),
])
def test_same_unit_and_heading_do_not_override_peak_or_specimen_identity(source, duplicate):
    structure, context, model = fixture(source, duplicate)
    assert not n._recover_native_peak_ratio_increments(structure, context, model)
    assert not structure['declarations'] and not structure['mappings']
