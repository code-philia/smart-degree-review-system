"""Local, PDF-only detectors for mutation rules 6, 18, 22, 24 and 28.

The detector never receives a mother PDF or mutation plan. PyMuPDF is used only
for text and geometry extraction; it does not modify or rasterize the input.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from unicodedata import normalize

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paper_compiler.structure import is_bibliography_heading, is_contents_heading, unnumbered_section_title

RULES = (6, 18, 22, 24, 28)
TITLES = {6: '摘要连续内容重复', 18: '公式引用目标不存在', 22: '文献引用目标不存在',
          24: '参考文献未被全文引用', 28: '目录页码与正文不一致'}
_BRACKET_TRANSLATION = str.maketrans('［］', '[]')
_CITATION = re.compile(r'[\[［](\d+(?:(?:\s*[-–—－,，、;；]\s*|\s+)\d+)*)[\]］]')
_VECTOR_COMPONENTS = re.compile(r'\d+(?:\s*[,，]\s*\d+)+')
_HIDDEN_LAYER_CONFIGURATION = re.compile(
    r'(?:隐藏层|隐含层|隐层)\s*(?:(?:神经元|节点)(?:数(?:目|量)?|个数)?|宽度|尺寸|结构|维度)?'
    r'\s*(?:(?:统一|分别)\s*)?(?:设(?:置|定)?为|取为|为|[:：=])\s*$')
_TRANSPOSE = re.compile(r'\s*(?P<symbol>\^?T(?!\w)|ᵀ|⊤)')
_ARRAY_DECLARATOR = r'[*&\s]*[A-Za-z_]\w*(?:\s*\[\s*\d+\s*\])+'
_ARRAY_DECLARATION = re.compile(
    r'\b(?:(?:const|volatile|static|signed|unsigned)\s+)*'
    r'(?:char|short|int|long|float|double|byte|bool|size_t|u?int(?:8|16|32|64)_t)\s+'
    + _ARRAY_DECLARATOR + r'(?:\s*,\s*' + _ARRAY_DECLARATOR + r')*(?=\s*(?:[,;)=]|$))')
_TENSOR_SHAPE = re.compile(
    r'(?:张量|矩阵|向量|数组|权重|偏置|\b(?:tensors?|matri(?:x|ces)|vectors?|arrays?|weights?|bias(?:es)?))'
    r'\s*(?:为|是|记为|表示为)?\s*[A-Za-z\u0370-\u03ff\U0001d400-\U0001d7cb](?:_?\d{1,3})?'
    r'(?:\s*\[\s*\d+\s*\])+', re.I)
_MILLER_PLANE = re.compile(r'[（(]\s*(?P<indices>(?:\d[\u0304\u0305]?\s*){3})[)）]\s*$')
_MILLER_DIRECTION_CONTEXT = re.compile(
    r'^\s*(?:滑移方向|滑移路径|晶向|方向|路径|(?:slip\s+)?(?:directions?|paths?)\b)', re.I)
_DIMENSION_ROW = re.compile(r'^\s*\[\s*\d+(?:\s*[,，]\s*\d+)*\s*\]\s*$')
_STORED_VARIABLE = re.compile(r'^[A-Za-z_]\w{0,12}\s*[(（](?:HBM|DRAM|SRAM|BRAM|DDR\d?|memory)[)）]$', re.I)
# A bare 式 can introduce an equation, but 方式/模式/形式/范式： often introduce numbered lists.
# An English marker must not be the suffix of a formula variable such as nreq.
_FORMULA_REFERENCE = re.compile(
    r'(?:公式[\s:：]*|(?<![公方模形范样类])式\s*|(?<![A-Za-z0-9_])(?:equation|eq\.?)[\s:：]*)'
    r'[（(]\s*(\d+(?:\s*[.．–—－−-]\s*\d+)*[a-z]?)\s*[)）]', re.I)
# Bare English references require chapter numbering; EQ1 and equation 4x are also code/data.
_BARE_EN_FORMULA_REFERENCE = re.compile(r'\b(?:equations?|eqs?\.?)[\s:：]*(\d+(?:\s*[.．–—－−-]\s*\d+)+[a-z]?)(?!\w|[.．–—－−-]\s*\d|[–—－−-]\s*$)', re.I)
_DISPLAY_FORMULA_NUMBER = r'\d+(?:\s*[.．–—－−-]\s*\d+)*[a-z\U0001d400-\U0001d6a5]?'
_DISPLAY_FORMULA_TAIL = re.compile(rf'[（(]\s*({_DISPLAY_FORMULA_NUMBER})\s*[)）]\s*$', re.I)
_DISPLAY_INTRODUCTION = re.compile(rf'(?:记作|写作|表示为|表达为|写为|定义为)\s*[（(]\s*'
                                   rf'(?P<tag>{_DISPLAY_FORMULA_NUMBER})\s*[)）]\s*[:：]\s*$')
_PREFIXED_FORMULA_TAG = re.compile(rf'[（(]\s*(?:公式|式)\s*({_DISPLAY_FORMULA_NUMBER})\s*[)）]', re.I)
_FORMULA_NUMBER_SEPARATOR = re.compile(r'[.．–—－−-]')
_MODEL_FORMULA_PREFIX = re.compile(r'\bmodel\s+(\d+)\s*[,，:：]\s*$', re.I)
_FORMULA_VARIABLE = r'A-Za-z\u0370-\u03ff\U0001d400-\U0001d7ff'
_FORMULA_LEFT_HAND_SIDE = re.compile(
    rf'^[{_FORMULA_VARIABLE}][{_FORMULA_VARIABLE}\d_\u0300-\u036f]*'
    r'\s*(?:\([^()]{0,30}\)\s*)?[=≈≡]')
_FORMULA_DERIVATIVE_LEFT_HAND_SIDE = re.compile(
    rf'^(?:\([^()]{{1,20}}\)\s*)?∂[{_FORMULA_VARIABLE}\d]+\s*(?:\([^()]{{1,30}}\))?\s*/\s*'
    rf'∂[{_FORMULA_VARIABLE}\d]+\s*[=≈≡]')
_FORMULA_MATH_SYNTAX = re.compile(
    r'[\u0300-\u036f∑∫√−×÷\U0001d400-\U0001d7ff]|(?:\b\d+|\))\s*[+*/-]\s*(?:\w|\()'
    r'|(?:\b[A-Za-z][₀-₉]*|[\d)\u0370-\u03ff])\s*[·⋅]\s*(?:[A-Za-z](?![A-Za-z])|[\d(\u0370-\u03ff])')
_FORMULA_RATIO = re.compile(rf'[{_FORMULA_VARIABLE}\d)]\s*/\s*[{_FORMULA_VARIABLE}\d(]')
_FORMULA_PROSE = re.compile(r'[\u3400-\u9fff]|[A-Za-z]{3,}(?:\s+[A-Za-z]{3,}){2}')
_LABELLED_ARITHMETIC = re.compile(
    r'[\u3400-\u9fff][\u3400-\u9fffA-Za-z0-9_ ]{0,31}\s*[=≈]\s*'
    r'(?P<calculation>[0-9.\s()%+*/×÷^=≈−-]+)')
_ARITHMETIC_OPERATION = re.compile(r'[\d)%]\s*(?:[+*/×÷^]|\s[-−]\s)\s*[\d(]')
_FORMULA_RELATION = '=≈≡'
_FORMULA_LABEL_SPACES = '\u2000\u2001\u2002\u2003'
_FORMULA_WRAP_OPERATORS = '+−-×*/⋅·'
_FORMULA_TERM_START = re.compile(rf'^[{_FORMULA_VARIABLE}\d(]')
_FORMULA_SOURCE_CITATION = r'[\[［][0-9,，\s–—－-]+[\]］]'
_FORMULA_SOURCE_PAGE = re.compile(
    rf'(?:所(?:引用|引)(?:文献|版本)|(?:参考)?文献\s*{_FORMULA_SOURCE_CITATION}|'
    rf'{_FORMULA_SOURCE_CITATION}\s*的\s*(?:(?:19|20)\d{{2}}\s*年\s*)?'
    r'(?:作者稿|手稿|预印本|论文|文献))\s*'
    r'第\s*\d{1,5}(?:\s*(?:[-–—－−]|至|到)\s*\d{1,5})?\s*页\s*[，,:：]?\s*$')
_TOC_ENTRY = re.compile(r'^\s*(.+?)(?:\t|(?:\.\s*){2,}|…{2,}|⋯{2,}|·{2,})[\s\u2060]*(\d{1,4})\s*$')
_TOC_CHAPTER_PREFIX = re.compile(r'第\s*[一二三四五六七八九十百\d]+\s*章\s*')
_TOC_SECTION_LEVELS = r'(?:[.．]\d+)*'
_TOC_PAGE_CHAPTER = re.compile(
    rf'^(?:第\s*(?:\d+|[一二三四五六七八九十]+)\s*章|\d+{_TOC_SECTION_LEVELS}(?:[.．](?=\s|[\u4e00-\u9fff])|\s))')
_TOC_HEADING = re.compile(
    rf'^(?:第\s*[一二三四五六七八九十\d]+\s*章|(?P<section>[1-9]\d*{_TOC_SECTION_LEVELS})[.．]?(?=\s|[\u4e00-\u9fff])'
    r'|chapter\s+[1-9]\d*|致谢|参考文献|附录|acknowledg(?:e)?ments?|references|bibliography'
    r'|学术论文|科研成果|研究成果|攻读.{0,20}期间|发表.{0,12}论文|个人简历|作者简介|publications?|research\s+(?:outputs?|achievements?))',
    re.I)
_REF_LABEL = re.compile(r'^\s*[\[［]\s*(\d+)\s*[\]］]')
_ALT_REF_LABEL = re.compile(r'^\s*(?:[（(]\s*\d+\s*[)）]|\d{1,3}\s*[.．、)）](?!\d))')
_UNNUMBERED_REF_AUTHOR = re.compile(
    r'^\s*[•●▪◦*–—-]?\s*(?:'
    r"[A-ZÀ-ÖØ-Þ][^\W\d_]*(?:[-’' ][A-Za-zÀ-ÖØ-öø-ÿ][^\W\d_]*){0,5}\s*[.,:(]"
    r'|[\u3400-\u9fff·]{2,14}(?:[、，][\u3400-\u9fff·]{2,14})*\s*[.．。:：（(])')
_REF_PUBLICATION_DETAIL = re.compile(
    r'(?<!\d)(?:1[5-9]\d{2}|20\d{2})(?!\d)|出版社|\bISBN\b|\bDOI\b|\bUniversity Press\b|\(n\.d\.\)', re.I)
_ACADEMIC_OUTPUT_HEADING = re.compile(
    r'^(?:学术论文和科研成果|学术论文|科研成果|研究成果|research(?:outputs?|achievements?)|攻读.{0,20}(?:期间|发表)|作者在学期间(?:取得的)?(?:学术|科研)成果|发表论文(?:和|与|及)参加科研情况说明|作者简介|个人简历)', re.I)
_POST_BIBLIOGRAPHY_HEADING = re.compile(r'^(?:致谢|附录|acknowledg(?:e)?ments?|appendix)', re.I)
_OUTPUT_LABEL = re.compile(r'^\s*(?:[•●▪◦*–—-]\s*)?[\[［]\d+[\]］]')
_CHAPTER = re.compile(r'^(?:第\s*(?:\d+|[一二三四五六七八九十]+)\s*章|chapter\s+[1-9]\d*|1[\s.．]+[^0-9]|introduction|引言|绪论)', re.I)


@dataclass(frozen=True)
class Line:
    page: int  # one based physical PDF page
    text: str
    bbox: tuple[float, float, float, float]
    page_width: float
    page_height: float
    span_sizes: tuple[tuple[int, int, float], ...] = ()
    citation_links: tuple[tuple[int, int], ...] = ()
    superscript_ranges: tuple[tuple[int, int], ...] = ()
    math_ranges: tuple[tuple[int, int], ...] = ()
    direction: tuple[float, float] = (1., 0.)
    outlined_formula_tag: bool = False
    navigation_targets: tuple[int, ...] = ()


def _has_outlined_parentheses(curves: list[pymupdf.Rect], box: tuple[float, float, float, float],
                              baseline: float, size: float) -> bool:
    """Recognize matching thin filled curves immediately flanking a native label."""
    left, _, right, _ = box
    left_curves, right_curves = [], []
    for rect in curves:
        if (not size * .13 <= rect.width <= size * .42
                or not size * .65 <= rect.height <= size * 1.2
                or not -.05 * size <= rect.y1 - baseline <= .35 * size):
            continue
        if -.04 * size <= left - rect.x1 <= .18 * size:
            left_curves.append(rect)
        if -.04 * size <= rect.x0 - right <= .18 * size:
            right_curves.append(rect)
    return any(abs(a.y0 - b.y0) <= .12 * size and abs(a.y1 - b.y1) <= .12 * size
               and abs(a.width - b.width) <= .12 * size
               for a in left_curves for b in right_curves)


def extract_lines(pdf_path: Path) -> tuple[list[Line], int]:
    lines = []
    # The detector only needs text; image blocks can consume hundreds of MiB.
    text_flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    with pymupdf.open(pdf_path) as pdf:
        for page_number, page in enumerate(pdf, 1):
            outlined_curves = None
            # Only citation-named native links can validate unbracketed integers.
            # Character boxes ensure that unrelated numbers on the row stay data.
            links = page.get_links() if hasattr(page, 'get_links') else []
            citation_rects = [link['from'] for link in links
                              if re.match(r'^cit(?:e|ation)[.:_@-]', str(link.get('nameddest', '')), re.I)]
            navigation_links = [(link['from'], link['page'] + 1) for link in links
                                if link.get('kind') == pymupdf.LINK_GOTO and 0 <= link.get('page', -1) < len(pdf)]
            text_kind = 'rawdict' if citation_rects else 'dict'
            for block in page.get_text(text_kind, sort=True, flags=text_flags)['blocks']:
                if block['type'] != 0:
                    continue
                for raw in block['lines']:
                    if citation_rects:
                        for span in raw['spans']:
                            span['text'] = ''.join(char['c'] for char in span['chars'])
                    untrimmed = ''.join(span['text'] for span in raw['spans'])
                    content = untrimmed.strip()
                    if content:
                        left_trim = len(untrimmed) - len(untrimmed.lstrip())
                        cursor = 0
                        span_sizes = []
                        superscript_ranges = []
                        math_ranges = []
                        for span in raw['spans']:
                            start = max(0, cursor - left_trim)
                            end = min(len(content), cursor + len(span['text']) - left_trim)
                            if end > start:
                                span_sizes.append((start, end, float(span['size'])))
                                if span.get('flags', 0) & pymupdf.TEXT_FONT_SUPERSCRIPT:
                                    superscript_ranges.append((start, end))
                                font_name = span.get('font', '').casefold()
                                if 'math' in font_name or font_name.startswith('symbol'):
                                    math_ranges.append((start, end))
                            cursor += len(span['text'])
                        citation_links = []
                        if citation_rects:
                            chars = [char for span in raw['spans'] for char in span['chars']]
                            chars = chars[left_trim:left_trim + len(content)]
                            for match in re.finditer(r'(?<![A-Za-z0-9])\d+(?![A-Za-z0-9])', content):
                                marker_chars = chars[match.start():match.end()]
                                if marker_chars and any(all(
                                        rect.contains(pymupdf.Point(
                                            (char['bbox'][0] + char['bbox'][2]) / 2,
                                            (char['bbox'][1] + char['bbox'][3]) / 2))
                                        for char in marker_chars) for rect in citation_rects):
                                    citation_links.append((match.start(), match.end()))
                        box = tuple(raw['bbox'])
                        direction = tuple(raw.get('dir', (1., 0.)))
                        outlined_tag = False
                        # Word math can store the surrounding parentheses as native paths.
                        if (box[0] > page.rect.width * .72 and direction[0] > .99
                                and box[2] - box[0] <= .09 * page.rect.width
                                and (math_ranges or _FORMULA_NUMBER_SEPARATOR.search(content))
                                and re.fullmatch(_DISPLAY_FORMULA_NUMBER, content, re.I)):
                            if outlined_curves is None:
                                outlined_curves = [path['rect'] for path in page.get_drawings()
                                                   if path['type'] == 'f'
                                                   and sum(item[0] == 'c' for item in path['items']) >= 2]
                            first_span = raw['spans'][0]
                            outlined_tag = _has_outlined_parentheses(outlined_curves, box,
                                                                   first_span['origin'][1], first_span['size'])
                        center_y = (box[1] + box[3]) / 2
                        navigation_targets = tuple(sorted({target for rect, target in navigation_links
                            if rect.y0 <= center_y <= rect.y1 and min(rect.x1, box[2]) > max(rect.x0, box[0])}))
                        lines.append(Line(page_number, content, box,
                                          page.rect.width, page.rect.height, tuple(span_sizes),
                                          tuple(citation_links), tuple(superscript_ranges),
                                          tuple(math_ranges), direction, outlined_tag, navigation_targets))
        return lines, len(pdf)


def _compact(text: str) -> str:
    return re.sub(r'[^\w\u4e00-\u9fff]', '', text).casefold()


def _heading(text: str) -> str:
    return re.sub(r'\s+', '', text).casefold()


def _finding(rule: int, line: Line, message: str, token: str = '', **extra) -> dict:
    x0, y0, x1, y1 = (round(v, 2) for v in line.bbox)
    rect = {'x1': x0, 'y1': y0, 'x2': x1, 'y2': y1,
            'width': round(line.page_width, 2), 'height': round(line.page_height, 2),
            'page_number': line.page}
    return {'rule_id': str(rule), 'page': line.page, 'bbox': [x0, y0, x1, y1],
            'text_excerpt': line.text[:220], 'token': token, 'message': message,
            'location': {'type': 'pdf_bbox', 'page_number': line.page,
                         'bounding_rect': rect, 'rects': [rect], 'text_excerpt': line.text[:220]},
            **extra}


def _result(findings: list[dict] | None = None, reason: str = '') -> dict:
    if reason:
        return {'status': 'unsupported', 'reason': reason, 'findings': []}
    return {'status': 'completed', 'findings': findings or []}


def _visual_rows(lines: list[Line]) -> list[Line]:
    """Join PDF fragments on the same visual row using geometry, then x order."""
    by_page = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    rows = []
    for page, page_lines in by_page.items():
        groups = []
        for line in sorted(page_lines, key=lambda item: (item.bbox[1] + item.bbox[3]) / 2):
            center = (line.bbox[1] + line.bbox[3]) / 2
            group = next((group for group in groups if abs(center - sum((item.bbox[1] + item.bbox[3]) / 2 for item in group) / len(group)) <= 8), None)
            if group is None:
                groups.append([line])
            else:
                group.append(line)
        for group in groups:
            group.sort(key=lambda item: item.bbox[0])
            bbox = (min(item.bbox[0] for item in group), min(item.bbox[1] for item in group),
                    max(item.bbox[2] for item in group), max(item.bbox[3] for item in group))
            targets = tuple(sorted({target for item in group for target in item.navigation_targets}))
            rows.append(Line(page, ' '.join(item.text for item in group), bbox,
                             group[0].page_width, group[0].page_height, navigation_targets=targets))
    return rows


def _toc_pages(lines: list[Line], page_count: int) -> set[int]:
    pages = set()
    max_candidate = min(60, max(2, int(page_count * .5)))
    by_page = defaultdict(list)
    for line in lines:
        if line.page <= max_candidate:
            by_page[line.page].append(line)
    headings_by_page = {}
    for page, page_lines in by_page.items():
        rows = _visual_rows(page_lines)
        entries = [_TOC_ENTRY.match(line.text) for line in rows]
        headings = [match.group(1).strip() for match in entries if match]
        detached = _detached_toc_rows(page_lines)
        headings += [_TOC_ENTRY.match(line.text)[1] for line in detached]
        headings_by_page[page] = headings
        chapter_like = sum(bool(_TOC_PAGE_CHAPTER.match(text)) for text in headings)
        if (len(headings) >= 3 and chapter_like >= 2
                and (not detached or any(entries) or any(is_contents_heading(line.text) for line in rows))):
            pages.add(page)
    if pages:
        groups = []
        for page in sorted(pages):
            if not groups or page > groups[-1][-1] + 1:
                groups.append([page])
            else:
                groups[-1].append(page)
        pages = set(max(groups, key=lambda group: (len(group), -group[0])))
        for direction, boundary in ((-1, min(pages)), (1, max(pages))):
            page = boundary + direction
            while 1 <= page <= max_candidate:
                headings = headings_by_page.get(page, [])
                if not headings or all(re.match(r'^[图表]\s*\d', text) for text in headings):
                    break
                pages.add(page)
                page += direction
    return pages


def _detached_toc_rows(lines: list[Line]) -> list[Line]:
    """Read a separately drawn, right-aligned page column on a contents page."""
    rows = []
    for heading in lines:
        if not _TOC_HEADING.match(heading.text) or _TOC_ENTRY.match(heading.text):
            continue
        x0, top, right, bottom = heading.bbox
        height = bottom - top
        numbers = [number for number in lines if re.fullmatch(r'\d{1,4}', number.text.strip())
                   and number.bbox[0] > max(right + height * 1.5, heading.page_width * .72)
                   and abs(number.bbox[1] - top) <= max(2, height * .25)
                   and number.bbox[3] < heading.page_height * .89]
        if len(numbers) == 1:
            rows.append((heading, numbers[0]))
    aligned = [(heading, number) for heading, number in rows if sum(
        abs(number.bbox[2] - candidate.bbox[2]) <= 4 for _, candidate in rows) >= 3]
    if len(aligned) < 3:
        return []
    return [replace(heading, text=f'{heading.text}\t{number.text.strip()}',
                    bbox=(heading.bbox[0], heading.bbox[1], number.bbox[2], heading.bbox[3]),
                    navigation_targets=tuple(sorted(set(heading.navigation_targets + number.navigation_targets))))
            for heading, number in aligned]


def _body_start(lines: list[Line], toc_pages: set[int]) -> int:
    after_toc = max(toc_pages, default=0)
    for line in lines:
        if line.page > after_toc and _CHAPTER.match(line.text.strip()):
            return line.page
    return after_toc + 1


def _bibliography_heading(page_lines: list[Line]) -> Line | None:
    if not any(len(line.text) <= 80 and re.search(r'[参參]|references|bibliography', line.text, re.I)
               for line in page_lines):
        return None
    # Some PDFs simulate boldface by painting the same text at tiny offsets.
    # Keep the original source line and collapse only near-identical boxes.
    lines_by_text = defaultdict(list)
    distinct = []
    for line in page_lines:
        previous = lines_by_text[line.text]
        if not any(all(abs(a - b) <= 1 for a, b in zip(line.bbox, box)) for box in previous):
            previous.append(line.bbox)
            distinct.append(line)
    # A body table can store its "References" column title as a separate PDF line.
    # Compare the full visual row before treating that fragment as a section title.
    for row in _visual_rows(distinct):
        if is_bibliography_heading(row.text):
            return next(line for line in distinct if line.bbox[0] == row.bbox[0]
                        and row.bbox[1] <= line.bbox[1] <= line.bbox[3] <= row.bbox[3])
    return None


def _reference_start(lines: list[Line], body_start: int, page_count: int) -> int | None:
    by_page = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    for page, page_lines in by_page.items():
        if page < body_start or _bibliography_heading(page_lines) is None:
            continue
        nearby = page_lines + by_page.get(page + 1, [])
        if sum(bool(_REF_LABEL.match(item.text)) for item in nearby) >= 2:
            return page
    return None


def _body_lines(lines: list[Line], body_start: int, ref_start: int | None,
                toc_pages: set[int]) -> list[Line]:
    return [line for line in lines if line.page >= body_start
            and (ref_start is None or line.page < ref_start) and line.page not in toc_pages]


def _abstract_lines(lines: list[Line], body_start: int) -> list[Line]:
    start = None
    for i, line in enumerate(lines):
        if line.page >= body_start:
            break
        if _heading(line.text) in {'摘要', '中文摘要', 'abstract'} or (line.text.strip() == '摘' and i + 1 < len(lines) and lines[i + 1].page == line.page and lines[i + 1].text.strip() == '要'):
            start = i + (2 if line.text.strip() == '摘' else 1)
            break
    if start is None:
        return []
    extracted = []
    for line in lines[start:]:
        compact = _heading(line.text)
        if line.page >= body_start or re.match(r'^(关键词|关键字|keywords?|abstract|英文摘要)', compact):
            break
        if compact not in {'摘要', '中文摘要', '摘', '要'}:
            extracted.append(line)
    return extracted


def _rule_6(abstract: list[Line], body: list[Line]) -> dict:
    if len(abstract) < 3 or not body:
        return _result(reason='未可靠识别中文摘要或正文')
    normalized_body = ''.join(_compact(line.text) for line in body)
    findings = []
    last_matched_end = -1
    for i in range(len(abstract) - 2):
        window = abstract[i:i + 3]
        if any(_compact(line.text).startswith('摘要') or '学位论文' in line.text for line in window):
            continue
        chunk = ''.join(_compact(line.text) for line in window)
        if len(chunk) < 55 or chunk not in normalized_body:
            continue
        source = next((line for line in body if len(_compact(line.text)) >= 12
                       and _compact(line.text) in chunk), None)
        if source is None:
            continue
        if i > last_matched_end:
            findings.append(_finding(6, abstract[i], '摘要中连续三行与正文文字完全重复',
                                     token=chunk[:30], related_page=source.page))
        last_matched_end = i + 2
    return _result(findings)


def _formula_key(number: str) -> str:
    return re.sub(r'\s+', '', normalize('NFKC', number)).translate(str.maketrans({'-': '.', '–': '.', '—': '.', '−': '.'})).casefold()


def _formula_targets(number: str) -> list[str]:
    compact = re.sub(r'\s+', '', number)
    interval = re.fullmatch(r'(\d+)[.．–—－−-](\d+)[-–—－−](\d+)[.．–—－−-](\d+)', compact)
    if interval:
        first_chapter, first, last_chapter, last = map(int, interval.groups())
        if first_chapter == last_chapter and first <= last and last - first <= 50:
            return [f'{first_chapter}.{index}' for index in range(first, last + 1)]
    return [_formula_key(compact)]


def _external_formula_reference(text: str, formula_start: int) -> bool:
    """Ignore a formula number explicitly attributed to another cited work."""
    clause = re.split(r'[。！？；;]', text[:formula_start])[-1]
    earlier = _formula_references(clause)
    if earlier:
        # An explicit list connector keeps the attributed source. A new
        # calculation in the same sentence must establish its own scope.
        continuation = clause[earlier[-1].end():]
        if not re.fullmatch(r'\s*(?:以及|和|与|及|至|到|[、–—－−-])\s*', continuation):
            clause = continuation
    # A demonstrative reference attributes the equation to another work even
    # when its bibliography marker is earlier in the sentence or on another row.
    external_work = re.search(r'(?:该|上述)(?:文献|论文|文)(?:中的?|的|所用的?)?\s*$', clause)
    if external_work:
        return True
    attribution = _FORMULA_SOURCE_PAGE.search(clause) or re.search(
        rf'(?:参考)?文献\s*{_FORMULA_SOURCE_CITATION}\s*'
        r'(?:(?:中|所|的|给出|提出)[^。！？；;]{0,30})?$', clause)
    if not attribution:
        return False
    return not re.search(r'本文|本研究|本论文|我们', clause[attribution.start():])


def _formula_references(text: str) -> list[re.Match]:
    return sorted([*_FORMULA_REFERENCE.finditer(text), *_BARE_EN_FORMULA_REFERENCE.finditer(text)],
                  key=lambda match: match.start())


def _wrapped_formula_reference(previous: Line, current: Line) -> tuple[re.Match, str, int] | None:
    """Find a reference whose formula keyword and number straddle two PDF lines."""
    if (previous.page != current.page
            or not 0 <= current.bbox[1] - previous.bbox[1] <= 35
            or not re.match(r'^\s*(?:[（(]|\d)', current.text)):
        return None
    if re.match(r'^\s*\d', current.text) and not re.search(
            r'\b(?:equations?|eqs?\.?)[\s:：]*(?:\d+(?:[.．–—－−-]\d+)*[–—－−-])?\s*$', previous.text, re.I):
        return None
    context = previous.text + ' ' + current.text
    offset = len(previous.text) + 1
    for match in _formula_references(context):
        if match.start() < offset < match.end():
            return match, context, offset
    return None


def _formula_base_text(line: Line, end: int | None = None) -> str:
    text = line.text[:end]
    base_size = max((size for start, _, size in line.span_sizes if start < len(text)), default=0)
    parts, cursor = [], 0
    for start, stop, size in line.span_sizes:
        if start < len(text) and size <= base_size * .8:
            parts.append(text[cursor:start])
            cursor = stop
    return (''.join(parts) + text[cursor:]).strip()


def _wrapped_display_equation(previous: Line, line: Line, label_start: int) -> bool:
    gap = line.bbox[1] - previous.bbox[3]
    line_height = max(previous.bbox[3] - previous.bbox[1], line.bbox[3] - line.bbox[1])
    if (previous.page != line.page or line.bbox[2] <= line.page_width * .8
            or abs(previous.bbox[0] - line.bbox[0]) > line.page_width * .15
            or not 0 <= gap <= line_height):
        return False
    # A native font-size change can identify subscript labels even when they use Han text.
    first = _formula_base_text(previous)
    continuation = _formula_base_text(line, label_start)
    suffix = continuation.lstrip(_FORMULA_WRAP_OPERATORS).lstrip()
    return bool(first and continuation
                and (first[-1] in _FORMULA_WRAP_OPERATORS or continuation[0] in _FORMULA_WRAP_OPERATORS)
                and _FORMULA_LEFT_HAND_SIDE.match(first) and _FORMULA_TERM_START.match(suffix)
                and not _FORMULA_PROSE.search(first) and not _FORMULA_PROSE.search(suffix)
                and (_FORMULA_MATH_SYNTAX.search(suffix) or _FORMULA_RATIO.search(suffix)))


def _native_numbered_formula(line: Line, label_start: int, page_lines: list[Line]) -> bool:
    """Ground an attached label when PDF glyph codes obscure the equation."""
    expression = line.text[:label_start].rstrip()
    x0, y0, x1, y1 = line.bbox
    if (not line.math_ranges or x0 < line.page_width * .25
            or x1 - x0 > line.page_width * .35 or _FORMULA_PROSE.search(expression)):
        return False
    if sum(len(expression[start:end].strip()) for start, end in line.math_ranges) < 2:
        return False
    if any(symbol in expression for symbol in _FORMULA_RELATION):
        return True
    # A preceding expression and its label can belong to different native text lines.
    return any(0 <= x0 - fragment.bbox[2] <= line.page_width * .05
               and y0 <= (fragment.bbox[1] + fragment.bbox[3]) / 2 <= y1
               and fragment.text.rstrip().endswith(tuple(_FORMULA_RELATION))
               and not _FORMULA_PROSE.search(fragment.text) for fragment in page_lines)


def _adjacent_native_display_equation(label: Line, page_lines: list[Line]) -> bool:
    """Follow same-row native math fragments immediately left of a detached tag."""
    left, top, _, bottom = label.bbox
    height = bottom - top
    peers = [fragment for fragment in page_lines
             if fragment is not label and fragment.bbox[2] <= left + 1
             and min(bottom, fragment.bbox[3]) - max(top, fragment.bbox[1])
             >= min(height, fragment.bbox[3] - fragment.bbox[1]) * .55]
    expression = ''
    for fragment in sorted(peers, key=lambda part: part.bbox[2], reverse=True):
        x0, _, x1, _ = fragment.bbox
        if (not -1 <= left - x1 <= height
                or _FORMULA_PROSE.search(fragment.text)
                or sum(stop - start for start, stop in fragment.math_ranges) < len(fragment.text) * .8):
            break
        expression = fragment.text + ' ' + expression
        if _FORMULA_LEFT_HAND_SIDE.match(expression) and _FORMULA_MATH_SYNTAX.search(expression):
            return True
        left = x0
    return False


def _prefixed_margin_formula_tag(label: Line, page_lines: list[Line]) -> bool:
    left, top, right, bottom = label.bbox
    return (left > .65 * label.page_width and right > .8 * label.page_width
            and any(fragment.math_ranges and .2 * label.page_width < fragment.bbox[0]
                    and fragment.bbox[2] < left
                    and fragment.bbox[1] <= (top + bottom) / 2 <= fragment.bbox[3]
                    and any(symbol in fragment.text for symbol in _FORMULA_RELATION)
                    and not _FORMULA_PROSE.search(fragment.text) for fragment in page_lines))


def _centered_formula_tag_below_display(label: Line, page_lines: list[Line]) -> bool:
    """Find a multiline, fragmented native equation above a centered tag."""
    left, top, right, bottom = label.bbox
    height = bottom - top
    if (right - left > .1 * label.page_width
            or abs((left + right) / 2 - label.page_width / 2) > .08 * label.page_width):
        return False
    nearby = [line for line in page_lines if 0 <= top - line.bbox[3] <= 6 * height]
    prose_bottom = max((line.bbox[3] for line in nearby if _FORMULA_PROSE.search(line.text)), default=0.)
    math = [line for line in nearby if line.math_ranges and line.bbox[1] >= prose_bottom]
    if len(math) < 4 or top - max(line.bbox[3] for line in math) > 1.5 * height:
        return False
    relation_bottom = min((line.bbox[3] for line in math
                           if any(symbol in line.text for symbol in _FORMULA_RELATION)), default=top)
    continuation = [line for line in math if line.bbox[1] >= relation_bottom
                    and any(symbol in line.text for symbol in _FORMULA_WRAP_OPERATORS)]
    return (len(continuation) >= 2
            and max(line.bbox[2] for line in math) - min(line.bbox[0] for line in math) > .25 * label.page_width)


def _rule_18(body: list[Line]) -> dict:
    displayed = set()
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    for index, line in enumerate(body):
        content = line.text.strip()
        if line.outlined_formula_tag:
            displayed.add(_formula_key(content))
            continue
        prefixed_tag = _PREFIXED_FORMULA_TAG.fullmatch(content)
        if prefixed_tag and _prefixed_margin_formula_tag(line, by_page[line.page]):
            displayed.add(_formula_key(prefixed_tag[1]))
            continue
        trailing = _DISPLAY_FORMULA_TAIL.search(content)
        if not trailing:
            continue
        if trailing.start() == 0 and (line.bbox[0] > line.page_width * .55
                                     or (len(content) < 20 and '.' in _formula_key(trailing.group(1)))
                                     or _centered_formula_tag_below_display(line, by_page[line.page])):
            displayed.add(_formula_key(trailing.group(1)))
            continue
        prefix = content[:trailing.start()]
        expression = prefix.rstrip()
        formula_like = line.bbox[0] > line.page_width * .45 or (
            line.bbox[0] > line.page_width * .25
            and bool(re.search(r'[=+−×∙∑<>≤≥]', expression)))
        # PDF text extraction sometimes returns the entire display equation
        # and the right-margin number on a single, wide text line.
        equation_expression = ((_FORMULA_LEFT_HAND_SIDE.match(expression)
                                or _FORMULA_DERIVATIVE_LEFT_HAND_SIDE.match(expression))
                               and not _FORMULA_PROSE.search(expression))
        x0, _, x1, _ = line.bbox
        label_start = len(line.text) - len(line.text.lstrip()) + trailing.start()
        # Smaller subscript spans can contain misdecoded glyphs on the left-hand side.
        wide_equation = (x1 > line.page_width * .8 and _FORMULA_MATH_SYNTAX.search(expression)
                         and (equation_expression or (
                             not _FORMULA_PROSE.search(expression)
                             and _FORMULA_LEFT_HAND_SIDE.match(_formula_base_text(line, label_start)))))
        # Some typeset equations center the expression and its number together.
        # Require a narrow, centered line with an explicit mathematical expression.
        centered = (line.page_width * .25 < x0 < x1 < line.page_width * .75
                    and abs((x0 + x1) / 2 - line.page_width / 2) <= line.page_width * .075)
        centered_equation = (centered and equation_expression
                             and (_FORMULA_MATH_SYNTAX.search(expression) or _FORMULA_RATIO.search(expression)))
        # A named metric can be the entire left side of an arithmetic display.
        # Require an indented or centered line and a calculation with no trailing prose.
        labelled_arithmetic = ((centered or (x0 > line.page_width * .2 and x1 > line.page_width * .8))
                               and (labelled := _LABELLED_ARITHMETIC.fullmatch(normalize('NFKC', expression)))
                               and _ARITHMETIC_OPERATION.search(labelled['calculation']))
        # A wide typographic gap identifies a tag even on a short continuation fragment.
        separated_tag = (prefix.rstrip(' \t').endswith(tuple(_FORMULA_LABEL_SPACES))
                         and x0 > line.page_width * .15
                         and not _FORMULA_PROSE.search(expression)
                         and _FORMULA_MATH_SYNTAX.search(expression))
        detached_tag = (expression in {'.', '。'}
                        and _adjacent_native_display_equation(line, by_page[line.page]))
        # An explicitly introduced numbered symbolic expression may use a
        # domain notation instead of arithmetic (for example, a command).
        introduced_display = (x1 > line.page_width * .8
                              and not _FORMULA_PROSE.search(expression)
                              and len(re.findall(r'[\[\]()（）_/#]', expression)) >= 4
                              and any(prior.page == line.page and 0 < line.bbox[1] - prior.bbox[1] <= 54
                                      and (declaration := _DISPLAY_INTRODUCTION.search(prior.text))
                                      and _formula_key(declaration['tag']) == _formula_key(trailing[1])
                                      for prior in body[max(0, index - 4):index]))
        if (centered_equation or wide_equation or labelled_arithmetic or (formula_like and x1 > line.page_width * .7)
                or separated_tag or detached_tag or introduced_display
                or _native_numbered_formula(line, label_start, by_page[line.page])):
            displayed.add(_formula_key(trailing.group(1)))
        elif index and _wrapped_display_equation(body[index - 1], line, label_start):
            displayed.add(_formula_key(trailing.group(1)))
    displayed_groups = {key[:-1] for key in displayed if key[-1].isalpha()}
    findings = []
    for index, line in enumerate(body):
        context = line.text
        context_offset = 0
        if index:
            previous = body[index - 1]
            if (previous.page == line.page
                    and 0 <= line.bbox[1] - previous.bbox[1] <= 35
                    and abs(line.bbox[0] - previous.bbox[0]) <= 80):
                context = previous.text + ' ' + line.text
                context_offset = len(previous.text) + 1
        references = [(match, context, context_offset + match.start(),
                       match.start(), match.end())
                      for match in _formula_references(line.text)]
        if index:
            wrapped = _wrapped_formula_reference(body[index - 1], line)
            if wrapped:
                match, joined, offset = wrapped
                references.append((match, joined, match.start(), 0, match.end() - offset))
        for match, reference_context, formula_start, start, end in references:
            if _external_formula_reference(reference_context, formula_start):
                continue
            if not displayed:
                return _result(reason='有公式引用，但未可靠识别独立公式编号')
            number = re.sub(r'\s+', '', match.group(1)).replace('．', '.')
            targets = _formula_targets(number)
            model = (_MODEL_FORMULA_PREFIX.search(reference_context[:formula_start])
                     if match.group(0).lower().startswith('eq') else None)
            for target in targets:
                if target in displayed or target in displayed_groups:
                    continue
                if model and '.' not in target and f'{model.group(1)}.{target}' in displayed:
                    continue
                token = number if len(targets) == 1 else target
                findings.append(_finding(18, line, f'公式引用 {number} 的目标 {target} 在公式编号中不存在',
                                         token=token, text_range=[start, end],
                                         suggestion='请对照 PDF 原文核查该处，并按论文规范修订。'
                                                    '请确认同一个公式在全文只使用一个编号（避免同时出现式1和式1.1的情况）。'))
    return _result(findings)


def _reference_bounds(lines: list[Line], ref_start: int | None, *, heading: Line | None = None) -> tuple[int, int]:
    """Return only the bibliography, preserving every later section for citations."""
    if ref_start is None:
        return len(lines), len(lines)
    if heading is None:
        heading = _bibliography_heading([line for line in lines if line.page == ref_start])
    start = (lines.index(heading) if heading is not None else
             next((i for i, line in enumerate(lines) if line.page >= ref_start), len(lines)))
    # Some templates leak the next section title into running headers. A line
    # already in the top margin above the bibliography title is a prototype for
    # later copies. Compare the box as well as the text so the real section title
    # still ends the bibliography, even when it has exactly the same wording.
    opening_headers = defaultdict(list)
    if heading is not None:
        for line in lines[:start]:
            if (line.page == ref_start and line.bbox[3] < heading.bbox[1]
                    and line.bbox[3] <= line.page_height * .125):
                opening_headers[_heading(line.text)].append(line.bbox)

    def section_boundary(line: Line) -> bool:
        title = _heading(line.text)
        if not (_POST_BIBLIOGRAPHY_HEADING.match(_heading(unnumbered_section_title(line.text)))
                or _ACADEMIC_OUTPUT_HEADING.match(title)):
            return False
        return not any(all(abs(left - right) <= 3 for left, right in zip(line.bbox, header_box))
                       for header_box in opening_headers.get(title, ()))

    def running_boundary(index):
        line = lines[index]
        if (line.page == ref_start or line.bbox[3] > line.page_height * .125
                or line.bbox[3] - line.bbox[1] >= 13):
            return False
        # The header can change early on a continuation page. Accept the next
        # bibliography numbers only when they continue a sequence on that page.
        previous = next((int(label[1]) for row in reversed(lines[start + 1:index])
                         if (label := _REF_LABEL.match(row.text))), None)
        if previous is None:
            return False
        labels = [int(label[1]) for row in lines[index + 1:index + 24] if row.page == line.page
                  and (label := _REF_LABEL.match(row.text))]
        return labels[:2] == [previous + 1, previous + 2]

    end = next((i for i in range(start + 1, len(lines))
                if section_boundary(lines[i]) and not running_boundary(i)), len(lines))
    # Some converted PDFs retain a "参考文献" running header on appendix pages
    # and lose the appendix label, leaving only a numbered subsection such as
    # ".1 核函数". The first new subsection after the final numbered reference
    # marks the end of the bibliography; the entire page returns to citation scope.
    label_indexes = [i for i in range(start + 1, end) if _REF_LABEL.match(lines[i].text)]
    if label_indexes:
        last_label_page = lines[label_indexes[-1]].page
        for i in range(label_indexes[-1] + 1, end):
            line = lines[i]
            if line.page <= last_label_page or line.bbox[1] > line.page_height * .35:
                continue
            heading = _heading(line.text).replace('．', '.')
            if not re.fullmatch(r'(?:\.\d+|[a-z]\.?(?:\d+)(?:\.\d+)*|\d+\.\d+(?:\.\d+)*)', heading, re.I):
                continue
            following = [item for item in lines[i + 1:end] if item.page == line.page][:5]
            if len(following) < 2 or not any(len(item.text.strip()) >= 10 for item in following):
                continue
            if any(_REF_LABEL.match(item.text) for item in following):
                continue
            end = next(j for j in range(start + 1, i + 1) if lines[j].page == line.page)
            break
    return start, end

def _references(lines: list[Line], ref_start: int | None) -> list[tuple[int, Line]]:
    if ref_start is None:
        return []
    entries = []
    start, end = _reference_bounds(lines, ref_start)
    reference_lines = lines[start + 1:end]
    for line in reference_lines:
        match = _REF_LABEL.match(line.text)
        if match:
            number = int(match.group(1))
            tail = line.text[match.end():]
            if 1900 <= number <= 2099 and re.match(r'\s*[.)）]\s*https?://', tail, re.I):
                continue
            entries.append((number, line))
    # PDF extraction can leave only numbered placeholders and punctuation. In
    # that case the bibliography itself is unreadable, so an uncited-reference
    # verdict would be unjustified. Labels may be on separate lines from real
    # entries, so inspect the entire reference section rather than label tails.
    def meaningful(line: Line) -> bool:
        text = _REF_LABEL.sub('', line.text, count=1).strip()
        heading = _heading(text)
        if is_bibliography_heading(text):
            return False
        if re.fullmatch(r'[^\W\d_]{2,}大学.*学位论文', heading):
            return False  # running university header
        return bool(re.search(r'[A-Za-z]{2,}|[\u4e00-\u9fff]', text))

    if entries and not any(meaningful(line) for line in reference_lines):
        return []
    return entries


def _has_unnumbered_bibliography(lines: list[Line], body_start: int, toc_pages: set[int]) -> bool:
    by_page = defaultdict(list)
    margin_pages = defaultdict(set)
    for line in lines:
        if line.bbox[1] < 50 or line.bbox[3] > line.page_height - 35:
            margin_pages[line.text].add(line.page)
        if line.page >= body_start and line.page not in toc_pages:
            by_page[line.page].append(line)
    for page, rows in by_page.items():
        heading = _bibliography_heading([
            line for line in rows if len(margin_pages.get(line.text, ())) < 2
            or (line.bbox[1] >= 50 and line.bbox[3] <= line.page_height - 35)
        ])
        if heading is None:
            continue
        start, end = _reference_bounds(lines, page, heading=heading)
        section = lines[start + 1:end]
        if any(_REF_LABEL.match(line.text) or _ALT_REF_LABEL.match(line.text) for line in section):
            continue
        for index, line in enumerate(section):
            author = _UNNUMBERED_REF_AUTHOR.match(line.text)
            if not author:
                continue
            # A hanging-indent continuation can carry the publication year.
            entry = [line.text[author.end():]]
            for continuation in section[index + 1:index + 4]:
                if continuation.page != line.page or continuation.bbox[0] <= line.bbox[0]:
                    break
                entry.append(continuation.text)
            if _REF_PUBLICATION_DETAIL.search(' '.join(entry)):
                return True
    return False


def _is_array_index(text: str, match: re.Match[str]) -> bool:
    if not match.group(1).isdigit():
        return False
    # C declarations also occur as comma-separated parameters, not just `a[n];`.
    # Match only declaration spans so a later prose citation on the row survives.
    if any(item.start() <= match.start() and match.end() <= item.end()
           for item in _ARRAY_DECLARATION.finditer(text.translate(_BRACKET_TRANSLATION))):
        return True
    before = text[max(0, match.start() - 32):match.start()]
    after = text[match.end():match.end() + 8]
    if re.search(r'=\s*$', before) or re.match(r'\s*=', after):
        return True
    return bool(re.search(r'=\s*\w+\s*$', before))


def _inline_tensor_dimension(text: str, match: re.Match[str], marker_ratio: float | None) -> bool:
    if marker_ratio is not None and marker_ratio < .82:
        return False
    for shape in _TENSOR_SHAPE.finditer(text):
        if not shape.start() <= match.start() < match.end() <= shape.end():
            continue
        # A noun and symbol alone can be an ordinary citation ("matrix A[188]
        # was introduced by Smith"). Require positive computational context,
        # using the suffix after the WHOLE shape, not after its first dimension.
        after = text[shape.end():]
        if re.match(r'^\s*(?:[×*⊙=]|(?:用于|用来|并(?:进行)?|进行)?'
                    r'(?:计算|相乘|乘以|逐元素|激活|存储|传输|读写|初始化)|'
                    r'(?:is\s+)?(?:multiplied|loaded|stored)\b)', after, re.I):
            return True
        memory_operation = re.search(
            r'(?:读取|读入|加载|存储|传输|分配|初始化|\b(?:read|load|store|allocate)\w*)'
            r'[^，。；:：.!?;]{0,30}$', text[max(0, shape.start() - 45):shape.start()], re.I)
        if memory_operation and re.match(r'^\s*(?:[，。；,.!?;]|$)', after):
            return True
    return False


_NUMERIC_BRACKET_ENGLISH_PREFIX = re.compile(
    r'\b(?:ranges?|sizes?|shapes?|dimensions?|intervals?)\b'
    r'(?:\s+of(?:\s+[\w-]+){1,5}(?=\s+(?:is|are|was|were)\b))?'
    r'(?:\s+(?:(?:is|are|was|were)(?:\s+(?:set to|given by|defined as))?|of|from|within))?'
    r'\s*[:=]?\s*$', re.I,
)


def _numeric_bracket_is_data(text: str, match: re.Match[str], numbers: list[int], max_ref: int,
                             marker_ratio: float | None, citation_style: float | None) -> bool:
    """Reject common numeric arrays, years and subscripts before citation lookup."""
    # One-character folding keeps original citation spans and PDF offsets intact.
    text = text.translate(_BRACKET_TRANSLATION)
    before = text[max(0, match.start() - 45):match.start()]
    after = text[match.end():match.end() + 12]
    # A short metric row with an attached numeric annotation is table data,
    # including single cells and labels such as F1-score or Top-1.
    decimal_marks = list(re.finditer(r'(?<![\w.])[+-]?\d+\.\d+\[\d+\]', text))
    if (any(item.start() <= match.start() < item.end() for item in decimal_marks)
            and not (marker_ratio is not None and marker_ratio < .82
                     and citation_style is not None and citation_style < .82)
            and re.fullmatch(
                r'\s*(?:[A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff%+/_ -]{0,14}\s+)?'
                r'[+-]?\d+\.\d+(?:\[\d+\])?(?:\s+[+-]?\d+\.\d+(?:\[\d+\])?)*\s*',
                text)):
        return True
    if not numbers:
        return True
    if len(numbers) == 1 and _inline_tensor_dimension(text, match, marker_ratio):
        return True
    if len(numbers) == 1 and numbers[0] > max_ref and len(match.group(1)) >= 6:
        funding_before = re.search(
            r'(?:基金|项目|课题|资助|grant|fund(?:ing)?|project)(?:编号|批准号|资助号|号为|号)?\s*[:：]?\s*$',
            before, re.I)
        funding_after = re.match(
            r'\s*(?:(?:国家)?自然科学基金|国家.{0,12}(?:项目|课题)|grant\b|project\b)', after, re.I)
        if funding_before or funding_after:
            return True
    # Numeric brackets also occur in regular expressions, code, vector shapes,
    # parameter intervals and binary strings.  These are syntax, not citations.
    if '(?:' in text or r'\d' in text or r'\w' in text:
        return True
    if (len(numbers) == 1 and len(match.group(1)) >= 8
            and set(match.group(1)) <= {'0', '1'}):
        return True
    if (re.search(r'\b(?:char|int|float|double|byte)\s+[A-Za-z_]\w*\s*$', before, re.I)
            and re.match(r'\s*;', after)):
        return True
    if (len(numbers) == 1 and not text[:match.start()].strip()
            and re.match(r'\s*[,，]\s*[^，。]{0,18}=', after)):
        return True
    if (len(numbers) > 1 and re.search(r'[-–—－]', match.group(1))
            and re.search(r'(?:片段|数组|字节|字符|序列|位置|代码|指令)(?:索引|偏移)(?:范围)?\s*$', before)):
        return True
    comma_list = any(char in match.group(1) for char in ',，、;；')
    if len(numbers) > 1 and comma_list:
        if (len(set(numbers)) < len(numbers)
                and re.fullmatch(r'\s*\[\d+(?:\s*[,，]\s*\d+)+\]\s*', text)):
            return True
        # A range described earlier in a prose sentence does not make a later
        # bracketed citation an interval. Match only a direct lead-in.
        if (re.search(r'(?:∈|(?:维数|维度|尺寸|大小|形状)(?:为|是|设为)?|(?:隐藏层|网络层|神经元)?(?:配置为|设置为|设为))\s*$', before)
                or _NUMERIC_BRACKET_ENGLISH_PREFIX.search(before)
                or re.match(r'\s*(?:range\b|维数|维度|尺寸)', after, re.I)):
            return True
        if (min(numbers) >= 30 and before.endswith(' ')
                and re.fullmatch(r'\s*[A-Z][A-Z0-9 _-]{1,30}\s*', before)):
            return True
    if len(numbers) == 1 and numbers[0] == 0:
        if re.search(r'(?<![A-Za-z0-9_])(?:[a-z_][A-Za-z_0-9]*|[A-Z])$', before):
            return True
        if re.search(r'(?:文献|研究|引用|参见|另见|方法|工作|作者)\s*$', before):
            return False
        chinese_before = len(re.findall(r'[\u4e00-\u9fff]', before))
        prose_prefix = chinese_before or re.search(r'[）】]\s*$', before)
        if prose_prefix and (re.match(r'\s*[，。；：）】\u4e00-\u9fff]', after)
                             or (not after.strip() and chinese_before >= 4)):
            return False
        return True
    if (len(numbers) == 1 and numbers[0] > max_ref
            and re.fullmatch(r'\s*(?:[A-Za-z_][A-Za-z_0-9]*\[\d+\]\s*)+', text)):
        return True
    if len(numbers) == 1 and 1900 <= numbers[0] <= 2099 and max_ref < 1900:
        if re.match(r'\s*年', after) or re.search(r'(?:年|于|发表于|年份|20\d\d)\s*$', before):
            return True
        if not re.search(r'(?:文献|研究|引用|参见|另见)\s*$', before):
            return True
    if comma_list and len(numbers) > 1 and max(numbers) > max(max_ref * 1.4, max_ref + 30):
        if not re.search(r'(?:文献|研究|引用|参见|另见)\s*$', before):
            return True
    return False


def _marker_size_ratio(line: Line, match: re.Match[str]) -> float | None:
    if not line.span_sizes:
        return None
    marker_sizes = []
    body_sizes = []
    for start, end, size in line.span_sizes:
        if start < match.end() and end > match.start():
            marker_sizes.append(size)
            if start < match.start() or end > match.end():
                body_sizes.append(size)
        else:
            body_sizes.append(size)
    if not marker_sizes or not body_sizes:
        return None
    return median(marker_sizes) / median(body_sizes)


def _body_citation_style(body: list[Line], labels: set[int], record_codes: dict[Line, tuple[int, int]]) -> float | None:
    ratios = []
    for line in body:
        for match in _CITATION.finditer(line.text):
            if match.span() == record_codes.get(line):
                continue
            number = match.group(1)
            if number.isdigit() and int(number) in labels:
                ratio = _marker_size_ratio(line, match)
                if ratio is not None:
                    ratios.append(ratio)
        if len(ratios) >= 80:
            break
    return median(ratios) if len(ratios) >= 5 else None


def _miller_direction(line: Line, match: re.Match[str]) -> bool:
    if not re.fullmatch(r'\d{3}', match[1]):
        return False
    plane = _MILLER_PLANE.search(line.text, 0, match.start())
    if not plane:
        return False
    ratio = _marker_size_ratio(line, match)
    if (ratio is not None and ratio < .82) or any(
            start <= match.start(1) and end >= match.end(1) for start, end in line.citation_links):
        return False
    # A named direction/path or an isolated plane-and-direction label with an
    # explicit overbar distinguishes these indices from adjoining citations.
    after = line.text[match.end():]
    return bool(_MILLER_DIRECTION_CONTEXT.match(after)
                or (not line.text[:plane.start()].strip() and not after.strip()
                    and re.search(r'[\u0304\u0305]', plane['indices'])))


def _transposed_vector(line: Line, match: re.Match[str]) -> bool:
    """Recognize a numeric vector operand with a native or explicit transpose."""
    if not _VECTOR_COMPONENTS.fullmatch(match[1]):
        return False
    if not re.search(r'[=×⋅⊗⊙]\s*$', line.text[:match.start()]):
        return False
    transpose = _TRANSPOSE.match(line.text, match.end())
    if not transpose:
        return False
    # Preserve linked or raised bracket citations adjacent to the operand.
    if any(start < match.end() and end > match.start()
           for start, end in (*line.citation_links, *line.superscript_ranges)):
        return False
    return transpose['symbol'] != 'T' or any(
        start <= transpose.start('symbol') < end for start, end in line.superscript_ranges)


def _citation_numbers(line: Line, max_ref: int, citation_style: float | None) -> list[tuple[int, str, list[int]]]:
    text = line.text
    found = []
    for match in _CITATION.finditer(text):
        if _is_array_index(text, match) or _miller_direction(line, match) or _transposed_vector(line, match):
            continue
        ratio = _marker_size_ratio(line, match)
        # An explicit hidden-layer assignment gives a list of widths. Native
        # links and raised citation markers still take precedence over prose.
        if (_VECTOR_COMPONENTS.fullmatch(match[1])
                and _HIDDEN_LAYER_CONFIGURATION.search(text, 0, match.start())
                and (ratio is None or ratio >= .82)
                and not any(start < match.end() and end > match.start()
                            for start, end in (*line.citation_links, *line.superscript_ranges))):
            continue
        numbers = []
        raw_numbers = match.group(1)
        if re.fullmatch(r'(?:18|19|20)\d{2}', raw_numbers):
            suffix = text[match.end():]
            if (re.match(r'\s*(?:O\.?\s*J\.?\s+[LCS]\s*\d|E\.?\s*C\.?\s*R\.?\s+(?:[IVX]+[-–]\s*)?\d)', suffix, re.I)
                    or (re.match(r'\s*\d{1,6}\s*号', suffix)
                        and re.search(r'[\u3400-\u9fff]{2,18}(?:字|文|案号)\s*$', text[:match.start()]))):
                continue
        space_separated = bool(re.fullmatch(r'\d+(?:\s+\d+)+', raw_numbers))
        if space_separated:
            # PDF extraction may omit separators between superscript references.
            # Ordinary brackets such as vector shapes remain data.
            if ratio is None or ratio >= .82:
                continue
        parts = re.split(r'\s+' if space_separated else r'[,，、;；]', raw_numbers)
        for part in parts:
            interval = re.fullmatch(r'\s*(\d+)\s*[-–—－]\s*(\d+)\s*', part)
            if interval:
                first, last = map(int, interval.groups())
                if last < first or last - first > 50:
                    numbers = []
                    break
                numbers.extend(range(first, last + 1))
            elif re.fullmatch(r'\s*\d+\s*', part):
                numbers.append(int(part.strip()))
            else:
                numbers = []
                break
        # A bracketed numeric interval such as [0,500] is not a citation.
        if len(numbers) > 1 and 0 in numbers:
            continue
        if numbers == [0]:
            before = text[:match.start()]
            # A reduced marker attached to a math-alphabet variable is a zero
            # index unless the PDF explicitly links it to a citation.
            if (ratio is not None and ratio < .82 and before
                    and '\U0001d400' <= before[-1] <= '\U0001d7cb' and before[-1].isalpha()
                    and not any(start < match.end() and end > match.start()
                                for start, end in line.citation_links)):
                continue
            variable = re.search(r'([A-Za-z_][A-Za-z0-9_]*)$', before)
            if variable and re.search(
                    r'(?<![A-Za-z0-9_])' + re.escape(variable.group(1)) + r'\[[1-9]\d*\]',
                    text[match.end():].translate(_BRACKET_TRANSLATION)):
                continue  # repeated indices of the same variable, e.g. V[0], V[1]
            math_line = bool(re.search(r'[=∈∉←⊙∑{}]', text))
            if ratio is not None and ratio < .82 and not math_line:
                found.append((0, match.group(0), [match.start(), match.end()]))
                continue
            if ratio is not None and ratio >= .92:
                if citation_style is not None and citation_style < .82:
                    continue
                before = text[:match.start()]
                if (re.search(r'[A-Z][A-Z0-9_]{1,}$', before)
                        and not re.search(r'(?:提出|采用|模型|方法|研究|技术|等人)[^，。；]{0,18}$', before)):
                    continue
        if _numeric_bracket_is_data(text, match, numbers, max_ref, ratio, citation_style):
            continue
        found.extend((number, match.group(0), [match.start(), match.end()])
                     for number in numbers)
    bracket_ranges = [(match.start(), match.end()) for match in _CITATION.finditer(text)]
    for start, end in line.citation_links:
        if any(left <= start and end <= right for left, right in bracket_ranges):
            continue
        marker = text[start:end]
        if marker.isdigit():
            found.append((int(marker), marker, [start, end]))
    return found


def _continued_citations(body: list[Line], max_ref: int,
                         citation_style: float | None):
    """Recover bracketed citations broken by PDF line wrapping."""
    opener = re.compile(r'\[\s*\d[\d\s,\uFF0C\u3001;\uFF1B\-\u2013\u2014\uFF0D]*$')
    for index, first in enumerate(body):
        if not opener.search(first.text.translate(_BRACKET_TRANSLATION)):
            continue
        parts = [first]
        for next_line in body[index + 1:index + 4]:
            gap = next_line.bbox[1] - parts[-1].bbox[3]
            if (next_line.page != first.page or not -2 <= gap <= 55
                    or abs(next_line.bbox[0] - parts[-1].bbox[0]) > 80):
                break
            parts.append(next_line)
            joined = ' '.join(part.text for part in parts)
            bbox = (min(part.bbox[0] for part in parts),
                    min(part.bbox[1] for part in parts),
                    max(part.bbox[2] for part in parts),
                    max(part.bbox[3] for part in parts))
            synthetic = Line(first.page, joined, bbox, first.page_width, first.page_height)
            split = len(first.text)
            for number, marker, span in _citation_numbers(synthetic, max_ref, citation_style):
                if span[0] < split < span[1]:
                    yield first, number, marker, span, tuple(parts)
            if ']' in next_line.text.translate(_BRACKET_TRANSLATION):
                break


_PAGE_CITATION_OPEN = re.compile(r'\[\s*\d[\d\s,，、;；–—－-]*[,，、;；]\s*$')
_PAGE_CITATION_CLOSE = re.compile(r'^\d[\d\s,，、;；–—－-]*\]')


def _cross_page_citations(body: list[Line], max_ref: int, citation_style: float | None):
    """Join a typographically distinct list split at a page boundary."""
    pages = defaultdict(list)
    for line in body:
        if (line.direction[0] > .99 and line.bbox[2] - line.bbox[0] > .4 * line.page_width
                and .10 * line.page_height <= line.bbox[1] <= .88 * line.page_height
                and _FORMULA_PROSE.search(line.text)):
            pages[line.page].append(line)
    for page, page_lines in pages.items():
        following = pages.get(page + 1)
        if not following:
            continue
        first = max(page_lines, key=lambda line: line.bbox[1])
        second = min(following, key=lambda line: line.bbox[1])
        if (first.bbox[3] < .76 * first.page_height or second.bbox[1] > .21 * second.page_height
                or abs(first.bbox[0] - second.bbox[0]) > .1 * first.page_width):
            continue
        opener = _PAGE_CITATION_OPEN.search(first.text.translate(_BRACKET_TRANSLATION))
        closer = _PAGE_CITATION_CLOSE.match(second.text.translate(_BRACKET_TRANSLATION))
        if not opener or not closer:
            continue
        first_ratio = _marker_size_ratio(first, opener)
        second_ratio = _marker_size_ratio(second, closer)
        if first_ratio is None or second_ratio is None or max(first_ratio, second_ratio) >= .82:
            continue
        offset = len(first.text) + 1
        joined_sizes = first.span_sizes + tuple((start + offset, end + offset, size)
                                                for start, end, size in second.span_sizes)
        joined = Line(first.page, first.text + ' ' + second.text, first.bbox,
                      first.page_width, first.page_height, joined_sizes)
        for number, marker, span in _citation_numbers(joined, max_ref, citation_style):
            if not span[0] < offset < span[1]:
                continue
            # Keep the finding and its text offsets on one physical page.
            token = rf'(?<!\d){number}(?!\d)'
            if (match := re.search(token, opener[0])):
                start, end = opener.start() + match.start(), opener.start() + match.end()
                yield first, number, marker, [start, end], ()
            elif (match := re.search(token, closer[0])):
                yield second, number, marker, list(match.span()), ()
            else:
                yield first, number, marker, list(opener.span()), ()


_CHART_INTEGER = re.compile(r'\[\s*\d{1,8}\s*\]')
_CHART_PERCENTAGE = re.compile(r'\[\s*\d{1,3}(?:\.\d+)?\s*%\s*\]')


def _chart_quantity_lines(body: list[Line]) -> set[Line]:
    """Identify size-matched count labels around a native circular chart."""
    counts = defaultdict(list)
    percentages = defaultdict(list)
    for line in body:
        text = line.text.translate(_BRACKET_TRANSLATION)
        if _CHART_PERCENTAGE.fullmatch(text):
            percentages[line.page].append(line)
        elif (_CHART_INTEGER.fullmatch(text) and line.span_sizes
              and not line.citation_links and not line.superscript_ranges):
            size = round(median(size for _, _, size in line.span_sizes), 1)
            counts[line.page, size].append(line)
    result = set()
    for (page, size), labels in counts.items():
        rotated = [line for line in labels if abs(line.direction[1]) > .12]
        if (len(rotated) < 3 or len(percentages[page]) < 2
                or min(line.direction[1] for line in rotated) > 0
                or max(line.direction[1] for line in rotated) < 0):
            continue
        left = min(line.bbox[0] for line in rotated)
        top = min(line.bbox[1] for line in rotated)
        right = max(line.bbox[2] for line in rotated)
        bottom = max(line.bbox[3] for line in rotated)

        def inside(line):
            x0, y0, x1, y1 = line.bbox
            return (left - 2 * size <= (x0 + x1) / 2 <= right + 2 * size
                    and top - 2 * size <= (y0 + y1) / 2 <= bottom + 2 * size)

        if sum(inside(line) for line in percentages[page]) >= 2:
            result.update(line for line in labels if inside(line))
    return result


def _diagram_dimension_lines(body: list[Line]) -> set[Line]:
    """Recognize split tensor labels using bounded same-column native geometry.

    A bare [n] alone is ambiguous. Require a close variable/storage label above
    it and another labelled multidimensional shape in the same local column.
    """
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    result = set()
    for page_lines in by_page.values():
        labels = [line for line in page_lines if _STORED_VARIABLE.fullmatch(line.text.strip())]
        pairs = []
        for line in page_lines:
            if not _DIMENSION_ROW.fullmatch(line.text.translate(_BRACKET_TRANSLATION)):
                continue
            center = (line.bbox[0] + line.bbox[2]) / 2
            for label in labels:
                gap = line.bbox[1] - label.bbox[3]
                label_width = label.bbox[2] - label.bbox[0]
                if (not -2 <= gap <= max(6, (label.bbox[3] - label.bbox[1]) * .7)
                        or abs(center - (label.bbox[0] + label.bbox[2]) / 2) > max(8, label_width * .25)):
                    continue
                marker_sizes = [size for _, _, size in line.span_sizes]
                label_sizes = [size for _, _, size in label.span_sizes]
                if marker_sizes and label_sizes and median(marker_sizes) < median(label_sizes) * .82:
                    continue  # smaller citation markers must remain eligible
                pairs.append((line, center, len(re.findall(r'\d+', line.text))))
                break
        for line, center, dimensions in pairs:
            if dimensions > 1 or any(
                    count > 1 and abs(other.bbox[1] - line.bbox[1]) <= 120
                    and abs(center - other_center) <= max(8, (other.bbox[2] - other.bbox[0]) * .35)
                    for other, other_center, count in pairs):
                result.add(line)
    return result


_TABLE_INTERVAL_HEADER = re.compile(
    r'(?:(?:分数|分值|评分|得分|数值|取值|参数|置信|测量|数据|长度|宽度|高度|温度|速度)?(?:区间|范围)'
    r'|(?:(?:scores?|values?|confidence|measurement|parameters?|length|height|width)\s+)?(?:intervals?|ranges?))'
    r'(?:\s*[（(][a-z°/%℃0-9^]{1,12}[)）])?', re.I)
_TABLE_INTERVAL_CELL = re.compile(r'\[\s*(\d{1,8})\s*[,，]\s*(\d{1,8})\s*\]')
_TABLE_OPEN_INTERVAL = re.compile(r'(?:[≤≥<>]|[<>]=)\s*\d{1,8}(?:\.\d+)?')
_DEFECT_SUMMARY_HEADER = re.compile(
    r'(?:缺陷|故障|问题|异常)\s*(?:摘要|描述|明细|记录|标题)|'
    r'(?:defect|issue|fault|bug)\s+(?:summary|description|title)', re.I)
_DEFECT_RECORD_CODE = re.compile(
    r'\s*\[[A-Z][A-Z0-9_-]{1,15}\]\s*(?P<code>\[0\d{2,7}\])(?=\s*[^\W\d_])')


def _overlaps_row(cell: Line, other: Line) -> bool:
    y0, y1 = cell.bbox[1], cell.bbox[3]
    return min(y1, other.bbox[3]) - max(y0, other.bbox[1]) >= (y1 - y0) / 2


def _table_interval_lines(body: list[Line]) -> set[Line]:
    """Exclude separately extracted data cells in a native numeric-interval column."""
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    result = set()
    for page_lines in by_page.values():
        headers = [line for line in page_lines if _TABLE_INTERVAL_HEADER.fullmatch(line.text.strip())]
        if not headers:
            continue
        intervals = []
        for line in page_lines:
            matched = _TABLE_INTERVAL_CELL.fullmatch(line.text.strip().translate(_BRACKET_TRANSLATION))
            if ((matched and int(matched[1]) <= int(matched[2]) or _TABLE_OPEN_INTERVAL.fullmatch(line.text.strip()))
                    and not line.citation_links and not line.superscript_ranges):
                intervals.append(line)
        intervals.sort(key=lambda line: line.bbox[1])

        def has_neighbor(cell):
            return any((other.bbox[2] < cell.bbox[0] - 3 or other.bbox[0] > cell.bbox[2] + 3)
                       and _overlaps_row(cell, other)
                       for other in page_lines)

        for header in headers:
            if not has_neighbor(header):
                continue
            x0, y0, x1, y1 = header.bbox
            height = y1 - y0
            top, column = y0, []
            for cell in intervals:
                left, y, right, _ = cell.bbox
                if y <= top or abs(left + right - x0 - x1) > 2 * height:
                    continue
                if y - top > 3.5 * height or not has_neighbor(cell):
                    break
                column.append(cell)
                top = y
            if len(column) >= 2:
                result.update(cell for cell in column if not _TABLE_OPEN_INTERVAL.fullmatch(cell.text.strip()))
    return result


def _defect_record_code_spans(body: list[Line]) -> dict[Line, tuple[int, int]]:
    """Recognize tagged issue codes in a numbered table without excluding the whole cell."""
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    result = {}
    for page_lines in by_page.values():
        candidates = {line: match.span('code') for line in page_lines
                      if (match := _DEFECT_RECORD_CODE.match(line.text.translate(_BRACKET_TRANSLATION)))}
        if not candidates:
            continue
        headers = [line for line in page_lines if _DEFECT_SUMMARY_HEADER.fullmatch(line.text.strip())]
        row_numbers = [line for line in page_lines if re.fullmatch(r'\d{1,6}', line.text.strip())]
        for header in headers:
            x0, top, _, bottom = header.bbox
            height = bottom - top
            aligned = sorted((line for line in page_lines if line.bbox[1] > top
                              and abs(line.bbox[0] - x0) <= height / 2), key=lambda line: line.bbox[1])
            column = []
            for line in aligned:
                gap = line.bbox[1] - top
                if gap > 3 * height:
                    break
                if any(index.bbox[2] <= line.bbox[0] - 3 and _overlaps_row(line, index) for index in row_numbers):
                    column.append(line)
                elif not column or gap > 1.5 * height:
                    break
                # A wrapped description can continue without an index.
                # Only its numbered row may contribute a record code.
                top = line.bbox[1]
            if len(column) < 2:
                continue
            for line in column:
                if (span := candidates.get(line)) and not any(start < span[1] and end > span[0]
                        for start, end in (*line.citation_links, *line.superscript_ranges)):
                    result[line] = span
    return result


def _period_citation_numbers(line: Line, labels: set[int]) -> set[int]:
    """Recover existing references from a clearly citation-like period-space list.

    This only supplies rule24 evidence. Periods remain outside the ordinary
    citation grammar, so decimal/section syntax cannot create rule22 findings.
    """
    found = set()
    for match in re.finditer(r'[\[［]([1-9]\d*(?:\.[^\S\r\n]+[1-9]\d*)+)[\]］]', line.text):
        numbers = [int(part.strip()) for part in match.group(1).split('.')]
        if not set(numbers) <= labels or len(set(numbers)) != len(numbers):
            continue
        before, after = line.text[:match.start()], line.text[match.end():]
        # Positive context is required even when every integer is a reference
        # label: standalone vectors and section identifiers can share them.
        explicit = re.search(r'(?:文献|参见|引用|另见|\b(?:references?|refs?\.?))\s*$', before, re.I)
        caption = (re.match(r'^\s*(?:fig(?:ure)?\.?|table|图|表)\s*\d+(?:[.．-]\d+)*'
                            r'\s*[:：]?\s*[A-Za-z\u4e00-\u9fff]', before, re.I)
                   and re.fullmatch(r'\s*[.。;；]?\s*', after))
        if not explicit and not caption:
            continue
        if re.search(r'(?:\b(?:vectors?|arrays?|matri(?:x|ces)|tensors?|shapes?|dimensions?|'
                     r'ranges?|intervals?|data|values?|sections?|chapters?)\b|'
                     r'向量|数组|矩阵|张量|维度|维数|尺寸|形状|范围|区间|取值|数值|章节|小节|[=∈∉←{}])',
                     before, re.I) or re.match(r'\s*[=∈∉←]', after):
            continue
        if _numeric_bracket_is_data(line.text, match, numbers, max(labels),
                                    _marker_size_ratio(line, match), None):
            continue
        found.update(numbers)
    return found


def _rules_22_24(body: list[Line], entries: list[tuple[int, Line]]) -> tuple[dict, dict]:
    if len(entries) < 2:
        reason = '未可靠识别编号参考文献表'
        return _result(reason=reason), _result(reason=reason)
    labels = {number for number, _ in entries}
    data_lines = _diagram_dimension_lines(body) | _table_interval_lines(body) | _chart_quantity_lines(body)
    reference_body = [line for line in body if line not in data_lines]
    record_codes = _defect_record_code_spans(reference_body)
    citation_style = _body_citation_style(reference_body, labels, record_codes)
    citations = set()
    missing_targets = []
    occurrences = ((line, number, marker, span, ())
                   for line in reference_body
                   for number, marker, span in _citation_numbers(line, max(labels), citation_style))
    wrapped = (item for item in _continued_citations(body, max(labels), citation_style)
               if not data_lines.intersection(item[4]))
    page_wrapped = _cross_page_citations(reference_body, max(labels), citation_style)
    for line, number, marker, text_range, parts in [*occurrences, *wrapped, *page_wrapped]:
        if not parts and tuple(text_range) == record_codes.get(line):
            continue
        citations.add(number)
        if number not in labels:
            # The marker can contain other references whose entries did match.
            # Keep the original span as evidence and name the missing target.
            target = marker if re.fullmatch(r'[\[［]\s*\d+\s*[\]］]', marker) else f'[{number}]'
            finding = _finding(22, line, f'正文引用 {target} 无对应参考文献',
                               token=str(number), text_range=text_range)
            if parts:
                rects = [_finding(22, part, '')['location']['bounding_rect'] for part in parts]
                finding['location']['rects'] = rects
                finding['location']['bounding_rect'] = {
                    **rects[0],
                    'x1': min(rect['x1'] for rect in rects),
                    'y1': min(rect['y1'] for rect in rects),
                    'x2': max(rect['x2'] for rect in rects),
                    'y2': max(rect['y2'] for rect in rects),
                }
                finding['bbox'] = [finding['location']['bounding_rect'][key]
                                   for key in ('x1', 'y1', 'x2', 'y2')]
                finding['text_excerpt'] = ' '.join(part.text for part in parts)[:220]
                finding['location']['text_excerpt'] = finding['text_excerpt']
            missing_targets.append(finding)
    for line in reference_body:
        citations.update(_period_citation_numbers(line, labels))
    uncited = [_finding(24, line, f'参考文献 [{number}] 未在全文引用', token=str(number))
               for number, line in entries if number not in citations]
    return _result(missing_targets), _result(uncited)


def _toc_heading_text(line: Line) -> str:
    prefix = _TOC_CHAPTER_PREFIX.match(line.text)
    if prefix and _TOC_CHAPTER_PREFIX.match(line.text, prefix.end()):
        # Some PDFs store a tiny duplicate chapter label before the visible heading.
        ratio = _marker_size_ratio(line, prefix)
        if ratio is not None and ratio <= .2:
            return line.text[prefix.end():]
    return line.text


def _heading_candidates(body: list[Line]) -> dict[str, dict[int, float]]:
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    normal_heights = [line.bbox[3] - line.bbox[1] for line in body
                      if line.bbox[1] < line.page_height * .85
                      and 6 <= line.bbox[3] - line.bbox[1] <= 30]
    typical_height = median(normal_heights) if normal_heights else 12
    candidates = {}
    for page, page_lines in by_page.items():
        for i, line in enumerate(page_lines):
            if line.bbox[1] > line.page_height * .9 or re.match(r'^\s*§', line.text):
                continue
            heading_text = _toc_heading_text(line)
            for width in (1, 2, 3):
                seq = page_lines[i:i + width]
                if len(seq) != width or any(seq[j].bbox[1] - seq[j - 1].bbox[1] > 45 for j in range(1, len(seq))):
                    break
                if any(not _compact(item.text) for item in seq):
                    continue  # math glyphs or ornament marks cannot extend a heading
                chapter_like = re.match(r'^\s*(?:第\s*[\d一二三四五六七八九十]+\s*章|\d+\s+)', heading_text)
                title_height = max(item.bbox[3] - item.bbox[1] for item in seq)
                if title_height > typical_height * 2.5:
                    continue  # corrupted merged text boxes are not reliable headings
                if chapter_like and line.bbox[1] > line.page_height * .28:
                    if title_height < typical_height * 1.2:
                        continue
                key = _compact(heading_text + ''.join(item.text for item in seq[1:]))
                if 2 <= len(key) <= 110:
                    score = title_height / max(typical_height, 1) + (0.25 if chapter_like and line.bbox[1] < line.page_height * .28 else 0)
                    scores = candidates.setdefault(key, {})
                    scores[page] = max(scores.get(page, 0), score)
    return candidates


def _printed_page_numbers(body: list[Line]) -> dict[int, int]:
    """Read a standalone page number from the centered bottom margin."""
    candidates = defaultdict(set)
    by_page = defaultdict(list)
    for line in body:
        by_page[line.page].append(line)
    for line in body:
        text = line.text.strip()
        if (re.fullmatch(r'\d{1,4}', text)
                and line.bbox[1] >= line.page_height * .85
                and line.page_width * .35 <= line.bbox[0] <= line.page_width * .65
                and not any(other != line and other.bbox[2] - other.bbox[0] >= 5
                            and _overlaps_row(line, other) for other in by_page[line.page])):
            candidates[line.page].add(int(text))
    return {page: next(iter(numbers)) for page, numbers in candidates.items()
            if len(numbers) == 1}


def _repeated_toc_matches(positions: list[int], pages: list[int],
                          anchors: dict[int, int]) -> dict[int, int]:
    """Resolve only the occurrences fixed by source order and neighboring headings."""
    anchor_positions = sorted(anchors)
    choices = []
    for position in positions:
        following = bisect_left(anchor_positions, position)
        lower = anchors[anchor_positions[following - 1]] if following else 0
        upper = anchors[anchor_positions[following]] if following < len(anchor_positions) else float('inf')
        choices.append([page for page in pages if lower <= page <= upper])

    def in_order(options, prior, pick):
        sequence = []
        for candidates in options:
            page = pick(candidates, prior)
            if page is None:
                return []
            sequence.append(page)
            prior = page
        return sequence

    # A page is determined only if it is the same in the earliest and latest
    # strictly ordered assignments. The TOC's claimed numbers never select it.
    earliest = in_order(choices, 0, lambda options, prior: next((p for p in options if p > prior), None))
    latest = in_order(reversed(choices), float('inf'),
                      lambda options, prior: next((p for p in reversed(options) if p < prior), None))
    return {position: first for position, first, last in zip(positions, earliest, reversed(latest))
            if first == last}


def _rule_28(lines: list[Line], toc_pages: set[int], body: list[Line]) -> dict:
    entries = []
    titles_by_section = defaultdict(set)
    by_page = defaultdict(list)
    for line in lines:
        if line.page in toc_pages:
            by_page[line.page].append(line)
    rows = [line for page_lines in by_page.values()
            for line in sorted([*_visual_rows(page_lines), *_detached_toc_rows(page_lines)],
                               key=lambda item: item.bbox[1])]
    for line in rows:
        match = _TOC_ENTRY.match(line.text)
        if match and (title := _TOC_HEADING.match(match.group(1).strip())):
            heading = _compact(match.group(1))
            if len(heading) >= 2:
                number = title['section']
                section = tuple(re.split(r'[.．]', number)) if number else ()
                if section:
                    titles_by_section[section].add(heading)
                entries.append((heading, int(match.group(2)), line, section))
    if len(entries) < 5:
        return _result(reason='未可靠识别至少五条目录页码')
    headings = _heading_candidates(body)
    counts = Counter((heading, section) for heading, _, _, section in entries)
    repeated = defaultdict(list)
    resolved = {}
    anchors = {}
    for position, (heading, _, entry, section) in enumerate(entries):
        pages = dict(headings.get(heading, {}))
        # A page link disambiguates only when the destination also carries an
        # exact title match. A hyperlink alone does not prove a heading or page number.
        if len(entry.navigation_targets) == 1 and entry.navigation_targets[0] in pages:
            resolved[position] = anchors[position] = entry.navigation_targets[0]
            continue
        if counts[heading, section] > 1:
            repeated[heading, section].append(position)
            continue
        if len(pages) == 1:
            anchors[position] = next(iter(pages))
        if not pages:
            for key, choices in headings.items():
                if len(heading) >= 4 and key.startswith(heading) and len(key) - len(heading) <= 12:
                    for page, score in choices.items():
                        pages[page] = max(pages.get(page, 0), score)
        parent_titles = titles_by_section.get(section[:-1], ())
        if len(pages) > 1 and len(parent_titles) == 1:
            parent_pages = headings.get(next(iter(parent_titles)), {})
            if len(parent_pages) == 1:
                # A uniquely located parent bounds its subsections. Earlier copies
                # in tables and prose cannot be their actual heading positions.
                parent_page = next(iter(parent_pages))
                pages = {page: score for page, score in pages.items() if page >= parent_page}
        if pages:
            best_score = max(pages.values())
            # A true chapter heading is normally its first strong occurrence;
            # subsequent running headers repeat the same words on later pages.
            best_page = min(page for page, score in pages.items()
                            if score >= best_score * .8)
            resolved[position] = best_page
    for (heading, _), positions in repeated.items():
        pages = headings.get(heading, {})
        if pages:
            strongest = max(pages.values()) * .8
            candidates = sorted(page for page, score in pages.items() if score >= strongest)
            resolved.update(_repeated_toc_matches(positions, candidates, anchors))
    matches = [(entries[position][1], page, entries[position][2])
               for position, page in sorted(resolved.items())]
    if len(matches) < 5:
        return _result(reason='目录与正文匹配的标题不足五条')
    printed = _printed_page_numbers(body)
    printed_matches = sum(physical in printed for _, physical, _ in matches)
    offsets = Counter(physical - shown for shown, physical, _ in matches)
    offset, support = offsets.most_common(1)[0]
    # A dense group of subsections on one page cannot establish a numbering
    # scheme. When substantial groups on different pages support two offsets,
    # independent printed page numbers are required for a finding.
    pages_by_offset = defaultdict(set)
    for shown, physical, _ in matches:
        pages_by_offset[physical - shown].add(physical)
    matched_pages = {physical for _, physical, _ in matches}
    competing_offset = any(other != offset and len(pages) >= max(3, len(matched_pages) * .2)
                           for other, pages in pages_by_offset.items())
    offset_reliable = support >= max(3, int(len(matches) * .6)) and not competing_offset
    if printed_matches < 5 and not offset_reliable:
        return _result(reason='未可靠识别正文印刷页码或目录物理页偏移')
    findings = []
    for shown, physical, line in matches:
        if physical in printed:
            actual = printed[physical]
        elif offset_reliable:
            actual = physical - offset
        else:
            continue
        if shown != actual:
            findings.append(_finding(28, line, f'目录页码 {shown} 与正文实际页码 {actual} 不一致',
                                     token=str(shown), actual_page=actual, body_pdf_page=physical))
    return _result(findings)


def _citation_scope(ordered: list[Line], toc_pages: set[int], ref_start: int | None) -> list[Line]:
    ref_first, ref_last = _reference_bounds(ordered, ref_start)
    scope = []
    in_academic_outputs = False
    for index, line in enumerate(ordered):
        if index >= ref_last and _ACADEMIC_OUTPUT_HEADING.match(_heading(line.text)):
            in_academic_outputs = True
        if ref_first <= index < ref_last or line.page in toc_pages:
            continue
        if in_academic_outputs and _OUTPUT_LABEL.match(line.text):
            continue
        scope.append(line)
    return scope


def reference_usage_context(lines: list[Line], reference_number: int,
                            page_count: int | None = None, *, blank_pages: set[int] | None = None) -> dict:
    """Recheck an old finding using exactly the detector's citation grammar/scope."""
    if type(reference_number) is not int or reference_number < 1:
        raise ValueError('reference_number must be a positive integer')
    ordered = sorted(lines, key=lambda line: line.page)
    page_count = page_count or max((line.page for line in ordered), default=0)
    toc_pages = _toc_pages(ordered, page_count)
    body_start = _body_start(ordered, toc_pages)
    ref_start = _reference_start(ordered, body_start, page_count)
    entries = _references(ordered, ref_start)
    targets = [line for number, line in entries if number == reference_number]
    result = {'reference_number': reference_number, 'status': 'unverified',
              'pdf_pages': page_count, 'bibliography_entries': len(entries)}
    if len(entries) < 2 or len(targets) != 1:
        return {**result, 'reason': '未可靠识别唯一的目标参考文献条目'}
    scope = _citation_scope(ordered, toc_pages, ref_start)
    unused = _rules_22_24(scope, entries)[1]['findings']
    uncited = any(finding['token'] == str(reference_number) for finding in unused)
    ref_first, ref_end = _reference_bounds(ordered, ref_start)
    body = [line for line in ordered[:ref_first]
            if line.page >= body_start and line.page not in toc_pages]
    readable_pages = {line.page for line in body
                      if line.bbox[1] >= line.page_height * .10
                      and line.bbox[3] <= line.page_height * .90
                      and not _CHAPTER.match(line.text)
                      and not re.search(r'大学.*学位论文|university.*(?:thesis|dissertation)', line.text, re.I)
                      and len(re.findall(r'[A-Za-z\u4e00-\u9fff]', line.text)) >= 12}
    # A running header before the bibliography heading does not turn its page
    # back into a body page; substantive text before that heading does.
    body_pages = set(range(body_start, ref_start)) | (readable_pages & {ref_start})
    # Only the PDF extractor can establish that a page has no content objects.
    # An absent text layer alone must never be treated as an empty page.
    excluded_blank_pages = body_pages & (blank_pages or set())
    unreadable = sorted(body_pages - toc_pages - readable_pages - excluded_blank_pages)
    if uncited and (not readable_pages or unreadable):
        return {**result, 'reason': '部分正文页未提取到足够可核验的文本，不能据此确认无引用',
                'unreadable_body_pages': unreadable}
    target = targets[0]
    start = ordered.index(target)
    following_entries = {line for _, line in entries if line != target}
    end = next((index for index in range(start + 1, ref_end)
                if ordered[index] in following_entries), ref_end)
    entry_lines = [line.text for line in ordered[start:end]
                   if not re.fullmatch(r'\d+', _heading(line.text)) and not is_bibliography_heading(line.text)]
    full_entry = '\n'.join(entry_lines)
    return {**result, 'status': 'verified_uncited' if uncited else 'citation_found',
            'citation_found': not uncited, 'scope_pages': sorted({line.page for line in scope}),
            'scope_line_count': len(scope), 'excluded_toc_pages': sorted(toc_pages),
            **({'excluded_blank_pages': sorted(excluded_blank_pages)} if excluded_blank_pages else {}),
            'entry_page': target.page, 'entry_text': full_entry[:3000],
            'entry_truncated': len(full_entry) > 3000,
            'scope': 'PDF文本引注；排除目录、参考文献表及成果列表自身编号，保留附录等其余内容；与规则24使用同一解析器。'}


def detect_lines(lines: list[Line], selected_rules=RULES, page_count: int | None = None) -> dict:
    selected = tuple(dict.fromkeys(int(rule) for rule in selected_rules))
    invalid = set(selected) - set(RULES)
    if invalid:
        raise ValueError(f'未知规则: {sorted(invalid)}')
    page_count = page_count or max((line.page for line in lines), default=0)
    ordered = sorted(lines, key=lambda line: line.page)  # retain PDF reading order within a page
    toc_pages = _toc_pages(ordered, page_count)
    body_start = _body_start(ordered, toc_pages)
    ref_start = _reference_start(ordered, body_start, page_count)
    body = _body_lines(ordered, body_start, ref_start, toc_pages)
    results = {}
    if 6 in selected:
        results['6'] = _rule_6(_abstract_lines(ordered, body_start), body)
    if 18 in selected:
        results['18'] = _rule_18(body)
    if 22 in selected or 24 in selected:
        entries = _references(ordered, ref_start)
        if not entries and _has_unnumbered_bibliography(ordered, body_start, toc_pages):
            for rule in (22, 24):
                if rule in selected:
                    results[str(rule)] = {'status': 'completed', 'outcome': 'not_applicable',
                                          'reason': '参考文献条目无序号。', 'findings': []}
        else:
            citation_scope = _citation_scope(ordered, toc_pages, ref_start)
            for rule, result in zip((22, 24), _rules_22_24(citation_scope, entries)):
                if rule in selected:
                    results[str(rule)] = result
    if 28 in selected:
        toc_body = [line for line in ordered if line.page > max(toc_pages, default=0)
                    and line.page not in toc_pages]
        results['28'] = _rule_28(ordered, toc_pages, toc_body)
    return results


def detect_pdf(pdf_path: Path, selected_rules=RULES) -> dict:
    lines, pages = extract_lines(Path(pdf_path))
    return {'pdf': str(pdf_path), 'pages': pages,
            'rules': detect_lines(lines, selected_rules, pages)}


def main() -> None:
    parser = argparse.ArgumentParser(description='本地 PDF 五规则检测器')
    parser.add_argument('--pdf', type=Path, required=True)
    parser.add_argument('--rule', action='append', type=int, choices=RULES)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    # MuPDF diagnostics can be printed on stdout and corrupt the JSON protocol.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    result = detect_pdf(args.pdf, args.rule or RULES)
    diagnostics = pymupdf.TOOLS.mupdf_warnings()
    if diagnostics:
        print(diagnostics, file=sys.stderr)
    serialized = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding='utf-8')
    else:
        print(serialized)


if __name__ == '__main__':
    main()
