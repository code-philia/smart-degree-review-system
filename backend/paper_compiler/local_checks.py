"""Six native-text checks over the shared Paper Model / Paper IR. No network."""
import re
import unicodedata
from statistics import median
from .structure import (abstract_sections, is_conclusion_heading, is_contents_heading, section_display_name,
                        strip_duplicate_chapter_prefix, unnumbered_section_title, _contents_page)

RULES = (31, 34, 35, 36, 37, 38)  # execution keys only; public titles have no rule numbers
_CHAPTER = re.compile(r'^(?:第[一二三四五六七八九十百0-9]+[章篇]|chapter\d+(?:[.．](?!\d))?|\d+(?:[.．]\d+)*[.．、]?)(?:[:：]|[-–—])?', re.I)
_INTRO = re.compile(r'^(?:(?:绪论|绪言|引言|引论|导论)(?:[与和及](?:研究设计|研究背景|研究框架))?|简介|introduction(?:and(?:contextualization|thesisoverview|literaturereview))?)$', re.I)
_ACHIEVEMENTS = re.compile(
    r'^(?:(?:学术)?论文[和与及]科研成果(?:目录|清单)?|'
    r'发表论文[和与及]参加科研情况说明|'
    r'(?:作者简介及)?(?:攻读(?:硕士|博士)?(?:学位)?期间|作者在学期间)'
    r'(?:(?:已发表[和与及]待发表的|(?:已|所)?发表(?:的|或录用的)?)(?:学术)?论文(?:[和与及]科研成果)?(?:目录|清单)?|'
    r'(?:学术)?论文[和与及]科研成果(?:目录|清单)?|(?:取得的|的)?(?:研究|科研|学术)成果(?:目录|清单)?)|'
    r'listofpapers|publications?list|'
    r'(?:listof)?(?:(?:academic|research)?publications(?:and(?:research)?achievements)?|(?:research)?achievements))$', re.I)
_TYPE = re.compile(r'[\[［]\s*([A-Za-z]{1,3})(?:\s*/\s*([A-Za-z]{1,2}))?\s*[\]］]')
_WRAPPED_TYPE = re.compile(r'[\[［][A-Za-z/ \t]*\r?\n[A-Za-z/ \t]*[\]］]')
_CODES = set('M J N C D R S P EB A CM DS PP G GI CP DB Z'.split())
_MEDIA = {'MT', 'DK', 'CD', 'OL', 'MM'}
_YEAR = re.compile(r'(?<!\d)(?:1[5-9]|20)\d{2}(?!\d)')
_PUNCT = re.compile(r'(?<=[\u4e00-\u9fff])\s*([,;:!?])\s*(?=[\u4e00-\u9fff])')
_ZH_PERIOD = re.compile(r'(?<=[\u4e00-\u9fff])\s*(\.)(?!\s*\.)(?=[\u4e00-\u9fff\s”’"）)]|$)')
_CONTENTS_PAGE_NUMBER = r'(?:\d{1,4}|[ivxlcdm]{1,8})\s*$'
_CONTENTS_DOTTED_ENTRY = re.compile(r'(?:(?:[.．]\s*){3,}|…+|·{3,})\s*' + _CONTENTS_PAGE_NUMBER, re.I)
_CONTENTS_SINGLE_DOT = re.compile(r'(?<![.．…·])\.(?=[ \t]+' + _CONTENTS_PAGE_NUMBER + ')', re.I)
KEYWORD_LABEL_COLONS = ":：∶"
BARE_KEYWORD_SEPARATOR = (r'[ \t]+(?=[^,，;；、.!?。！？\r\n]*[,，;；、][ \t]*[^\s,，;；、])'
                          r'(?=[^.!?。！？\r\n]*(?:$|[\r\n]))')
_BARE_KEYWORD_MARKER = rf'(?:^|(?<=[\r\n]))[ \t]*(?:关键词|关键字|key[ \t]*words?\b|index[ \t]+terms\b){BARE_KEYWORD_SEPARATOR}'
_KEYWORD_MARKER = re.compile(
    rf'(?:(?:关键词|关键字)\s*[{KEYWORD_LABEL_COLONS}]|(?:^|(?<=[\r\n]))[ \t]*(?:key\s*words?|index\s+terms)\b'
    rf'(?:\s*[{KEYWORD_LABEL_COLONS}—–]|[ \t]+-[ \t]+|[ \t]*-[ \t]*(?=[\r\n])|[ \t]*[\r\n])|'
    + _BARE_KEYWORD_MARKER + r')[ \t]*', re.I)
_KEYWORD_LABEL = re.compile(_KEYWORD_MARKER.pattern + r'(.*)', re.I | re.S)
_EN_KEYWORD_HEADING = re.compile(rf'^\s*(?:key\s*words?|index\s+terms)\b\s*[{KEYWORD_LABEL_COLONS}—–-]?\s*$', re.I)
_EN_KEYWORD_START = re.compile(r'^\s*(?:key\s*words?|index\s+terms)\b', re.I)
_TERM_SPLIT = re.compile(r'[；;，,、]')
_ENGLISH_SEMICOLON_TERM_SPLIT = re.compile(r'[；;，、]|(?<!\w),|,(?!\w)')
_FRONT_TEXT = {'摘要', '中文摘要', 'abstract', '目录', '目次', 'contents', 'tableofcontents'}
_ABSTRACT_HEADING = {'摘要', '中文摘要', '英文摘要', 'abstract'}
_ABSTRACT_KEYWORDS = re.compile(
    rf'^(?:关键词|关键字|key\s*words?|index\s+terms)(?:\s*[{KEYWORD_LABEL_COLONS}]|\s*$)|' + _BARE_KEYWORD_MARKER, re.I)
_ABSTRACT_END_HEADING = {'目录', '目次', 'contents', 'tableofcontents', '插图', '插图目录',
                         '表格', '表格目录', '图表目录', '算法', '算法目录', '符号对照表',
                         'listoffigures', 'listoftables', 'ccsconcepts', 'acmreferenceformat',
                         '参考文献', 'references', 'bibliography'}
# Numbered objects a self-contained abstract must not cite. Each pattern needs a
# digit so prose words such as 表明, 表达, 表决 and 形式 are never treated as 图/表/式.
_OBJECT_NUMBERS = (
    ('图', re.compile(r'图\s*\d{1,3}(?:\s*[-–—.．]\s*\d{1,3})*')),
    ('表', re.compile(r'表\s*\d{1,3}(?:\s*[-–—.．]\s*\d{1,3})*')),
    ('公式', re.compile(r'公式\s*[（(]?\s*\d{1,3}(?:\s*[-–—.．]\s*\d{1,3})*\s*[)）]?')),
    ('公式', re.compile(r'(?<![公方形模程仪范格款版])式\s*[（(]?\s*\d{1,3}(?:\s*[-–—.．]\s*\d{1,3})*\s*[)）]?')),
    ('参考文献', re.compile(r'[\[［]\s*\d{1,3}(?:\s*[-–—,，]\s*\d{1,3})*\s*[\]］]')),
    ('图', re.compile(r'(?<![A-Za-z])fig(?:ure)?s?\.?\s*\d{1,3}(?:\s*[.．]\s*\d{1,3})?(?!\d)', re.I)),
    ('表', re.compile(r'(?<![A-Za-z])tab(?:le)?s?\.?\s*\d{1,3}(?:\s*[.．]\s*\d{1,3})?(?!\d)', re.I)),
    ('公式', re.compile(r'(?<![A-Za-z])eq(?:uation|n)?s?\.?\s*[(（]?\s*\d{1,3}(?:\s*[-–—.．]\s*\d{1,3})*\s*[)）]?(?!\d)', re.I)),
)
# A chapter label must be a whole visual row: 第4 章 alone, or the number followed
# by an optionally spaced title of at most 40 chars without sentence punctuation.
# Prose such as 第三章的… or 第一章是绪论，… therefore never becomes a chapter label.
_CHAPTER_LABEL = re.compile(r'^第\s*[一二三四五六七八九十百零〇0-9]{1,4}\s*章(?:\s*[^\s，。；：！？、,;:!?]{1,40})?$')
_NUMBERED_CHAPTER_LABEL = re.compile(r'^(?:chapter\s*\d+(?:\s+[^，。；！？,;!?]{1,100})?|\d{1,3}[.．、]?\s+[^\d\W][^，。；！？,;!?]{0,99})$', re.I)
_INSTITUTION_THESIS_LABEL = re.compile(
    r'[\u3400-\u9fff·]{2,30}(?:大学|学院|研究院|研究所|学校)[\u3400-\u9fff]{0,8}学位论文')
_LEADER_LINE = re.compile(r'\.{3,}|…')
# Page furniture above the top margin (running headers, page numbers) is not prior
# chapter content; rows() drops small ones, but 12.6 pt headers survive its 12.5 cut.
_TOP_MARGIN = 0.12
# Running headers live in the very top strip.  Keep this deliberately smaller
# than _TOP_MARGIN: the wider margin is useful when deciding whether a chapter
# heading itself is genuinely in the page body, but using it for *prior prose*
# hid a real 12pt carry-over line placed between the header and the chapter.
_RUNNING_HEADER_MARGIN = 0.09
# A chapter heading is typeset larger than body text. Body-size rows that start with
# 第x章 are 论文组织结构 prose or figure cells, never a chapter opening.
_HEADING_SCALE = 1.25
_EN_PUNCT = re.compile(r'(?<=[A-Za-z0-9%)\]])([，；：！？。])(?=\s|[A-Za-z0-9]|$)')


def compact(text):
    return re.sub(r'\s+', '', text or '').casefold()


def _source(span):
    if span.get('kind') == 'source':
        return span
    ancestors = span.get('ancestor_provenance', span.get('input_provenance', []))
    return next((source for item in ancestors if (source := _source(item))), None)


def _node_page_index(node):
    """Smallest source page for a node, resolving synthetic mutations."""
    pages = [(_source(span) or {}).get('page_index', 10**9) for span in node.get('provenance', [])]
    return min(pages, default=10**9)


def _column_gutters(ir):
    """Require repeated, overlapping prose on both sides of a native gutter."""
    gutters = {}
    for page in ir['layout']['pages']:
        width = page['width']
        boxes, all_boxes = [], []
        for node in ir['nodes']:
            if node['kind'] != 'Paragraph' or not node['text']:
                continue
            for span in node['provenance']:
                source = _source(span)
                if not source or source['page_index'] != page['page_index']:
                    continue
                box = source['bbox']
                text = node['text'][span.get('node_text_start', 0):span.get('node_text_end', len(node['text']))]
                if text.strip() and 0 < box[3] - box[1] < 40 and page['height'] * .09 <= box[1] and box[3] <= page['height'] * .94:
                    all_boxes.append(box)
                if len(compact(text)) >= 20 and width * .25 <= box[2] - box[0] and 0 < box[3] - box[1] < 40:
                    boxes.append(box)
        left = [b for b in boxes if b[2] <= width / 2]
        right = [b for b in boxes if b[0] >= width / 2]
        if len(left) < 3 or len(right) < 3:
            continue
        a, b = max(v[2] for v in left), min(v[0] for v in right)
        overlap = min(max(v[3] for v in left), max(v[3] for v in right)) - max(min(v[1] for v in left), min(v[1] for v in right))
        if b - a >= width * .015 and overlap > 30:
            # Short final lines still belong to their columns; only long
            # lines are required to establish the gutter itself.
            column_boxes = [v for v in all_boxes if v[2] <= width / 2 or v[0] >= width / 2]
            gutters[page['page_index']] = ((a + b) / 2, max(v[3] for v in column_boxes or left + right))
    return gutters


def _reading_position(page, box, gutters):
    gutter = gutters.get(page)
    # Content below the native columns resumes page-wide reading order.
    column = (2 if box[1] > gutter[1] else int(box[0] >= gutter[0])) if gutter else 0
    return page, column, box[1]


def rows(ir, *, retain_top_body=False, column_gutters=None):
    """Join horizontally split glyphs by their PDF baseline, never by semantics."""
    pieces = []
    pages = {page['page_index']:page for page in ir['layout']['pages']}
    for node in ir['nodes']:
        if not node['text'] or node['kind'] in {'UnknownBlock', 'ToCEntry', 'BibliographyEntry'}:
            continue
        for span in node['provenance']:
            source = _source(span)
            if not source or 'bbox' not in source:
                continue
            page = pages[source['page_index']]
            box = source['bbox']
            if box[3]-box[1] <= 12.5 and (box[1] < page['height']*.12 or box[3] > page['height']*.94):
                # Rule 38 needs to distinguish a real carry-over body line
                # just below a running header from the header itself.  Other
                # rules retain the previous conservative header/footer filter.
                if not (retain_top_body and page['height'] * _RUNNING_HEADER_MARGIN <= box[1] < page['height'] * _TOP_MARGIN):
                    continue
            if span.get('kind') == 'synthetic' or len(node['provenance']) == 1:
                text = node['text']
            else:
                text = node['text'][span.get('node_text_start', 0):span.get('node_text_end', len(node['text']))]
            pieces.append((source['page_index'], source['bbox'], text, node))
    grouped = []
    position = lambda page, box: _reading_position(page, box, column_gutters or {})
    for page, box, text, node in sorted(pieces, key=lambda p: (*position(p[0], p[1]), p[1][0])):
        if grouped and position(page, box)[:2] == position(grouped[-1][0], grouped[-1][1])[:2] and abs(box[1] - grouped[-1][1][1]) <= 3 and box[0] >= grouped[-1][1][2] and box[0] - grouped[-1][1][2] <= 60:
            previous = grouped[-1]
            grouped[-1] = (page, [previous[1][0], min(previous[1][1], box[1]), box[2], max(previous[1][3], box[3])], previous[2] + ' ' + text, previous[3])
        else:
            grouped.append((page, list(box), text, node))
    return grouped


def _finding(ir, rule, node, message, token, suggestion, offset=0):
    selected = next((span for span in node['provenance'] if span.get('node_text_start', 0) <= offset < span.get('node_text_end', len(node['text']))), node['provenance'][0])
    source = _source(selected)
    location = None
    if source:
        page = next(p for p in ir['layout']['pages'] if p['page_index'] == source['page_index'])
        x0, y0, x1, y1 = source['bbox']
        if rule == 35:
            line = next((line for line in page.get('lines', []) if line['id'] == source.get('line_id')), None)
            char_offset = offset - selected.get('node_text_start', 0) + source.get('text_offsets', [0])[0]
            char = next((char for char in (line or {}).get('chars', []) if char['start'] <= char_offset < char['end']), None)
            if char:
                x0, y0, x1, y1 = char['bbox']
        rect = dict(x1=x0, y1=y0, x2=x1, y2=y1, width=page['width'], height=page['height'], page_number=source['page_index'] + 1)
        location = {'type': 'pdf_bbox', 'page_number': source['page_index'] + 1,
                    'bounding_rect': rect, 'rects': [rect], 'text_excerpt': node['text'][:600]}
    return {'rule_id': str(rule), 'node_id': node['id'], 'token': token, 'message': message,
            'suggestion': suggestion, 'location': location, 'text_excerpt': (node['text'] or '')[:600]}


def _declaration_title_parts(text, *, displayed=False):
    """Only complete declaration titles supply these parts; prose mentions do not."""
    prefix = r'(?:(?:(?:硕士|博士)?研究生|硕士|博士)?(?:学位|毕业)?论文)?'
    originality = r'(?:(?:原创性|独创性)(?:声明书?|说明书?)|原创声明书?|学术诚信声明书?)'
    usage = (r'(?:(?:(?:版权)?使用|版权)授权(?:书|说明书?|声明书?)?|'
             r'授权使用(?:书|说明书?|声明书?)?|版权使用(?:说明书?|声明书?|书)|'
             r'使用权限(?:说明书?|声明书?)?|使用许可(?:说明书?|声明书?|书)?)')
    separator = r'(?:[和与及暨、]|以及)'
    title = compact(unicodedata.normalize('NFKC', text))
    # A real institution-prefixed heading is still a declaration, without
    # enumerating universities or dropping arbitrary prose before an alias.
    if displayed and not re.match(r'^(?:详见|参见|未提供|未提交|未签署|缺少|缺失|本章|本文|关于|有关)', title):
        institution = re.match(r'^[\u3400-\u9fffA-Za-z·]{1,35}(?:大学|学院|研究生院|研究院|研究所|学校)', title)
        if institution:
            title = title[institution.end():]
    if re.fullmatch(prefix + originality, title):
        return {'原创性声明'}
    if re.fullmatch(prefix + usage, title):
        return {'使用授权说明'}
    if (re.fullmatch(prefix + originality + separator + prefix + usage, title)
            or re.fullmatch(prefix + usage + separator + prefix + originality, title)):
        return {'原创性声明', '使用授权说明'}
    return set()


def _declaration_titles(ir, visual_rows):
    """Recover one short horizontal title band, including skewed native glyphs.

    This is deliberately local to declarations: the stricter rows() geometry
    remains unchanged for chapter, punctuation and abstract checks.
    """
    by_id = {node['id']: node for node in ir['nodes']}
    pending = [node['id'] for node in ir['nodes'] if node['kind'] in {
        'ToC', 'ToCEntry', 'Bibliography', 'BibliographyEntry', 'UnknownBlock',
        'Figure', 'Table', 'Caption', 'Equation', 'MathExpression'}]
    excluded = set()
    while pending:
        node_id = pending.pop()
        if node_id not in excluded:
            excluded.add(node_id)
            pending.extend(by_id[node_id]['children'])
    pages = {}
    page_layout = {page['page_index']: page for page in ir['layout']['pages']}
    # Shared rows() may already have joined alternate glyph baselines in the
    # wrong horizontal order. Recover declarations directly from live IR spans;
    # immutable layout text must not restore a deleted or edited declaration.
    for node in ir['nodes']:
        if node['id'] in excluded or not node['text']:
            continue
        for span in node['provenance']:
            source = _source(span)
            if not source or 'bbox' not in source:
                continue
            page, box = source['page_index'], source['bbox']
            layout = page_layout[page]
            if box[3] - box[1] <= 12.5 and (box[1] < layout['height'] * .12
                                          or box[3] > layout['height'] * .94):
                continue
            if span.get('kind') == 'synthetic' or len(node['provenance']) == 1:
                text = node['text']
            else:
                text = node['text'][span.get('node_text_start', 0):span.get('node_text_end', len(node['text']))]
            if not compact(text):
                continue
            width = layout.get('width', 0)
            displayed = node['kind'] == 'Heading' or bool(width and box[3] - box[1] >= 14
                and abs((box[0] + box[2]) / 2 - width / 2) <= width * .12)
            pages.setdefault(page, []).append((box, compact(text), displayed))
    found = {}
    for page, entries in pages.items():
        # PDF faux bold can paint one heading repeatedly at subpoint offsets.
        unique = []
        for box, text, displayed in entries:
            if not any(text == other_text and max(abs(a - b) for a, b in zip(box, other)) <= 1
                       for other, other_text, _ in unique):
                unique.append((box, text, displayed))
        groups = []
        for box, text, displayed in sorted(unique, key=lambda entry: (entry[0][0], entry[0][1])):
            compatible = []
            for group in groups:
                previous = group['pieces'][-1][0]
                heights = [piece[0][3] - piece[0][1] for piece in group['pieces']] + [box[3] - box[1]]
                overlap = min(previous[3], box[3]) - max(previous[1], box[1])
                gap = box[0] - previous[2]
                band = max(group['bottom'], box[3]) - min(group['top'], box[1])
                if (min(heights) > 0 and 0 <= gap <= 3 * min(heights)
                        and overlap >= .2 * min(previous[3] - previous[1], box[3] - box[1])
                        and max(heights) <= 1.5 * min(heights)
                        and band <= 2 * median(heights)):
                    compatible.append(group)
            if len(compatible) == 1:
                group = compatible[0]
                group['pieces'].append((box, text, displayed))
                group['top'] = min(group['top'], box[1])
                group['bottom'] = max(group['bottom'], box[3])
            else:
                # Ambiguous bands cannot provide a title by dropping a neighbor.
                for group in compatible:
                    group['ambiguous'] = True
                groups.append({'pieces': [(box, text, displayed)], 'top': box[1],
                               'bottom': box[3], 'ambiguous': bool(compatible)})
        for group in groups:
            # Do not select an alias substring from a longer physical text band.
            title = ''.join(text for _, text, _ in group['pieces'])
            if group['ambiguous'] or len(group['pieces']) > 32 or len(title) > 45:
                continue
            parts = _declaration_title_parts(title, displayed=any(piece[2] for piece in group['pieces']))
            if parts:
                found.setdefault(page, set()).update(parts)
    return found


def title_page_evidence(ir, visual_rows):
    if any(n['kind'] == 'TitlePage' for n in ir['nodes']):
        return True
    grouped = {}
    for page, box, text, node in visual_rows:
        grouped.setdefault(page, []).append(compact(text))
    declarations = _declaration_titles(ir, visual_rows)
    uncertain = False
    for page in sorted(grouped)[:6]:
        texts = grouped[page]
        if any(t in {'摘要', 'abstract', '目录', '目次', 'contents'} or re.match(r'^(?:关键词|关键字|keywords?)(?:[:：]|$)', t) or _INTRO.fullmatch(_CHAPTER.sub('', t)) for t in texts):
            break
        if any(re.search(r'(?:\.\s*){3,}\s*\d+\s*$', t) for t in texts):
            break  # A contents continuation cannot be an unfamiliar title page.
        if declarations.get(page):
            continue
        metadata = sum(bool(re.match(r'^(?:作者|姓名|学号|导师|指导教师|学科|专业|学院|申请学位|student|supervisor|department)', t)) for t in texts)
        if metadata >= 2:
            return True
        # Dense prose without a large centered title cannot serve as a title page.
        centered = any(box[3]-box[1] >= 14 and abs((box[0]+box[2])/2 - ir['layout']['pages'][page]['width']/2) < 80 for index,box,_,_ in visual_rows if index==page)
        if sum(map(len,texts)) > 250 and not centered:
            continue
        # A readable but unfamiliar front-page layout remains unconfirmed.
        uncertain = True
    return None if uncertain else False


def current_abstract_sections(ir, visual_rows=None):
    # Use current IR text so deleted/edited nodes cannot be restored from the
    # immutable original PDF observations retained in layout.
    visible_pages = {page['page_index']: {'width': page['width'], 'height': page['height'],
                                        'images': page.get('images', []), 'lines': []}
                     for page in ir['layout']['pages']}
    for page, box, text, node in (visual_rows if visual_rows is not None else rows(ir)):
        visible_pages[page]['lines'].append({'text': text, 'bbox': box, 'font_size': box[3] - box[1],
                                            'is_heading': node['kind'] == 'Heading'})
    profile = ir.get('metadata', {}).get('document_admission', {}).get('structure', {}).get('profile', 'chinese-thesis')
    return abstract_sections([visible_pages[index] for index in sorted(visible_pages)], profile)


def _achievement_directory(ir, visual_rows):
    """Require a live native heading, excluding contents and citation subtrees."""
    by_id = {node['id']: node for node in ir['nodes']}
    def descendants(kinds):
        pending = [node['id'] for node in ir['nodes'] if node['kind'] in kinds]
        excluded = set()
        while pending:
            nid = pending.pop()
            if nid not in excluded:
                excluded.add(nid)
                pending.extend(by_id[nid]['children'])
        return excluded
    blocked = descendants({'ToC', 'ToCEntry', 'UnknownBlock', 'Figure', 'Table',
                           'Caption', 'Equation', 'MathExpression'})
    excluded = blocked | descendants({'BibliographyEntry'})
    def is_achievement_title(text):
        return _ACHIEVEMENTS.fullmatch(compact(unicodedata.normalize('NFKC', text)))

    if any(node['id'] not in excluded and node['kind'] == 'Heading'
           and is_achievement_title(text)
           for _, _, text, node in visual_rows):
        return True
    # An unfamiliar back heading can remain inside a bibliography entry in the
    # shared IR. Recover only its live, independently displayed native title;
    # do not change bibliography boundaries or any other detector's view.
    pages = {page['page_index']: page for page in ir['layout']['pages']}
    sizes = [line['font_size'] for page in pages.values() for line in page.get('lines', [])
             if len(compact(line['text'])) >= 20 and not is_achievement_title(line['text'])]
    normal = median(sizes) if sizes else 0
    if not normal:
        return False
    for node in ir['nodes']:
        if node['kind'] not in {'Paragraph', 'BibliographyEntry'} or not node['text']:
            continue
        # Bibliography entries are eligible only for this geometric recovery;
        # a contents/table/header ancestor is never eligible.
        if node['id'] in blocked:
            continue
        for span in node['provenance']:
            if span.get('kind') != 'source':
                continue
            text = node['text'][span.get('node_text_start', 0):span.get('node_text_end', len(node['text']))]
            if not is_achievement_title(text):
                continue
            page = pages[span['page_index']]
            lines = page.get('lines', [])
            position = next((i for i, line in enumerate(lines) if line.get('id') == span.get('line_id')), None)
            if position is None:
                continue
            line = lines[position]
            # Some English publication lists use body-size or modestly enlarged
            # bold titles. Recover these only with independent native layout
            # and list evidence; never relax the shared heading/bibliography IR.
            chars = [char for char in line.get('chars', []) if char.get('text', '').strip()]
            bold = bool(chars) and all(char.get('flags', 0) & 16 for char in chars)
            first_body = not any(previous['bbox'][1] >= page['height'] * .09 for previous in lines[:position])
            following = compact(lines[position+1]['text']) if position+1 < len(lines) else ''
            publication_list = re.match(r'^(?:(?:as)?(?:first|co[-‐‑–]?)authors?[:：]?$|\[\d+\]|\d+[.)、])', following)
            understated_title = (line['font_size'] >= normal and bold and first_body and publication_list
                                 and abs((line['bbox'][0]+line['bbox'][2])/2-page['width']/2) <= page['width']*.1)
            if (compact(line['text']) == compact(text) and (line['font_size'] >= normal * 1.22 or understated_title)
                    and page['height'] * .09 <= line['bbox'][1] < page['height'] * .9
                    and (position == 0 or line['bbox'][1] - lines[position-1]['bbox'][3] >= normal * .8)):
                return True
    return False


def core_parts(ir, *, abstracts=None):
    visual_rows = rows(ir)
    abstracts = current_abstract_sections(ir, visual_rows) if abstracts is None else abstracts
    structure = ir.get('metadata', {}).get('document_admission', {}).get('structure', {})
    observed = structure.get('observed_sections', {})
    profile = structure.get('profile', 'chinese-thesis')
    texts = [compact(text) for _, _, text, _ in visual_rows]
    def chapter_title(text):
        return compact(unnumbered_section_title(text))

    introductions = [(page, box) for page, box, text, _ in visual_rows
                     if _INTRO.fullmatch(chapter_title(text))]
    toc_pages = [page for page, _, text, _ in visual_rows if re.search(r'(?:\.\s*){3,}\s*\d+\s*$', text)]
    intro_page = min((page for page, _ in introductions), default=0)
    intro_height = max((box[3] - box[1] for page, box in introductions if page == intro_page), default=0)
    body_start = max(max(toc_pages, default=-1) + 1, intro_page)
    # An organization diagram can contain a numbered label identical to the
    # final chapter title. Its smaller lettering cannot close the body scope.
    conclusions = [page for page, box, text, node in visual_rows
                   if page >= body_start and node['kind'] == 'Heading'
                   and node['attrs'].get('level', 1) == 1
                   and is_conclusion_heading(text) and box[3] - box[1] >= intro_height * .88]
    bibliography = [page for page, _, text, node in visual_rows if page >= body_start
                    and node['kind'] == 'Heading' and compact(text) in {'参考文献', 'references', 'bibliography'}]
    body_end = min(conclusions + bibliography, default=len(ir['layout']['pages']))
    kinds = {node['kind'] for node in ir['nodes']}
    declarations = set().union(*_declaration_titles(ir, visual_rows).values())
    by_id = {node['id']: node for node in ir['nodes']}
    return {
        '题名页': title_page_evidence(ir, visual_rows),
        '原创性声明': '原创性声明' in declarations,
        '使用授权说明': '使用授权说明' in declarations,
        '摘要': abstracts.get('摘要', {}).get('status') == 'complete',
        '英文摘要': profile == 'research-article' or abstracts.get('英文摘要', {}).get('status') == 'complete',
        '关键词': any(value['has_keywords'] for value in abstracts.values()) or any(re.match(r'^(?:关键词|关键字|keywords?)(?:[:：]|$)', text) for text in texts),
        '目录': 'ToC' in kinds or bool(_current_contents_pages(ir, visual_rows)),
        # Native admission resolves split headings and compares font size across fonts.
        '引言': observed.get('引言', bool(introductions)),
        '主体': observed.get('主体') is True or
                any(node['kind'] == 'Section' and node['attrs'].get('level', 1) == 1 and
                    any(child['kind'] == 'Heading' and any(body_start <= (_source(span) or {}).get('page_index', -1) < body_end for span in child['provenance']) and not _INTRO.fullmatch(chapter_title(child['text'])) and
                        not is_conclusion_heading(child['text'])
                        for child in (by_id[nid] for nid in node['children'])) for node in ir['nodes']),
        '结论': observed.get('结论', bool(conclusions)),
        '参考文献': 'Bibliography' in kinds,
        '学术论文和科研成果目录': profile == 'research-article' or _achievement_directory(ir, visual_rows),
    }


def prose_nodes(ir):
    by_id = {node['id']: node for node in ir['nodes']}
    pending = [node['id'] for node in ir['nodes'] if node['kind'] in {'BackMatter', 'Bibliography', 'Biography', 'Figure', 'Table', 'Equation', 'MathExpression'}]
    excluded = set()
    while pending:
        nid = pending.pop()
        excluded.add(nid)
        pending.extend(by_id[nid]['children'])
    return [node for node in ir['nodes'] if node['kind'] == 'Paragraph' and node['text'] and node['id'] not in excluded]


def english_prose(text):
    return (not re.search(r'[\u4e00-\u9fff]', text)
            and len(re.findall(r'\b[A-Za-z]{2,}\b', text)) >= 4
            and bool(re.search(r'\b[A-Za-z]+(?:\s+[A-Za-z]+){2}\b', text))
            and bool(re.search(r'[.!?。！？](?:\s|$)', text))
            and not re.search(r'(?m:^\s*(?:USER|SYS|ASSISTANT|SYSTEM|HUMAN)\s*[:：])|'
                              r'\b[\w.-]+\.(?:pdf|docx?|xlsx?|pptx?|txt|csv|json)\b', text, re.I))


def punctuation_prose(node, pages):
    """Require sentence evidence; fragments and scanned text are not violations."""
    text = node['text']
    front_label = re.match(r'^(?:姓名|名|导师|师|学院|院系|系|学科(?:/专业)?(?:名称)?|学位类型|申请学位)[:：]', compact(text))
    declaration = re.match(r'^本人(?:郑重声明|同意学校)', compact(text))
    if not (front_label or declaration or re.search(r'[。！？]', text) or _ZH_PERIOD.search(text) or english_prose(text)):
        return False
    if re.search(r'https?://|www\.|[`<>{}|⊲▹]|//|(?m:^\s*(?:#|\d+\s*[:：]))|'
                 r'(?m:^\s*[\[［]\d+[\]］])|[A-Za-z_]\w*\s*:\s*(?:true|false|null|None)\b|'
                 r'(?m:^\s*(?:Input|Output|Require|Ensure)\s*[:：])|'
                 r'(?m:^\s*(?:foreach|end\s+for)\b)|'
                 r'(?:输入|输出|参数|初始化|扩展|相关性)\s*[:：]|'
                 r'(?:系统指令|初始问题|角色设定|角色目标)\s*[:：]|\bCase\s*\d+|'
                 r'(?:原告|被告).{0,12}诉称|本院认为|书记员|'
                 r'命名空间|标识符.{0,8}格式|'
                 r'(?:代码|配置|模板|示例|提示词)\s*[:：]|'
                 r'\b(?:print|def|import|if|while)\s*\(', text, re.I):
        return False
    if _TYPE.search(text) and _YEAR.search(text):
        return False
    for span in node['provenance']:
        source = _source(span)
        if not source:
            continue
        box = source['bbox']
        area = (box[2]-box[0]) * (box[3]-box[1])
        for image in pages[source['page_index']].get('images', []):
            overlap = max(0, min(box[2], image[2])-max(box[0], image[0])) * max(0, min(box[3], image[3])-max(box[1], image[1]))
            if area and overlap >= area * .8:
                return False
    return True


def punctuation_literals(text):
    """Quoted data and bracketed technical notation retain their separators."""
    ranges = [(m.start(), m.end()) for m in re.finditer(r'"[^\"]*"|[“”][^“”]*[“”]|‘[^’]*’|错误[!！]\s*未定义书签[。.]?', text)]
    ranges.extend((m.start(), m.end()) for m in re.finditer(r'“[^”\n]*”', text))
    ranges.extend((m.start(), m.end()) for m in re.finditer(r'(?m:^\s*[一二三四五六七八九十]+\.)', text))
    # Inline mathematics does not make later sentences in a merged paragraph code.
    # Keep the existing operator exclusion within its Chinese sentence instead.
    ranges.extend(m.span() for m in re.finditer(r'[^。！？]*[=←→][^。！？]*(?:[。！？]|$)', text))
    pairs = dict(zip('([（［⟨〈', ')]）］⟩〉'))
    stack = []
    for index, char in enumerate(text):
        if char in pairs:
            stack.append((char, index))
        elif stack and char == pairs[stack[-1][0]]:
            opening, start = stack.pop()
            inside = text[start+1:index]
            if opening in '⟨〈[［' or (len(re.findall(r'[\u4e00-\u9fff]', inside)) <= 24 and not re.search(r'[。！？]', inside)):
                ranges.append((start, index+1))
    return ranges


def _contents_leader_positions(pages):
    """Recognize a single dot leading to the native contents page-number column."""
    positions = {}
    for index, page in pages.items():
        lines = [line for line in page.get('lines', []) if line.get('id') and line.get('bbox')]
        column_edges = [line['bbox'][2] for line in lines if _CONTENTS_DOTTED_ENTRY.search(line['text'])]
        if len(column_edges) < 2 or not _contents_page(page):
            continue
        for line in lines:
            dot = _CONTENTS_SINGLE_DOT.search(line['text'])
            if dot and sum(abs(edge - line['bbox'][2]) <= 3 for edge in column_edges) >= 2:
                positions[index, line['id']] = dot.start()
    return positions


def _contents_node_leaders(node, positions):
    offsets = set()
    for span in node['provenance']:
        source = _source(span)
        if not source or (dot := positions.get((source['page_index'], source.get('line_id')))) is None:
            continue
        start = span.get('node_text_start', 0)
        position = start + dot - source.get('text_offsets', [0])[0]
        if start <= position < span.get('node_text_end', len(node['text'])):
            offsets.add(position)
    return offsets


def _native_math_terminal_glyph(source, offset, page, equation_number, relation):
    """Recognize a math-font glyph extracted as a dot after a raised CJK label."""
    chars = source.get('chars', [])
    glyph = next((char for char in chars if char.get('start') == offset and char.get('text') == '.'), None)
    if glyph is None or 'math' not in glyph.get('font', '').casefold() or not glyph.get('size'):
        return False
    x0, y0, x1, y1 = glyph['bbox']
    size = glyph['size']
    labels = [char for char in chars if char['end'] <= offset and char['text'].strip()]
    if not labels or any(char['size'] > size * .85 or char['bbox'][1] >= y0 for char in labels):
        return False
    if not 0 <= x0 - labels[-1]['bbox'][2] <= size:
        return False

    def overlaps(box):
        return min(y1, box[3]) - max(y0, box[1]) >= (y1 - y0) * .5

    numbered = False
    math_chars = []
    for line in page['lines']:
        if not overlaps(line['bbox']):
            continue
        if line.get('block_id') == source.get('block_id') and equation_number.fullmatch(line['text'].strip()):
            opening = next((char for char in line.get('chars', []) if char['text'].strip()), None)
            numbered |= bool(opening and opening['bbox'][0] >= max(x1, page['width'] * .72))
        math_chars.extend(char for char in line.get('chars', []) if char['text'].strip()
                          and char['font'] == glyph['font'] and char['bbox'][2] <= x0 and overlaps(char['bbox']))
    if not numbered:
        return False
    frontier = x0
    for char in sorted(math_chars, key=lambda item: -item['bbox'][2]):
        left, _, right, _ = char['bbox']
        # A superscript label can occupy the space between baseline glyphs.
        if frontier - right > size * 2:
            break
        frontier = min(frontier, left)
        if relation.fullmatch(char['text']):
            return True
    return False


_CASE_VALUE = r'[+−-]?\d+(?:\.\d+)?\s*[,;，；]'
_CASE_OPEN_VALUE = re.compile(r'[{｛⎧⎨]\s*' + _CASE_VALUE)
_CASE_BRANCH_VALUE = re.compile(_CASE_VALUE)


def _multiline_case_terminal(box, block, lines, width, equation_number, relation):
    """Require a braced group, aligned branch columns and an adjacent equation."""
    height = box[3] - box[1]
    block_lines = [row for row in lines if row[4] == block]

    def midpoint(rect):
        return (rect[1] + rect[3]) / 2

    def same_row(first, second):
        return min(first[3], second[3]) - max(first[1], second[1]) >= height * .4

    lower_values = [rect for rect, text, *_ in block_lines
                    if _CASE_BRANCH_VALUE.fullmatch(text) and same_row(rect, box)
                    and 0 <= box[0] - rect[2] <= 3 * height]
    for lower in lower_values:
        for upper, text, *_ in block_lines:
            if (not _CASE_OPEN_VALUE.fullmatch(text) or abs(upper[2] - lower[2]) > height
                    or not .6 * height <= midpoint(lower) - midpoint(upper) <= 5 * height):
                continue
            if not any(same_row(rect, upper) and abs(rect[0] - box[0]) <= height
                       and rect[0] >= upper[2] and re.search(r'[\u3400-\u9fff]', text)
                       for rect, text, *_ in block_lines):
                continue
            low, high = midpoint(upper) - height / 2, midpoint(lower) + height / 2
            if not any(rect[0] >= max(box[2], width * .72) and low <= midpoint(rect) <= high
                       and equation_number.fullmatch(text) for rect, text, *_ in block_lines):
                continue
            if any(0 <= upper[0] - rect[2] <= 2 * height and low <= midpoint(rect) <= high
                   and relation.search(text) and not re.search(r'[\u3400-\u9fff]', text)
                   for rect, text, *_ in lines):
                return True
    return False


_BRACE_GLYPHS = re.compile(r'[⎧⎨⎩⎪\uf8f1-\uf8f4]+')
_BRACE_SHAPE = re.compile(r'⎧⎪*⎨⎪*⎩')
_TEX_EXTENSIBLE_MATH_FONT = re.compile(r'(?:[A-Z]{6}\+)?txexs?', re.I)
_TEX_BRACE_GLYPHS = str.maketrans('\uf8f1\uf8f2\uf8f3\uf8f4', '⎧⎨⎩⎪')
_CASE_LABEL_VALUE = re.compile(r'(?:[A-Za-z][A-Za-z0-9_-]{0,24}|[+−-]?\d+(?:\.\d+)?)\s*[,;，；]')


def _native_case_braces(page):
    """Group the vertical pieces of a native left brace, including TeX glyphs."""
    fragments = {}
    for line in page['lines']:
        glyphs = re.sub(r'\s+', '', line['text'])
        if not _BRACE_GLYPHS.fullmatch(glyphs) or line.get('block_id') is None:
            continue
        if re.search(r'[\uf8f1-\uf8f4]', glyphs):
            chars = [c for c in line.get('chars', []) if c.get('text', '').strip()]
            if not chars or any(not _TEX_EXTENSIBLE_MATH_FONT.fullmatch(c.get('font') or '') for c in chars):
                continue
            glyphs = glyphs.translate(_TEX_BRACE_GLYPHS)
        fragments.setdefault(line['block_id'], []).append((line['bbox'], glyphs))
    for parts in fragments.values():
        parts.sort(key=lambda part: part[0][1])
        boxes = [box for box, _ in parts]
        if (_BRACE_SHAPE.fullmatch(''.join(glyphs for _, glyphs in parts))
                and all(abs(box[0] - boxes[0][0]) <= 2 and abs(box[2] - boxes[0][2]) <= 2 for box in boxes)
                and all(current[1] - previous[3] <= previous[3] - previous[1]
                        for previous, current in zip(boxes, boxes[1:]))):
            yield boxes[0][0], boxes[0][1], max(box[2] for box in boxes), max(box[3] for box in boxes)


def _split_brace_case_terminal(box, block, lines, width, braces, equation_number, relation):
    """Identify the final condition of a numbered equation with separate branch labels."""
    height = box[3] - box[1]

    def center(rect):
        return (rect[1] + rect[3]) / 2

    def same_row(left, right):
        return min(left[3], right[3]) - max(left[1], right[1]) >= .4 * height

    for brace in braces:
        if not (brace[2] < box[0] and brace[1] < box[1] < box[3] <= brace[3]
                and brace[3] - box[3] <= height):
            continue
        rows = [(rect, text) for rect, text, _, _, owner in lines if owner == block
                and brace[1] <= center(rect) <= brace[3]]
        condition_rows = [(rect, text) for rect, text, *_ in lines
                          if brace[1] <= center(rect) <= brace[3]
                          and abs(rect[0] - box[0]) <= height / 2 and _DISPLAY_TEXT_TAIL.fullmatch(text)]
        # A branch may contain an entire product or transposed operand with
        # subscripts, leaving only the short condition on a separate PDF span.
        def math_branch(rect):
            return any(same_row(value, rect) and brace[2] <= value[0] < value[2] <= rect[0]
                       and rect[0] - value[2] <= 4 * height
                       and re.search(r'[A-Za-z\u0370-\u03ff\U0001d400-\U0001d7ff]', text)
                       and re.search(r'[(),]', text) and not re.search(r'[\u3400-\u9fff]', text)
                       for value, text, *_ in lines)
        complex_branches = (math_branch(box) and sum(
            rect[1] < box[1] - height / 2 and text.endswith((',', '，')) and math_branch(rect)
            for rect, text in condition_rows) >= 2)
        values = [rect for rect, text in rows if 0 <= rect[0] - brace[2] <= height and rect[2] < box[0]
                  and _CASE_LABEL_VALUE.fullmatch(unicodedata.normalize('NFKC', text))]
        if not complex_branches and not any(same_row(rect, box) for rect in values):
            continue
        if not complex_branches and not any(rect[1] < box[1] - height / 2 and any(same_row(rect, condition) and
                    abs(condition[0] - box[0]) <= height / 2 and text.endswith((',', ';', '，', '；'))
                    for condition, text in rows) for rect in values):
            continue
        left = [rect for rect, text, *_ in lines if 0 <= brace[0] - rect[2] <= 2 * height
                and abs(center(rect) - center(brace)) <= height and relation.fullmatch(text[-1:])
                and not re.search(r'[\u3400-\u9fff]', text)]
        if any(rect[0] >= max(box[2], width * .72) and equation_number.fullmatch(text)
               and any(same_row(rect, lhs) for lhs in left) for rect, text, *_ in lines):
            return True
    return False


_HYPOTHESIS_BRANCH = re.compile(r'^\s*[H𝐻](?P<index>[01])\s*[:：]\s*[\u3400-\u9fff]+\s*[,\.]\s*$')
_MATH_PUNCTUATION_FONT = re.compile(r'math|newtxmi', re.I)
_DISPLAY_ANNOTATION_OPERATOR = re.compile(r'[=≠≡∼≈≤≥∈∉→←⇒+−×÷∑∫]')
_DISPLAY_TEXT_TAIL = re.compile(r'\s*[\u3400-\u9fff]{1,16}[,.]\s*')


def _math_letters_on_baseline(line, mark):
    size, (_, top, _, bottom) = mark['size'], mark['bbox']
    return [char for char in line.get('chars', []) if char['font'] == mark['font']
            and char['text'].isalpha() and abs(char['size'] - size) <= size * .05
            and abs(char['bbox'][1] - top) <= size * .18
            and abs(char['bbox'][3] - bottom) <= size * .18]


def _native_math_display_tail_period(source, offset, page, equation_number, relation):
    """Ground a math-font dot in the native geometry of an attached or split display."""
    text = source['text'].rstrip()
    if offset != len(text) - 1:
        return False
    mark = next((char for char in source.get('chars', []) if char['start'] == offset), None)
    if (not mark or mark['text'] != '.' or not mark['size']
            or not _MATH_PUNCTUATION_FONT.search(mark.get('font') or '')):
        return False
    size, (_, top, right, bottom) = mark['size'], mark['bbox']
    width = page['width']
    left = source['bbox'][0]
    block = source.get('block_id')

    def centered(start):
        return right - start <= width * .68 and abs((start + right) / 2 - width / 2) <= width * .08

    def same_row(line):
        return min(bottom, line['bbox'][3]) - max(top, line['bbox'][1]) >= size * .45

    math = [line for line in page['lines'] if line is not source and line['bbox'][2] <= left + 1
            and same_row(line) and not re.search(r'[\u3400-\u9fff]', line['text'])
            and _math_letters_on_baseline(line, mark)]
    letters = _math_letters_on_baseline(source, mark)
    cleaned = re.sub(r'\.(?:\s*\.){2,}', '', text)
    if letters and letters[0]['start'] == len(text) - len(text.lstrip()):
        if re.search(r'[，；：。！？;:!?]|\.(?!\d)', cleaned[:-1]):
            return False
        tail = re.search(r'[\u3400-\u9fff]+\s*\.$', text)
        if (tail and _DISPLAY_TEXT_TAIL.fullmatch(tail[0]) and centered(left) and len(letters) >= 2
                and not re.search(r'[\u3400-\u9fff]', text[:tail.start()])
                and _DISPLAY_ANNOTATION_OPERATOR.search(text)):
            return True
        # An aligned right-margin tag and a separate relation provide display
        # evidence even when this fragment has an embedded text annotation.
        return (block is not None
                and any(line.get('block_id') == block and relation.search(line['text'])
                        and centered(line['bbox'][0]) for line in math)
                and any(line.get('block_id') == block and same_row(line)
                        and line['bbox'][0] >= max(right, width * .72)
                        and equation_number.fullmatch(line['text'].strip()) for line in page['lines']))

    if not _DISPLAY_TEXT_TAIL.fullmatch(text):
        return False
    # The numbered display checks below require the exact relationship of a
    # detached tag to the expression and its terminal glyph.
    if any(same_row(line) and line['bbox'][2] > right and equation_number.fullmatch(line['text'].strip())
           for line in page['lines']):
        return False
    # TeX extraction can place a fraction's numerator and denominator above
    # and below the terminal mark, with the delimiter glyphs in separate lines.
    delimiters = {'\x12': [], '\x13': []}
    raised_math = []
    for line in page['lines']:
        value = line['text'].strip()
        x0, y0, x1, _ = line['bbox']
        if value in delimiters and 0 <= top - y0 <= 2 * size:
            char = next((char for char in line.get('chars', []) if char['text'] == value), None)
            if char and _TEX_EXTENSIBLE_MATH_FONT.fullmatch(char.get('font') or ''):
                delimiters[value].append(line['bbox'])
        elif (x1 <= left and 0 < top - y0 <= size and not re.search(r'[\u3400-\u9fff]', value)
              and _DISPLAY_ANNOTATION_OPERATOR.search(value)
              and any(char['text'].isalpha() and char['font'] == mark['font']
                      for char in line.get('chars', []))):
            raised_math.append((x0, x1))
    for closing in delimiters['\x13']:
        if (0 <= left - closing[2] <= size and any(
                abs(opening[1] - closing[1]) <= size * .2 and centered(opening[0])
                and any(opening[2] <= start < end <= closing[0] for start, end in raised_math)
                for opening in delimiters['\x12'])):
            return True

    # With a larger gap, require a matching upper row of a piecewise display.
    # Both condition marks must be math glyphs, and both expression columns align.
    for lower in math:
        if (block is None or lower.get('block_id') != block or left - lower['bbox'][2] > 7 * size
                or not centered(lower['bbox'][0]) or not _DISPLAY_ANNOTATION_OPERATOR.search(lower['text'])):
            continue
        for upper in page['lines']:
            if (not 0.75 * size <= source['bbox'][1] - upper['bbox'][1] <= 2.5 * size
                    or abs(left - upper['bbox'][0]) > size * .25
                    or not _DISPLAY_TEXT_TAIL.fullmatch(upper['text'])
                    or not upper['text'].rstrip().endswith(',')):
                continue
            comma = next((char for char in upper.get('chars', [])
                          if char['start'] == len(upper['text'].rstrip()) - 1), None)
            if not comma or comma['font'] != mark['font'] or abs(comma['size'] - size) > size * .05:
                continue
            if any(line.get('block_id') == upper.get('block_id')
                   and abs(line['bbox'][0] - lower['bbox'][0]) <= size * .25
                   and line['bbox'][2] <= upper['bbox'][0]
                   and not re.search(r'[\u3400-\u9fff]', line['text'])
                   and _DISPLAY_ANNOTATION_OPERATOR.search(line['text'])
                   and _math_letters_on_baseline(line, comma) for line in page['lines']):
                return True
    return False


def _native_display_annotation_period(source, offset, page):
    """Verify a terminal math glyph attached to a separate, aligned formula fragment."""
    block = source.get('block_id')
    if block is None or offset != len(source['text'].rstrip()) - 1:
        return False
    terminal = next((char for char in source.get('chars', []) if char['start'] == offset), None)
    if (terminal is None or terminal['text'] != '.' or not terminal['size']
            or not _MATH_PUNCTUATION_FONT.search(terminal.get('font') or '')):
        return False

    width = page['width']
    size = terminal['size']
    left, _, _, _ = source['bbox']
    right = terminal['bbox'][2]
    for line in page['lines']:
        start, _, end, _ = line['bbox']
        if (line.get('block_id') != block or not size * .4 <= left - end <= size * 3
                or right - start > width * .55 or abs((start + right) / 2 - width / 2) > width * .08
                or re.search(r'[\u3400-\u9fff]', line['text'])
                or not _DISPLAY_ANNOTATION_OPERATOR.search(line['text'])):
            continue
        # Equal font and glyph height place the expression and dot on one baseline.
        if _math_letters_on_baseline(line, terminal):
            return True
    return False


def _numbered_hypothesis_period(source, offset, page, equation_number):
    """Identify a terminal glyph in a native, numbered pair of statistical hypotheses."""
    branch = _HYPOTHESIS_BRANCH.fullmatch(source['text'])
    block = source.get('block_id')
    if not branch or branch['index'] != '1' or block is None:
        return False

    def glyphs(line, match, mark, mark_offset):
        chars = {char['start']: char for char in line.get('chars', [])}
        symbol = chars.get(match.start('index') - 1)
        index = chars.get(match.start('index'))
        terminal = chars.get(mark_offset)
        if (symbol and index and terminal and terminal['text'] == mark
                and _MATH_PUNCTUATION_FONT.search(terminal.get('font') or '')
                and index['size'] <= symbol['size'] * .85
                and index['bbox'][1] > symbol['bbox'][1]):
            return terminal
        return None

    terminal = glyphs(source, branch, '.', offset)
    if not terminal:
        return False
    x0, y0, x1, y1 = source['bbox']
    height = y1 - y0
    peers = [line for line in page['lines'] if line.get('block_id') == block]
    for upper in peers:
        other = _HYPOTHESIS_BRANCH.fullmatch(upper['text'])
        left, top, right, bottom = upper['bbox']
        if (not other or other['index'] != '0' or abs(left - x0) > height * .25
                or not height * .75 <= y0 - top <= height * 2 or right <= x0):
            continue
        comma = glyphs(upper, other, ',', len(upper['text'].rstrip()) - 1)
        if comma is None or comma['font'] != terminal['font']:
            continue
        return any(equation_number.fullmatch(line['text'].strip()) and
                   line['bbox'][0] >= max(x1, right, page['width'] * .72) and
                   (top + bottom) / 2 <= (line['bbox'][1] + line['bbox'][3]) / 2 <= (y0 + y1) / 2
                   for line in peers)
    return False


def _display_math_periods(ir):
    """Only proven native display-math terminal dots, never whole paragraphs."""
    pages = {p['page_index']: p for p in ir['layout']['pages']}
    native = {(p['page_index'], line['id']): line for p in pages.values()
              for line in p.get('lines', []) if line.get('id')}
    by_page = {}
    source_offsets = {}
    for node in ir['nodes']:
        if not node['text'] or node['kind'] not in {'Paragraph', 'Equation', 'MathExpression'}:
            continue
        for span in node['provenance']:
            if span.get('kind') != 'source' or (span.get('page_index'), span.get('line_id')) not in native:
                continue
            start, end = span.get('node_text_start', 0), span.get('node_text_end', len(node['text']))
            text = node['text'][start:end]
            if (not text.strip() or len(text.strip().splitlines()) != 1
                    or 'bbox' not in span or span['bbox'][3] <= span['bbox'][1]):
                continue
            offset = text.rfind('.')
            dot = start + offset
            by_page.setdefault(span['page_index'], []).append((span['bbox'], text.strip(), node['id'],
                dot, span.get('line_id', '').rsplit('-l', 1)[0]))
            if offset >= 0:
                source_offsets[node['id'], dot] = (native[span['page_index'], span['line_id']],
                                                    span.get('text_offsets', (0,))[0] + offset)
    relation = re.compile(r'[=≡∼≈≤≥]')
    math_prefix = re.compile(r'^[\U0001d400-\U0001d7ffα-ωΑ-Ω]|^[A-Za-z]\s*[=≡∼≈≤≥]')
    operand = r'(?:[\u3400-\u9fff]{1,12}|[A-Za-zα-ωΑ-Ω\U0001d400-\U0001d7ff]{1,12})'
    infix_expression = re.compile(operand + r'(?:\s*[≡−]\s*' + operand + r')+[.]')
    equation_number = re.compile(r'^[（(]\s*\d{1,3}(?:[.．-]\d{1,3}){0,3}\s*[)）]$')
    math_variable = r'[A-Za-zα-ωΑ-Ω\U0001d400-\U0001d7ff][A-Za-zα-ωΑ-Ω\U0001d400-\U0001d7ff_0-9]*'
    annotation = re.compile(
        math_variable + r'\s*[+−-]\s*' + math_variable + r'\s*[\u3400-\u9fff]{1,16}[.]')
    math_operator = re.compile(r'[∈∉∑∫≡∼≈≤≥=]')
    result = set()
    for page, lines in by_page.items():
        width = pages[page]['width']
        case_braces = tuple(_native_case_braces(pages[page]))
        for box, text, node_id, dot, block in lines:
            if not text.endswith('.'):
                continue
            if _native_math_display_tail_period(*source_offsets[node_id, dot], pages[page], equation_number, relation):
                result.add((node_id, dot))
                continue
            if re.search(r'[。！？!?]|\.(?!\d)', text[:-1]):
                continue
            if _native_display_annotation_period(*source_offsets[node_id, dot], pages[page]):
                result.add((node_id, dot))
                continue
            # Ascents differ across native CJK/math fonts. Require actual
            # vertical intersection, not an expanded neighboring-line window.
            band = [row for row in lines if min(row[0][3], box[3]) > max(row[0][1], box[1])]
            tags = [row for row in band if equation_number.fullmatch(row[1])
                    and row[0][0] >= width * .72 and row[0][0] >= box[2]]
            left = [row for row in band if row[0][2] <= box[0]
                    and box[0] - row[0][2] <= 5 * (box[3] - box[1])]
            branch = any(re.fullmatch(r'[-+−]?\d+(?:\.\d+)?\s*[,;]?', row[1])
                         and any(relation.search(seed[1]) and not re.search(r'[\u3400-\u9fff]', seed[1])
                                 and 0 <= row[0][0] - seed[0][2] <= 2 * (box[3] - box[1])
                                 for seed in band)
                         for row in left)
            left_relation = any(relation.search(row[1]) and row[0][0] <= box[0] for row in band)
            # A piecewise condition needs its numeric branch on the left and
            # an equation relation, not a neighboring column's numbered formula.
            condition = re.fullmatch(r'[\u3400-\u9fff\s]{1,12}[.]', text)
            if condition and _native_math_terminal_glyph(
                    *source_offsets[node_id, dot], pages[page], equation_number, relation):
                result.add((node_id, dot))
                continue
            if _numbered_hypothesis_period(*source_offsets[node_id, dot], pages[page], equation_number):
                result.add((node_id, dot))
                continue
            if tags and condition and branch and left_relation:
                result.add((node_id, dot))
                continue
            if (re.search(r'[\u3400-\u9fff]', text) and box[0] >= width * .25
                    and (_multiline_case_terminal(box, block, lines, width, equation_number, relation)
                         or _split_brace_case_terminal(box, block, lines, width, case_braces, equation_number, relation))):
                result.add((node_id, dot))
                continue
            # A numbered optimization can split the objective and a short
            # variable condition into separate native rows on the same baseline.
            if (annotation.fullmatch(text)
                    and any(row[4] == block for row in tags)
                    and any(row[4] == block and math_operator.search(row[1])
                            and not re.search(r'[\u3400-\u9fff]', row[1]) for row in left)):
                result.add((node_id, dot))
                continue
            # Standalone equivalences / fraction denominators have a short
            # centered expression and a tag from their own native block.
            infix = (infix_expression.fullmatch(text)
                     and box[2] - box[0] <= width * .55
                     and abs((box[0] + box[2]) / 2 - width / 2) <= width * .08)
            if infix and left_relation and any(row[4] == block for row in tags):
                result.add((node_id, dot))
                continue
            # Unnumbered definitions need a same-block pure-math left fragment,
            # a math-leading annotation, and a short centered display band.
            if not math_prefix.search(text) or re.search(r'[，；：;:]', text):
                continue
            for other_box, other_text, _, _, other_block in left:
                x0, x1 = other_box[0], box[2]
                if (block == other_block and relation.search(other_text)
                        and not re.search(r'[\u3400-\u9fff]', other_text)
                        and box[0] - other_box[2] <= 3 * (box[3] - box[1])
                        and x1 - x0 <= width * .55
                        and abs((x0 + x1) / 2 - width / 2) <= width * .08):
                    result.add((node_id, dot))
                    break
    return result


def split_keyword_values(text: str, *, english: bool) -> list[str]:
    separator = _TERM_SPLIT
    # In English semicolon lists, a comma inside a compact expression can
    # belong to the term. Spaced commas still separate mixed lists.
    if english and re.search(r'[;；]', text.strip(' \t;；')):
        separator = _ENGLISH_SEMICOLON_TERM_SPLIT
    return [value.strip() for value in separator.split(text) if value.strip()]


def _keyword_terms(text):
    """Join wrapped continuations then split on keyword delimiters."""
    m = _KEYWORD_MARKER.search(text or '')
    if not m:
        return None
    following = _KEYWORD_MARKER.search(text, m.end())
    content = text[m.end():following.start() if following else len(text)]
    english = bool(_EN_KEYWORD_START.match(m.group(0).lstrip()))
    merged = re.sub(r'[\r\n]+', ' ' if english else '', content)
    return [t for t in (x.strip(' \t。.；;，,、:：') for x in split_keyword_values(merged, english=english)) if t]


def keyword_count_finding(ir, node, language, count, *, offset=0):
    if 3 <= count <= 8:
        return None
    return _finding(ir, 36, node,
                    f'{language}关键词共{count}个，按最新国标要求关键词为3-8个，该范围为质量优化建议，不属于强制校验红线，后续学校模版会做同步更新。',
                    '关键词数量', '请将关键词调整为 3—8 个，并用分号分隔；依据 GB/T 7713.1—2025 附录 A、表 A.1。',
                    offset=offset)


def _english_keyword_block(text):
    label = _KEYWORD_LABEL.search(text or '')
    return bool(_EN_KEYWORD_START.match(label.group(0).lstrip() if label else (text or '')))


def keyword_row_fragments(anchor, candidates, is_boundary):
    """Collect nearby horizontal fragments on the anchor's physical text row."""
    x0, y0, _, y1 = anchor['bbox']
    height = y1 - y0
    peers = []
    for candidate in candidates:
        box = candidate.get('bbox')
        if not box or candidate is anchor or box[0] < x0 or abs(candidate.get('direction', [1, 0])[1]) > .1:
            continue
        overlap = min(y1, box[3]) - max(y0, box[1])
        if overlap >= max(1, min(height, box[3] - box[1]) * .5):
            peers.append(candidate)
    parts = [anchor]
    for peer in sorted(peers, key=lambda row: row['bbox'][0]):
        box = peer['bbox']
        gap = box[0] - parts[-1]['bbox'][2]
        if gap < -.5:
            continue
        if gap > min(60, 4 * min(height, box[3] - box[1])) or is_boundary(peer['text']):
            break
        parts.append(peer)
    return parts


def keyword_row_text(parts):
    text = parts[0]['text'].rstrip()
    for previous, part in zip(parts, parts[1:]):
        tail = part['text'].strip()
        if not tail:
            continue
        no_space = (tail[0] in ',，.;；、:：)]）'
                    or text.endswith(('(', '（', '['))
                    or bool(re.search(r'[\u3400-\u9fff]$', text) and re.match(r'[\u3400-\u9fff]', tail))
                    or (text.endswith('-') and part['bbox'][0] - previous['bbox'][2] < 1))
        text += ('' if no_space or not text else ' ') + tail
    return text


def _keyword_block(ir, node):
    """Include adjacent keyword fragments that the frontend split into nodes."""
    sources = [_source(span) for span in node['provenance'] if _source(span)]
    if not sources:
        return node
    last = max(sources, key=lambda source: (source['page_index'], source['bbox'][1]))
    page, box = last['page_index'], last['bbox']
    peers = []
    for other in ir['nodes']:
        if other['id'] == node['id'] or not other['text'] or not other['provenance']:
            continue
        source = _source(other['provenance'][0])
        if source and source['page_index'] == page and source.get('bbox'):
            peers.append({'text': other['text'], 'bbox': source['bbox'], 'node': other})
    text = node['text']
    anchor = {'text': text, 'bbox': box}
    same_row = keyword_row_fragments(anchor, (peer for peer in peers if peer['node']['kind'] == 'Paragraph'),
                                     lambda value: bool(_KEYWORD_LABEL.search(value) or _EN_KEYWORD_HEADING.fullmatch(value)))
    if len(same_row) > 1:
        text = keyword_row_text(same_row)
        box = max((source['bbox'] for peer in same_row[1:] for span in peer['node']['provenance']
                   if (source := _source(span))), key=lambda value: value[3])
    following = sorted((peer for peer in peers if peer['bbox'][1] >= box[3] - 1),
                       key=lambda peer: (peer['bbox'][1], peer['bbox'][0]))
    markers = list(_KEYWORD_MARKER.finditer(text))
    english = _english_keyword_block(text[markers[-1].start():] if markers else text)
    left_edge = sources[0]['bbox'][0]
    justified_continuation = False
    consumed = set()

    def keyword_boundary(value):
        return bool(_KEYWORD_LABEL.search(value) or _EN_KEYWORD_HEADING.fullmatch(value))

    def keyword_heading_boundary(value):
        return (keyword_boundary(value) or compact(value) in _FRONT_TEXT
                or is_contents_heading(value) or is_conclusion_heading(value))

    for peer in following:
        other = peer['node']
        if other['id'] in consumed:
            continue
        next_box, value = peer['bbox'], peer['text']
        height = box[3] - box[1]
        is_unnumbered_heading = other['kind'] == 'Heading' and not other['attrs'].get('number')
        fragments = [peer]
        if english and is_unnumbered_heading:
            # A justified keyword row can be extracted as separate words that
            # the generic parser classifies as headings. Require both margins
            # to align before treating such a row as keyword continuation.
            fragments = keyword_row_fragments(peer, (item for item in following
                if item['node']['kind'] == 'Heading' and not item['node']['attrs'].get('number')),
                keyword_heading_boundary)
            value = keyword_row_text(fragments)
            next_box = [next_box[0], next_box[1], fragments[-1]['bbox'][2],
                        max(item['bbox'][3] for item in fragments)]
        aligned_wrap = (english and is_unnumbered_heading and abs(next_box[0] - left_edge) <= 2
                        and abs((next_box[3] - next_box[1]) - height) <= height * .2
                        and box[2] - left_edge >= height * 10
                        and (justified_continuation
                             or (len(fragments) > 2 and abs(next_box[2] - box[2]) <= height
                                 and re.search(r'[,;]', value))))
        # A first-line indent can move the label right of the continuation.
        # Require a common right edge and a keyword separator across the wrap.
        unindented_wrap = (english and left_edge - 2 * height <= next_box[0] < left_edge
                           and abs(next_box[2] - box[2]) <= height
                           and (text.rstrip().endswith((';', ',')) or value.lstrip().startswith((';', ','))))
        if ((other['kind'] != 'Paragraph' and not aligned_wrap) or next_box[1] - box[3] > height * 1.5
                or (next_box[0] < left_edge - 2 and not unindented_wrap)
                or keyword_boundary(value) or (aligned_wrap and keyword_heading_boundary(value))
                or re.search(r'[。!?！？:：]', value)
                or (not english and re.search(r'\.\s*$', value))):
            break
        text += '\n' + value
        consumed.update(item['node']['id'] for item in fragments)
        justified_continuation = aligned_wrap
        if unindented_wrap:
            left_edge = next_box[0]
        box = next_box if aligned_wrap else max((_source(span)['bbox'] for span in other['provenance'] if _source(span)),
                                              key=lambda value: value[3])
        if english and re.search(r'\.\s*$', value):
            break
    return {**node, 'text': text}


def _current_contents_pages(ir, visual_rows):
    """Contents evidence from current IR text, including split native entries."""
    pages = {page['page_index']: {'lines': []} for page in ir['layout']['pages']}
    for page, box, text, _ in visual_rows:
        pages[page]['lines'].append({'text': text, 'bbox': box})
    return {page for page, evidence in pages.items() if _contents_page(evidence)}


def _body_start_page(ir):
    """First page after front matter, mirroring core_parts' body boundary."""
    visual_rows = rows(ir)
    contents_pages = _current_contents_pages(ir, visual_rows)
    # A native ToC may split its entry title, leader and number into separate
    # nodes. Its "chapter 1 introduction" entry is not the actual body opening.
    intro_pages = [page for page, _, text, _ in visual_rows if page not in contents_pages
                   and _INTRO.fullmatch(_CHAPTER.sub('', compact(text)))]
    toc_pages = list(contents_pages) + [page for page, _, text, _ in visual_rows
                                      if re.search(r'(?:\.\s*){3,}\s*\d+\s*$', text)]
    # Dotted leaders also occur in figure/table captions and body diagrams.
    # Once the first body introduction is visible, such lines must not push the
    # body boundary forward (R09 consequently skipped whole early chapters).
    if intro_pages:
        first_intro = min(intro_pages)
        toc_pages = [page for page in toc_pages if page < first_intro]
    body_start = max(max(toc_pages, default=-1) + 1, min(intro_pages, default=0))
    if intro_pages or body_start:
        return body_start  # Page index zero is a valid introduction boundary.
    # Some papers have no detectable introduction/ToC heading. Fall back to the
    # last front-matter page so appendix/template mentions are still excluded.
    front_pages = [page for page, _, text, _ in visual_rows if compact(text) in _FRONT_TEXT]
    front_pages += [_node_page_index(node) for node in ir['nodes']
                    if node['kind'] in {'TitlePage', 'Abstract', 'ToC'}]
    front_pages = [page for page in front_pages if page < 10**9]
    return max(front_pages) + 4 if front_pages else 0


def chapter_labels(ir):
    """Body chapter opening labels with the visual rows that precede them on the page.

    A label is a whole visual row such as 第4 章 or 第4 章 系统设计 that is typeset as a
    heading. Pages holding three or more labels are 目录/章节安排 lists, dot-leader rows
    are 目录 entries, and rows above the top margin are running headers; all are skipped
    before any geometry is judged.
    """
    body_start = _body_start_page(ir)
    page_height = {page['page_index']: page.get('height', 0) for page in ir['layout']['pages']}
    gutters = _column_gutters(ir)
    visual = list(rows(ir, retain_top_body=True, column_gutters=gutters))
    contents_pages = _current_contents_pages(ir, visual)
    directions = {line['id']: line.get('direction', [1, 0])
                  for page in ir['layout']['pages'] for line in page.get('lines', [])}
    native_sizes = {(page['page_index'], tuple(line['bbox']), compact(line['text'])): line['font_size']
                    for page in ir['layout']['pages'] for line in page.get('lines', [])
                    if line.get('font_size') and line.get('bbox') and line.get('text')}

    def horizontal(node, box):
        # A rotated table cell's bounding-box height is its text length, not a
        # heading font size. Use the source baseline before judging its height.
        for span in node['provenance']:
            source = _source(span)
            if source and source['bbox'][1] <= box[3] and source['bbox'][3] >= box[1]:
                if abs(directions.get(source.get('line_id'), [1, 0])[1]) > .1:
                    return False
        return True

    prose = sorted(box[3] - box[1] for _, box, text, _ in visual
                   if len(compact(text)) >= 15 and 0 < box[3] - box[1] < 40)
    body = prose[len(prose) // 2] if prose else 0
    body_fonts = [size for page, box, text, node in visual
                  if node['kind'] == 'Paragraph' and len(compact(text)) >= 15
                  and box[1] >= page_height.get(page, 0) * _TOP_MARGIN
                  and 0 < box[3] - box[1] < 40
                  and (size := native_sizes.get((page, tuple(box), compact(text))))]
    body_font = median(body_fonts) if body_fonts else 0

    def prominent(page, box, text, node):
        # Native font sizes remain comparable when CJK and Latin font metrics
        # give otherwise similarly typeset rows different ink heights.
        if (node['kind'] == 'Heading' and body_font
                and (font := native_sizes.get((page, tuple(box), compact(text))))):
            return font >= body_font * _HEADING_SCALE
        return bool(body and box[3] - box[1] >= body * _HEADING_SCALE)

    # The retained top band can contain both real carry-over prose and headers.
    # Use native font size for exact rows: CJK font boxes can be as tall as body text.
    header_candidates = {}
    for page, box, text, node in visual:
        height = page_height.get(page, 0)
        key = compact(text)
        font = native_sizes.get((page, tuple(box), key)) if body_font else None
        small = 0 < font < body_font * .9 if font is not None else 0 < box[3] - box[1] < body * .9
        if (not height or box[1] >= height * _TOP_MARGIN or not small
                or node['kind'] in {'TableCell', 'Caption'} or not horizontal(node, box)):
            continue
        header_candidates.setdefault(key, []).append((page, box, node, font))
    running_headers = set()
    for candidates in header_candidates.values():
        for page, box, node, font in candidates:
            peer_pages = {other_page for other_page, other_box, _, other_font in candidates
                          if abs(other_box[1] / page_height[other_page]
                                 - box[1] / page_height[page]) <= .003
                          and abs((other_box[3] - other_box[1])
                                  - (box[3] - box[1])) <= 1.5
                          and (font is None or (other_font is not None and abs(other_font - font) <= .5
                                               and abs(other_box[0] - box[0]) <= 2))}
            if len(peer_pages) >= 2:
                running_headers.add((page, node['id'], tuple(box)))
    # Some templates use body-size running text. Size alone cannot distinguish
    # that furniture from genuine carry-over prose: require two separated,
    # recurring fields, one matching a prominent chapter title in the live IR.
    prominent_titles = {compact(text) for page, box, text, node in visual
                        if node['kind'] == 'Heading' and prominent(page, box, text, node)
                        and (_CHAPTER_LABEL.fullmatch(text.strip())
                             or _NUMBERED_CHAPTER_LABEL.fullmatch(text.strip()))
                        and not _LEADER_LINE.search(text)}
    page_top = {}
    for page, box, _, _ in visual:
        page_top[page] = min(page_top.get(page, box[1]), box[1])
    full_size = {}
    joined_padded_headers = set()
    for page, box, text, node in visual:
        height = page_height.get(page, 0)
        key = compact(text)
        font = native_sizes.get((page, tuple(box), key))
        margin_field = box[1] < height * _TOP_MARGIN and 0 < box[3] - box[1] <= body * 1.05
        # Large page padding can move both fields below the usual top-margin
        # band. Look for the named fields only in the first native text band.
        padded = body_font and font and 0 < font <= body_font * 1.05 and box[1] - page_top[page] <= 3
        padded_field = padded and (_INSTITUTION_THESIS_LABEL.fullmatch(key) or _CHAPTER_LABEL.fullmatch(key))
        # A PDF can encode both fields in one small native row. A recognized
        # institution prefix and an actual chapter title establish its identity.
        institution = _INSTITUTION_THESIS_LABEL.match(key)
        joined_padded = (padded and font < body_font * .9 and institution
                         and key[institution.end():] in prominent_titles)
        if (height and (margin_field or padded_field or joined_padded)
                and node['kind'] not in {'TableCell', 'Caption'}
                and len(key) <= 60
                and not re.search(r'[，。；：！？,;:!?]|[.]\s*$', text)
                and horizontal(node, box)):
            full_size.setdefault(key, []).append((page, box, node))
            if joined_padded:
                joined_padded_headers.add((page, node['id'], tuple(box)))
    corroborated = {}
    widths = {page['page_index']: page['width'] for page in ir['layout']['pages']}
    for text, candidates in full_size.items():
        for page, box, node in candidates:
            peers = {p for p, b, _ in candidates
                     if abs(b[1] / page_height[p] - box[1] / page_height[page]) <= .003
                     and abs((b[3] - b[1]) - (box[3] - box[1])) <= 1.5
                     and abs(b[0] / widths[p] - box[0] / widths[page]) <= .01
                     and abs(b[2] / widths[p] - box[2] / widths[page]) <= .01}
            if len(peers) >= 2:
                corroborated.setdefault(page, []).append((box, text, node))
                row = (page, node['id'], tuple(box))
                if row in joined_padded_headers:
                    running_headers.add(row)
    for page, candidates in corroborated.items():
        margin = page_height[page] * _TOP_MARGIN
        for box, text, node in candidates:
            chapter_label = _CHAPTER_LABEL.fullmatch(text)
            if not chapter_label and text not in prominent_titles:
                continue
            for other_box, other_text, other_node in candidates:
                thesis_pair = chapter_label and _INSTITUTION_THESIS_LABEL.fullmatch(other_text)
                if not thesis_pair and (text not in prominent_titles or max(box[1], other_box[1]) >= margin):
                    continue
                separated = max(other_box[0] - box[2], box[0] - other_box[2])
                minimum_gap = max(widths[page] * .06, body * 3) if thesis_pair else max(widths[page] * .10, body * 4)
                if (separated >= minimum_gap
                        and abs(other_box[1] - box[1]) <= (3 if thesis_pair else 2)
                        and abs(other_box[3] - box[3]) <= 2):
                    running_headers.add((page, node['id'], tuple(box)))
                    running_headers.add((page, other_node['id'], tuple(other_box)))
            # Native row joining can concatenate the two fields when a chapter
            # title is long. Recover that case only if the prefix also recurs
            # independently at the same physical header position and size.
        for box, text, node in candidates:
            if box[1] >= margin:
                continue
            for title in prominent_titles:
                if not text.endswith(title) or text == title:
                    continue
                prefix = text[:-len(title)]
                if any(other_text == prefix and other_page != page
                       and abs(other_box[0] / widths[other_page] - box[0] / widths[page]) <= .01
                       and abs(other_box[1] / page_height[other_page] - box[1] / page_height[page]) <= .003
                       and abs((other_box[3] - other_box[1]) - (box[3] - box[1])) <= 1.5
                       for other_page, others in corroborated.items()
                       for other_box, other_text, _ in others):
                    running_headers.add((page, node['id'], tuple(box)))
    profile = ir.get('metadata', {}).get('document_admission', {}).get('structure', {}).get('profile')
    native_headings = [(source['page_index'], source['bbox'])
                       for node in ir['nodes'] if node['kind'] == 'Heading'
                       for span in node['provenance'] if (source := _source(span))]

    widths = {page['page_index']: page['width'] for page in ir['layout']['pages']}

    def centered(page, box):
        width = widths[page]
        centers = (width * .25, width * .75) if page in gutters else (width / 2,)
        return min(abs((box[0] + box[2]) / 2 - center) for center in centers) <= width * .07

    # Recover split numbered article headings that remain Paragraph nodes.
    # Strong Introduction/Conclusion anchors supply the native first-level style;
    # this fallback never broadens either thesis profile or unnumbered artwork.
    article_sizes = [box[3] - box[1] for page, box, text, _ in visual
                     if profile == 'research-article' and page not in contents_pages
                     and _NUMBERED_CHAPTER_LABEL.fullmatch(text.strip())
                     and (_INTRO.fullmatch(_CHAPTER.sub('', compact(text)))
                          or is_conclusion_heading(text))
                     and body and box[3] - box[1] >= body * 1.15 and centered(page, box)]

    def article_heading(page, box):
        return (centered(page, box)
                and any(abs((box[3] - box[1]) / size - 1) <= .06 for size in article_sizes))

    def numbered_heading(page, box, text):
        # Numeric first-level headings need native heading typography. Neither
        # subsection numbers (2.1) nor body-size numbered prose qualify.
        return (_NUMBERED_CHAPTER_LABEL.fullmatch(text.strip())
                and (text.strip().lower().startswith('chapter') or profile == 'research-article')
                and not re.search(r'[=<>≤≥←→{}\[\];]', text)
                and re.search(r'[A-Za-z]{3,}|[\u3400-\u9fff]{2,}', text)
                and body and box[3] - box[1] >= body * 1.15
                and (any(p == page and abs(b[1] - box[1]) <= 3
                         and box[0] <= b[0] and b[2] <= box[2] + 2
                         for p, b in native_headings) or article_heading(page, box)))

    by_page = {}
    for page, box, text, node in visual:
        by_page.setdefault(page, []).append((box, text, node))
    wrapped_title_lines = {}
    for layout_page in ir['layout']['pages']:
        page = layout_page['page_index']
        width, height = widths[page], page_height[page]
        first_band = [(row['bbox'], row['text']) for row in layout_page.get('lines', [])
                      if row['bbox'][1] < height * _RUNNING_HEADER_MARGIN]
        def institution_label(text):
            label = unicodedata.normalize('NFKC', text)
            # A professional degree acronym can appear between the school
            # name and the degree-paper label in the running header.
            label = re.sub(r'[A-Z]{2,8}(?=\s*学位论文)', '', label)
            return _INSTITUTION_THESIS_LABEL.search(compact(label))

        thesis_labels = [row for row in first_band if institution_label(row[1])]
        for label_box, label in thesis_labels:
            for title_box, title in first_band:
                if (len(compact(title)) < 5 or re.search(r'[。！？]|[.!?]$', title)
                        or abs(label_box[1] - title_box[1]) > 3 or title_box[0] <= label_box[2]):
                    continue
                for box, text, node in by_page.get(page, []):
                    text = compact(text)
                    if (re.fullmatch(r'[\u3400-\u9fff]{1,2}', text)
                            and 0 < box[1] - title_box[3] <= title_box[3] - title_box[1]
                            and box[1] < height * _TOP_MARGIN and centered(page, box)
                            and abs((box[3] - box[1]) - (title_box[3] - title_box[1])) <= 2):
                        signature = (compact(label), compact(title), text, round(box[0] / width, 2),
                                     round(box[1] / height, 2))
                        wrapped_title_lines.setdefault(signature, []).append((page, node['id'], tuple(box)))
    running_headers.update(row for group in wrapped_title_lines.values() if len({row[0] for row in group}) >= 2
                           for row in group)

    found = []
    for page, items in sorted(by_page.items()):
        if page < body_start or page in contents_pages:
            continue
        margin = page_height.get(page, 0) * _TOP_MARGIN
        items.sort(key=lambda row: (row[0][1], row[0][0]))
        labels = [row for row in items
                  if (_CHAPTER_LABEL.match(row[1].strip()) or numbered_heading(page, row[0], row[1]))
                  and not _LEADER_LINE.search(row[1])
                  and row[2]['kind'] not in {'TableCell', 'Caption'}
                  and horizontal(row[2], row[0])
                  and row[0][3] > margin
                  and (page, row[2]['id'], tuple(row[0])) not in running_headers
                  and (not body or prominent(page, *row) or numbered_heading(page, row[0], row[1]))]
        if len(labels) >= 3 and all(_CHAPTER_LABEL.match(row[1].strip()) for row in labels):
            continue
        for box, text, node in labels:
            if node['kind'] != 'Heading' and numbered_heading(page, box, text):
                source = next((_source(span) for span in node['provenance']
                               if _source(span) and _source(span)['page_index'] == page
                               and abs(_source(span)['bbox'][1] - box[1]) <= 3), None)
                if source:
                    node = {**node, 'text': text, 'provenance': [{**source, 'bbox': box,
                            'node_text_start': 0, 'node_text_end': len(text)}]}
            # Same-baseline heading fragments end at this row's own baseline; only
            # text whose bottom stays above the label is prior content.
            header_margin = page_height.get(page, 0) * _RUNNING_HEADER_MARGIN
            prior = [row for row in items
                     if (_reading_position(page, row[0], gutters)[:2] < _reading_position(page, box, gutters)[:2]
                         or (_reading_position(page, row[0], gutters)[:2] == _reading_position(page, box, gutters)[:2]
                             and row[0][3] <= box[1] + 2))
                     and row[0][1] >= header_margin
                     and (page, row[2]['id'], tuple(row[0])) not in running_headers]
            found.append((page, box, text, node, prior))
    return found


def _abstract_nodes(ir):
    """Front-matter abstract prose, including split headings and both languages."""
    body_start = _body_start_page(ir)
    gutters = _column_gutters(ir)
    position = lambda page, box: _reading_position(page, box, gutters)

    def boundary_position(page, box):
        gutter = gutters.get(page)
        if gutter and box[0] < gutter[0] < box[2]:
            return page, 2, box[1]  # A full-width ending closes both columns.
        return position(page, box)

    def within(source, start, end):
        page, box = source['page_index'], source['bbox']
        return (start <= position(page, box) < end
                and not (page == end[0] and end[1] == 2 and box[1] >= end[2]))

    visual = rows(ir, column_gutters=gutters)
    contents_pages = _current_contents_pages(ir, visual)
    introductions = [boundary_position(page, box) for page, box, text, _ in visual
                     if page not in contents_pages and _INTRO.fullmatch(_CHAPTER.sub('', compact(text)))]
    body_boundary = min(introductions, default=(body_start, 0, 0) if body_start else (10**9, 0, 0))
    starts = sorted(position(page, box) for page, box, text, _ in visual
                    if compact(text) in _ABSTRACT_HEADING and page not in contents_pages
                    and position(page, box) < body_boundary)
    recovered = current_abstract_sections(ir).get('英文摘要', {})
    image_range = None
    if recovered.get('image_heading_bbox'):
        image_range = (position(recovered['page_number'] - 1, recovered['first_prose_bbox']),
                       boundary_position(recovered['keyword_page_number'] - 1, recovered['keyword_bbox']))
    if starts or image_range:
        # Abstract/body boundaries may share a page in different columns.
        # Keywords and publisher metadata end prose at their actual source row.
        shared_page = any(start[0] == body_boundary[0] for start in starts)
        article = ir.get('metadata', {}).get('document_admission', {}).get('structure', {}).get('profile') == 'research-article'
        endings = [boundary_position(page, box) if shared_page or article else (page + 1, 0, 0)
                   for page, box, text, _ in visual if _ABSTRACT_KEYWORDS.match(text.strip())]
        endings += [boundary_position(page, box) for page, box, text, _ in visual
                    if compact(text).rstrip(':：') in _ABSTRACT_END_HEADING]
        endings += starts + [body_boundary]
        if image_range:
            endings.append(image_range[0])
        ranges = [(start, min((end for end in endings if end > start), default=(10**9, 0, 0)))
                  for start in starts]
        if image_range:
            ranges.append(image_range)
        found = []
        for node in ir['nodes']:
            if not node['text'] or node['kind'] not in {'Paragraph', 'Abstract'}:
                continue
            selected = [span for span in node['provenance'] if (source := _source(span))
                        and source['page_index'] not in contents_pages
                        and any(within(source, start, end) for start, end in ranges)]
            if not selected or _ABSTRACT_KEYWORDS.match(node['text'].strip()):
                continue
            if len(selected) == len(node['provenance']):
                found.append(node)
            else:
                # Selected spans can be disjoint in an interleaved two-column
                # paragraph. Do not restore excluded text between min/max offsets.
                fragments, spans, offset = [], [], 0
                for span in selected:
                    text = node['text'][span.get('node_text_start', 0):span.get('node_text_end', len(node['text']))]
                    fragments.append(text)
                    spans.append({**span, 'node_text_start': offset, 'node_text_end': offset + len(text)})
                    offset += len(text) + 1
                found.append({**node, 'text': '\n'.join(fragments), 'provenance': spans})
        return found
    # Retain typed abstract evidence when its source heading is unavailable.
    pages = {page for page, _, text, _ in visual if compact(text) in _ABSTRACT_HEADING}
    pages |= {_node_page_index(node) for node in ir['nodes'] if node['kind'] == 'Abstract'}
    pages = {page for page in pages if page < 10**9 and page not in contents_pages
             and (not body_start or page < body_start)}
    by_id = {node['id']: node for node in ir['nodes']}
    pending = [node['id'] for node in ir['nodes'] if node['kind'] == 'Abstract']
    abstract_ids = set()
    while pending:
        nid = pending.pop()
        if nid not in abstract_ids:
            abstract_ids.add(nid)
            pending.extend(by_id[nid]['children'])
    return [node for node in ir['nodes'] if node['text'] and node['kind'] in {'Paragraph', 'Abstract'}
            and not _KEYWORD_LABEL.match(node['text'])
            and (node['id'] in abstract_ids or any((_source(span) or {}).get('page_index') in pages for span in node['provenance']))
            and _node_page_index(node) not in contents_pages
            and (not body_start or _node_page_index(node) < body_start)
            # A contents page repeats "摘要" as an entry; its dot leaders are not abstract prose.
            and not re.search(r'(?:\.\s*){5,}', node['text'])]


def _technical_bracket(text, start, end):
    """Exclude explicit numeric intervals and W[1]-hard complexity notation."""
    after = re.sub(r'\s+', '', text[end:end+12])
    if re.match(r'[-–—]?(?:困难|hard|complete|完备)', after, re.I):
        return True
    if not re.search(r'[,，]', text[start:end]):
        return False
    before = text[max(0, start-24):start]
    return bool(
        before.rstrip().endswith(('∈', '∉', '∊'))
        or re.match(r'(?:区间|范围|interval|range)', after, re.I)
        or re.search(r'(?:区间|范围|\binterval|\brange)\s*$', before, re.I)
        or (
            re.fullmatch(r'\s*\d{1,3}\s*[,，]\s*\d{1,3}\s*', text[start+1:end-1])
            and re.search(r'(?:归\s*一\s*化\s*[到至为]|\bnormali[sz](?:e[ds]?|ing)\s+to)\s*$', before, re.I)
        )
    )


def _valid_reference_type(marker):
    code, medium = marker.groups()
    return code.upper() in _CODES and (not medium or medium.upper() in _MEDIA)


def _reference_type_markers(text):
    markers = list(_TYPE.finditer(text))
    # Bibliography entry text separates source lines with a newline. Rejoin only a
    # single wrap inside a bracketed marker that resolves to recognized codes.
    for wrapped in _WRAPPED_TYPE.finditer(text):
        marker = _TYPE.fullmatch(''.join(line.strip() for line in wrapped[0].splitlines()))
        if marker and _valid_reference_type(marker):
            markers.append(marker)
    return markers


def detect_ir(ir, selected_rules=RULES):
    results = {str(rule): {'status': 'completed', 'findings': []} for rule in selected_rules}
    anchor = next((n for n in ir['nodes'] if n['text'] and n['provenance']), None)
    if 34 in selected_rules and anchor:
        # Scanned back forms cannot hide readable core chapters. Declarations
        # can be placed at the back, so their absence still requires all pages.
        coverage = ir['coverage']['pages']
        complete = coverage['status'] == 'complete'
        core_complete = coverage.get('core_sections_status') == 'complete'
        abstracts = current_abstract_sections(ir)
        parts = core_parts(ir, abstracts=abstracts)
        profile = ir.get('metadata', {}).get('document_admission', {}).get('structure', {}).get('profile', 'chinese-thesis')
        checked = [part for part, present in parts.items() if present is True or complete
                   or (core_complete and part not in {'原创性声明', '使用授权说明', '学术论文和科研成果目录'})]
        results['34']['checked_parts'] = checked
        results['34']['findings'] = [_finding(ir, 34, anchor,
            f'{section_display_name(part, profile)}不完整：' + '；'.join(abstracts[part]['issues']) + '。'
            if abstracts.get(part, {}).get('status') == 'incomplete'
            else f'缺少{section_display_name(part, profile)}：未在论文正文中识别到该章节。', part,
            f'请补齐或核对{part}；依据学校学位论文模板规范。' if part == '学术论文和科研成果目录'
            else f'请补齐或核对{section_display_name(part, profile)}；依据 GB/T 7713.1—2025 附录 A、表 A.1。')
            for part, present in parts.items() if present is False and part in checked]
    if 35 in selected_rules:
        pages = {page['page_index']: page for page in ir['layout']['pages']}
        math_periods = _display_math_periods(ir)
        contents_leaders = _contents_leader_positions(pages)
        for node in prose_nodes(ir):
            if not punctuation_prose(node, pages):
                continue
            text = node['text']
            literals = punctuation_literals(text)
            leader_offsets = _contents_node_leaders(node, contents_leaders)
            matches = [(match, False) for match in _PUNCT.finditer(text)]
            matches.extend((match, False) for match in _ZH_PERIOD.finditer(text))
            if english_prose(text):
                matches.extend((match, True) for match in _EN_PUNCT.finditer(text))
            for match, english in matches:
                if match.group(1) == '.' and (
                        match.start(1) in leader_offsets or (node['id'], match.start(1)) in math_periods):
                    continue
                # A standalone label (e.g. Q： or a model name) is data, not an English clause.
                if english and match.group(1) == '：' and re.fullmatch(r'\s*[A-Za-z][\w-]*', text[:match.start(1)]):
                    continue
                if re.search(r'(?:字符|符号|终止符|分隔符|标点|运算符)\s*$', text[:match.start(1)]):
                    continue
                if any(start <= match.start(1) < end for start, end in literals):
                    continue
                mark = match.group(1)
                replacements = dict(zip('，；：！？。', ',;:!?.')) if english else dict(zip(',;:!?.', '，；：！？。'))
                replacement = replacements[mark]
                name = dict(zip(',;:!?.', ['逗号', '分号', '冒号', '感叹号', '问号', '句号']))[replacement if english else mark]
                source_language, target_language = ('中文', '英文') if english else ('英文', '中文')
                context = text[max(0, match.start(1)-8):match.end(1)+8].replace('\n', '')
                results['35']['findings'].append(_finding(ir, 35, node,
                    f'“{context}”中误用了{source_language}{name}“{mark}”，应使用{target_language}{name}“{replacement}”。',
                    mark, f'将此处{source_language}{name}“{mark}”改为{target_language}{name}“{replacement}”。', offset=match.start(1)))
    if 31 in selected_rules:
        entries = [(node, _reference_type_markers(node['text'])) for node in ir['nodes']
                   if node['kind'] == 'BibliographyEntry' and node['text']]
        alternatives = sum(bool(re.search(r'\((?:19|20)\d{2}[a-z]?\)|\b(?:vol\.|pp\.|no\.)|[\"“].+[\"”]', node['text'], re.I))
                           for node, _ in entries)
        typed = sum(bool(markers) for _, markers in entries)
        alternate_style = bool(entries) and alternatives/len(entries) >= .6 and typed/len(entries) < .3
        for node, markers in entries:
            text = node['text']
            if re.search(r'[\x00\ufffd\ud800-\udfff]', text):
                continue
            reason = None
            if not markers and not alternate_style and not re.search(r'[\[［](?:硕士|博士|学位).{0,4}论文[\]］]', text) and _YEAR.search(re.sub(r'https?://\S+', '', text)) and len(compact(text)) >= 25:
                reason = '缺少完整的方括号文献类型标记'
            elif markers and not any(_valid_reference_type(marker) for marker in markers):
                reason = '按最新参考文献标准GB/T 7714-2025，文献类型或载体标记不在国标代码表中'
            if reason:
                results['31']['findings'].append(_finding(ir, 31, node, reason, '文献类型标记',
                    '可按最新国家标准根据实际著录资源核对并补齐类型标记，所有参考文献标准统一用GB/T 7714-2025或GB/T 7714-2015，该检测项为质量优化建议，不属于强制校验红线，后续学校模版会做同步更新'))
    if 36 in selected_rules:
        body_start = _body_start_page(ir)
        keyword_blocks = 0
        for node in ir['nodes']:
            if not (_KEYWORD_LABEL.search(node.get('text') or '') or _EN_KEYWORD_HEADING.fullmatch(node.get('text') or '')):
                continue
            if body_start and _node_page_index(node) >= body_start:
                continue
            node = _keyword_block(ir, node)
            markers = list(_KEYWORD_MARKER.finditer(node['text']))
            for marker in markers or [None]:
                keyword_blocks += 1
                offset = marker.start() if marker else 0
                terms = _keyword_terms(node['text'][offset:]) or []
                language = '英文' if _english_keyword_block(node['text'][offset:]) else '中文'
                start = offset + len(node['text'][offset:]) - len(node['text'][offset:].lstrip())
                if finding := keyword_count_finding(ir, node, language, len(terms), offset=start):
                    results['36']['findings'].append(finding)
        if not keyword_blocks:
            results['36'].update(status='unsupported', reason='未能检测：未可靠识别摘要中的关键词，无法检查关键词数量。')
    if 37 in selected_rules:
        for node in _abstract_nodes(ir):
            text = node['text']
            for label, pattern in _OBJECT_NUMBERS:
                for match in pattern.finditer(text):
                    if label == '参考文献' and _technical_bracket(text, match.start(), match.end()):
                        continue
                    context = text[max(0, match.start()-6):match.end()+6].replace('\n', '')
                    results['37']['findings'].append(_finding(ir, 37, node,
                        f'摘要中出现了{label}编号“{match.group()}”（“…{context}…”）；摘要应独立成文，不引用图表、公式或参考文献编号。',
                        match.group(),
                        f'请删除摘要中的{label}编号“{match.group()}”，改用文字概括相应内容。',
                        offset=match.start()))
    if 38 in selected_rules:
        visible = rows(ir)
        shared_contents = {status['shared_contents_heading']['page_number'] - 1: status['shared_contents_heading']
                           for status in current_abstract_sections(ir, visible).values()
                           if status.get('shared_contents_heading')}
        for page, box, text, node in visible:
            heading = shared_contents.get(page)
            if heading and heading['bbox'] == box and is_contents_heading(text):
                label = text.strip()
                source = {'kind': 'source', 'page_index': page, 'bbox': box}
                located = {**node, 'text': text, 'provenance': [source]}
                results['38']['findings'].append(_finding(ir, 38, located,
                    f'{label}未从新页开始：目录标题上方仍有摘要内容。', label,
                    f'请在“{label}”前插入分页符，使目录从新页页首开始。'))
                del shared_contents[page]
        for page, box, text, node, prior in chapter_labels(ir):
            if not prior:
                continue
            label = compact(text)
            results['38']['findings'].append(_finding(ir, 38, node,
                f'{label}未从新页开始：该章标题上方仍有上一章内容。', label,
                f'请在“{label}”前插入分页符，使该章标题从新页页首开始。'))
    if ir['coverage']['pages']['status'] != 'complete':
        for result in results.values(): result['reason'] = '仅检查可读取文字；未将扫描或不可读内容判为缺失。'
    return results
