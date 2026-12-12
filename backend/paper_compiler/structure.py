"""Source-level structural grammar; this runs before any typed Paper is built."""
import re
import unicodedata
from statistics import median

_NUMBER = re.compile(r'^(?:第\s*[一二三四五六七八九十百\d\s]+[章篇节]|[ivxlcdm]+\.\s*|\d+(?:[.．]\d+)*[.．、]?)[\s:：-]*', re.I)
_ROMAN_NUMBER = r'(?=[ivxlcdm])m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})'
_ENGLISH_CHAPTER_PREFIX = re.compile(
    rf'^chapter\s+(?P<number>\d+|{_ROMAN_NUMBER})(?=$|[\s:：\-–—]|[.．](?!\d))'
    r'(?:\s*[:：\-–—.．]\s*|\s+)?', re.I)
_INTRO = re.compile(r'^(?:(?:绪论|绪言|引言|引论|导论)(?:[与和及](?:研究设计|研究背景|研究框架))?|简介|introduction(?:\s+and\s+(?:background|contextualization|thesis\s+overview|literature\s+review))?)$', re.I)
_PREFACE_CHAPTER = re.compile(r'^第\s*[一1]\s*章[\s:：-]*前\s*言$')
_CONCLUSION_COMPOSITE_TITLES = (
    r'(?:讨论[与和及](?:全文)?总结|(?:研究)?结论[与和及](?:相关|政策)建议|'
    r'(?:总|全文)?讨论[与和及]结论|'
    r'(?:主要|研究)?结论[与和及](?:(?:政策|管理|实践|理论)?启示)|'
    r'(?:主要|研究)?结论[、及与和](?:(?:主要)?创新点|(?:政策|管理|实践|理论)?启示|(?:政策|对策)建议)[与和及](?:未来)?展望|'
    r'(?:主要|研究)?结论[与和及]对策建议|(?:主要|研究)?结论[、与和及](?:适用(?:范围|条件|边界)|研究局限)[与和及](?:未来|研究)?展望|'
    r'(?:总体|综合|全文|总)讨论[与和及](?:研究|未来)?展望|'
    r'conclusions?\s*,\s*contributions?\s*,?\s+and\s+(?:outlook|future\s+(?:work|research))|'
    r'conclusions?\s*,\s*recommendations?\s*,?\s+and\s+(?:outlook|future\s+(?:work|research))|'
    r'discussion\s+and\s+conclusions?|discussion\s*,\s*conclusions?\s*,?\s+and\s+policy\s+recommendations?)'
)
_CONCLUSION = re.compile(rf'^(?:(?:课题|全文|研究(?:成果)?|工作|论文)?(?:总结|结论)(?:[与和及](?:(?:未来)?(?:展望|工作|建议|讨论)|(?:研究|后续|(?:未来)?工作)展望))?|总结展望|结论及建议|结语|结束语|conclusions?(?:\s+and\s+(?:future\s+(?:work|directions|research|prospects)|discussion|outlook))?|thesis\s+conclusions?|concluding\s+remarks|summary(?:\s+and\s+(?:future\s+(?:work|prospects)|outlook|conclusions?))?|{_CONCLUSION_COMPOSITE_TITLES})$', re.I)
_BODY = re.compile(r'^(?:相关工作|研究方法|方法|实验(?:评估|结果|分析)?|结果(?:与讨论)?|背景|related\s+work|background|methods?|methodology|experiments?(?:\s+and\s+evaluation)?|evaluation|results?(?:\s+and\s+discussion)?|discussion)$', re.I)
_LEADER = re.compile(r'(?:\.\s*){3,}|…|·{3,}')
_BARE_CHAPTER = re.compile(r'^第\s*[一二三四五六七八九十百\d\s]+章$')
_BIBLIOGRAPHY_TITLE = re.compile(
    r'(?:references|bibliography|(?:参考文献|參考文獻)'
    r'(?:[:/·—-]?(?:references?|bibliography)|\((?:references?|bibliography)\))?)$', re.I)


def strip_duplicate_chapter_prefix(text):
    """Keep a single chapter prefix when the PDF repeats the chapter label."""
    chapter = re.match(r'^第\s*[一二三四五六七八九十百\d\s]+章[\s:：-]*', text)
    if chapter and re.match(r'第\s*[一二三四五六七八九十百\d\s]+章', text[chapter.end():]):
        return text[chapter.end():]
    return text


def english_chapter_prefix(text):
    """Recognize an English top-level chapter label with Arabic or Roman numbering."""
    return _ENGLISH_CHAPTER_PREFIX.match(text)


def _is_bare_chapter_heading(text):
    return bool(_BARE_CHAPTER.fullmatch(text) or
                ((chapter := english_chapter_prefix(text)) and chapter.end() == len(text)))


def unnumbered_section_title(text):
    title = unicodedata.normalize('NFKC', text).strip()
    if chapter := english_chapter_prefix(title):
        return title[chapter.end():].strip()
    return _NUMBER.sub('', strip_duplicate_chapter_prefix(title)).strip()


def is_conclusion_heading(text):
    title = unnumbered_section_title(text)
    if re.search(r'[\u3400-\u9fff]', title):
        title = re.sub(r'\s+', '', title)
    return bool(_CONCLUSION.fullmatch(title))


def is_numbered_preface_heading(text):
    """Distinguish a documented first chapter from an unnumbered preface."""
    return bool(_PREFACE_CHAPTER.fullmatch(unicodedata.normalize('NFKC', text).strip()))


def is_contents_heading(text):
    title = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()
    return title in {'目录', '目次', 'contents', 'tableofcontents', 'listofcontents'}


def is_bibliography_heading(text):
    title = re.sub(r'\s+', '', unnumbered_section_title(text)).removesuffix(':')
    return bool(_BIBLIOGRAPHY_TITLE.fullmatch(title))


def _standalone_reference_heading(row, rows):
    """Keep whole native heading lines, including split bilingual titles."""
    box = row.get('bbox')
    if not box:
        return True
    fragments = [row]
    for other in rows:
        if other is row or not (peer := other.get('bbox')):
            continue
        tolerance = max(2, min(box[3] - box[1], peer[3] - peer[1]) * .22)
        if (min(abs(box[1] - peer[1]), abs(box[3] - peer[3])) <= tolerance
                and max(box[0], peer[0]) >= min(box[2], peer[2]) - 1):
            fragments.append(other)
    return len(fragments) == 1 or is_bibliography_heading(' '.join(
        fragment['text'] for fragment in sorted(fragments, key=lambda item: item['bbox'][0])))


def section_display_name(name, profile):
    """Keep internal grammar keys stable while naming abstract languages clearly."""
    if name == '英文摘要':
        return '英文摘要（Abstract）'
    if name == '摘要' and profile in {'chinese-thesis', 'english-thesis'}:
        return '中文摘要'
    return name


def _section_key(text):
    if chapter := english_chapter_prefix(text):
        return 'chapter', 'chapter' + chapter['number'].lower(), 1
    chapter = re.match(r'^第\s*[一二三四五六七八九十百\d\s]+章', text)
    if chapter:
        return 'chapter', re.sub(r'\s+', '', chapter[0]).lower(), 1
    section = re.match(r'^(\d+(?:\.\d+)*|[ivxlcdm]+\.)(?:\s|[.、]|$)', text, re.I)
    if section:
        number = section[1].rstrip('.')
        return 'section', number.lower(), number.count('.') + 1
    return None


def _wrapped_conclusion_title(page, line, following, normal_size):
    size = line.get('font_size', 0)
    box, below = line.get('bbox'), following.get('bbox')
    if (size <= normal_size * 1.15 or not box or not below
            or box[1] >= page.get('height', 842) / 3
            or not .95 * size <= following.get('font_size', 0) <= 1.05 * size
            # Font ascenders and descenders can make adjacent text boxes overlap.
            or not -.35 * size <= below[1] - box[3] <= size * .7):
        return None
    text = line['text'].strip()
    if not english_chapter_prefix(text):
        return None
    same_left = abs(box[0] - below[0]) <= size * .3
    same_center = abs((box[0] + box[2]) - (below[0] + below[2])) <= size * .6
    if same_left or same_center:
        combined = text + ' ' + following['text'].strip()
        if is_conclusion_heading(combined):
            return combined
    return None


def _split_numbered_introduction(page, line, right, normal_size):
    """Restore a short Chinese heading when the final glyph has a separate text box."""
    text, tail = line['text'].strip(), right['text'].strip()
    box, other = line.get('bbox'), right.get('bbox')
    size, other_size = line.get('font_size', 0), right.get('font_size', 0)
    if (not box or not other or not normal_size or size <= normal_size * 1.15
            or not .9 * size <= other_size <= 1.1 * size
            or box[1] >= page.get('height', 842) * .25
            or abs(box[1] - other[1]) > size * .3
            or not 0 <= other[0] - box[2] <= size * 1.5
            or not _BARE_CHAPTER.fullmatch(text[:-1].strip())
            or not re.fullmatch(r'[\u3400-\u9fff]', tail)):
        return None
    combined = text + tail
    return combined if _INTRO.fullmatch(unnumbered_section_title(combined)) else None


def _rows(page, *, with_source=False):
    lines = page.get('lines', [])
    normal_size = median([line['font_size'] for line in lines if line.get('font_size', 0) > 0] or [0])
    values = []
    for index, line in enumerate(lines):
        text = line['text'].strip()
        if _is_bare_chapter_heading(text) and line.get('bbox'):
            for right in lines[index + 1:index + 5]:
                other = right['text'].strip()
                if not other or len(other) > 80 or not right.get('bbox'):
                    continue
                a, b = line['bbox'], right['bbox']
                size, other_size = line.get('font_size', 0), right.get('font_size', 0)
                peer_style = not size or not other_size or .9 <= other_size / size <= 1.1
                # CJK/Latin fonts can report different ascents on one baseline.
                same_row = (abs(a[1] - b[1]) <= max(3, size * .3, other_size * .3)
                            and 0 <= b[0] - a[2] <= 150)
                next_row = 0 <= b[1] - a[3] <= max(24, size * 1.6)
                # Some English thesis designs print the chapter number above
                # a larger title. Both must stand out from the page's prose.
                stacked_english_title = (text.lower().startswith('chapter') and normal_size
                                         and size > normal_size * 1.3 and size <= other_size <= size * 1.35
                                         and abs(a[0] - b[0]) <= size * .3
                                         and 0 < b[1] - a[3] <= size * 2.5)
                if ((peer_style and (same_row or next_row)) or stacked_english_title) and not _LEADER.search(other):
                    text += ' ' + other
                    break
        elif index + 1 < len(lines):
            following = lines[index + 1]
            text = (_split_numbered_introduction(page, line, following, normal_size)
                    or _wrapped_conclusion_title(page, line, following, normal_size)
                    or text)
        if text:
            values.append((index, text))
    # Join positioned short glyphs once, rather than generating overlapping
    # 摘/要 or 关/键/词 pairs that could masquerade as keyword values.
    groups = []
    for index, line in enumerate(lines):
        short = re.sub(r'\s+', '', line['text'])
        joined = ''.join(item['text'] for _, item in groups[-1]) + line['text'] if groups else ''
        keyword_tail = bool(re.match(r'^(?:关\s*键\s*[词字]|key\s*words?\b|index\s+terms\b)', joined, re.I))
        if not (line.get('bbox') and (0 < len(short) <= 2 or short.lower() in {'key', 'index'} or keyword_tail)):
            continue
        box = line['bbox']
        if groups and abs(groups[-1][-1][1]['bbox'][1] - box[1]) <= 3 and 0 <= box[0] - groups[-1][-1][1]['bbox'][2] <= 50:
            groups[-1].append((index, line))
        else:
            groups.append([(index, line)])
    for group in groups:
        if len(group) > 1:
            indices = {index for index, _ in group}
            values = [(index, text) for index, text in values if index not in indices]
            values.append((group[0][0], ''.join(line['text'] for _, line in group)))
    normalized = [{**lines[index], 'text': unicodedata.normalize('NFKC', text).strip()}
                  for index, text in sorted(values, key=lambda value: value[0])]
    return normalized if with_source else [line['text'] for line in normalized]


def _grammar_rows(pages):
    """Exclude corroborated running headers from core-section evidence.

    Some templates place headers well below the physical page edge. Require the
    same short section label, position and normal text size on three pages;
    prominent chapter titles therefore remain independent source evidence.
    """
    observed = [_rows(page, with_source=True) for page in pages]
    groups = {}
    for index, (page, rows) in enumerate(zip(pages, observed)):
        sizes = [row['font_size'] for row in rows if row.get('font_size', 0) > 0]
        normal_size = median(sizes) if sizes else 0
        for order, row in enumerate(rows):
            box, size = row.get('bbox'), row.get('font_size', 0)
            if (not box or not normal_size or not size or size > normal_size * 1.05
                    or box[1] >= page.get('height', 842) * .15 or len(row['text']) > 120):
                continue
            text = re.sub(r'\s+', '', row['text']).lower()
            heading = unnumbered_section_title(row['text'])
            key = _section_key(row['text'])
            if not ((key and key[0] == 'chapter')
                    or _INTRO.fullmatch(heading) or _BODY.fullmatch(heading) or is_conclusion_heading(row['text'])
                    or is_bibliography_heading(row['text'])
                    or is_contents_heading(text) or text in {'摘要', '中文摘要', '英文摘要', 'abstract'}):
                continue
            matches = groups.setdefault(text, [])
            group = next((group for group in matches
                          if abs(group['box'][0] - box[0]) <= 3
                          and abs(group['box'][1] - box[1]) <= 3
                          and abs(group['size'] - size) <= .5), None)
            if group is None:
                group = {'box': box, 'size': size, 'rows': []}
                matches.append(group)
            group['rows'].append((index, order))
    headers = {key for matches in groups.values() for group in matches
               if len({index for index, _ in group['rows']}) >= 3
               for key in group['rows']}
    return [[row for order, row in enumerate(rows) if (index, order) not in headers]
            for index, rows in enumerate(observed)]


def _contents_page(page):
    """Require a contents title or several title/leader/page-number entries.

    Repeated ellipses in code and diagrams are not contents entries. PDF text
    extraction may split a real entry's title, leaders and page number, so also
    examine fragments sharing a physical baseline.
    """
    rows = _rows(page, with_source=True)
    if any(is_contents_heading(row['text']) for row in rows):
        return True
    if not any(_LEADER.search(row['text']) for row in rows):
        return False
    candidates = [row['text'] for row in rows]
    groups = []
    for row in sorted((row for row in rows if row.get('bbox')),
                      key=lambda row: (row['bbox'][1], row['bbox'][0])):
        box = row['bbox']
        group = next((items for items in reversed(groups)
                      if abs(items[0]['bbox'][1] - box[1]) <= 3
                      or abs(items[0]['bbox'][3] - box[3]) <= 3), None)
        if group is None:
            groups.append([row])
        else:
            group.append(row)
    candidates.extend(' '.join(row['text'] for row in sorted(group, key=lambda row: row['bbox'][0]))
                      for group in groups if len(group) > 1)
    entries = set()
    for text in candidates:
        start = 0
        for leader in _LEADER.finditer(text):
            title = text[start:leader.start()].strip()
            number = re.match(r'\s*(\d{1,4}|[ivxlcdm]{1,8})(?=\s|$)', text[leader.end():], re.I)
            start = leader.end() + (number.end() if number else 0)
            if (not number or len(re.findall(r'[\u3400-\u9fffA-Za-z]', title)) < 2
                    or re.search(r'[=<>%{}\[\];]', title)
                    or re.match(r'^(?:for|while|if|return)\b', title, re.I)):
                continue
            entries.add(re.sub(r'\s+', '', title + number[1]))
    return len(entries) >= 4


def has_bilingual_abstract_bodies(pages):
    """Recover paired abstracts whose titles do not identify their language.

    Require separate front-matter pages with substantial language-specific prose
    and matching keyword lines. Covers, contents and body quotations cannot
    provide the missing abstract merely by containing English text.
    """
    found = {'zh': set(), 'en': set()}
    for index, (page, rows) in enumerate(zip(pages, _grammar_rows(pages))):
        texts = [row['text'] for row in rows]
        compact = {re.sub(r'\s+', '', text).lower() for text in texts}
        if _contents_page(page):
            continue
        if any(_INTRO.fullmatch(unnumbered_section_title(text)) for text in texts):
            break
        if not compact & {'摘要', '中文摘要', '英文摘要', 'abstract'}:
            continue
        markers = [order for order, text in enumerate(texts)
                   if re.sub(r'\s+', '', text).lower() in {'摘要', '中文摘要', '英文摘要', 'abstract'}]
        for keyword, label in enumerate(texts):
            if not re.match(r'^(?:关键词|关键字|key\s*words?|index\s+terms)\s*[:：—–-]', label, re.I):
                continue
            start = max((marker for marker in markers if marker < keyword), default=-1)
            if start < 0:
                continue
            prose = '\n'.join(texts[start + 1:keyword])
            han = len(re.findall(r'[\u3400-\u9fff]', prose))
            words = len(re.findall(r'\b[A-Za-z]{2,}\b', prose))
            if han >= 80 and han >= words * 2 and re.match(r'^(?:关键词|关键字)', label):
                found['zh'].add(index)
            if words >= 60 and words >= han * 2 and re.match(r'^(?:key\s*words?|index\s+terms)', label, re.I):
                found['en'].add(index)
    return any(chinese != english for chinese in found['zh'] for english in found['en'])


def _image_abstract_section(pages, grammar_rows, start):
    '''Corroborate an English abstract after its completed Chinese counterpart.'''
    page = pages[start]
    width, height = page.get('width', 595), page.get('height', 842)
    first = next((row for row in grammar_rows[start] if (box := row.get('bbox'))
                  and height * .12 <= box[1] <= height * .35), None)
    if not first or not first.get('font_size') or len(re.findall(r'\b[A-Za-z]{2,}\b', first['text'])) < 5:
        return None
    size, first_box = first['font_size'], first['bbox']
    pictures = [box for box in page.get('images', [])
                if .10 * height <= box[1] < first_box[1]
                and .6 * size <= box[3] - box[1] <= 2.8 * size
                and 2.5 * size <= box[2] - box[0] <= 12 * size
                and (box[2] - box[0]) >= 2.2 * (box[3] - box[1])
                and 0 <= first_box[1] - box[3] <= 4 * size
                and abs((box[0] + box[2]) / 2 - width / 2) <= width * .08]
    if len(pictures) != 1:
        return None
    body = []
    for index in range(start, min(len(pages), start + 3)):
        if _contents_page(pages[index]):
            return None
        height = pages[index].get('height', 842)
        for row in grammar_rows[index]:
            text, box = row['text'], row.get('bbox')
            minimum_y = first_box[1] if index == start else height * .12
            if (not box or not minimum_y <= box[1] < height * .94
                    or re.fullmatch(r'[\d\sivxlcdm\-—–]+', text, re.I)):
                continue
            if keyword := re.fullmatch(r'(?:key\s*words?|index\s+terms)\s*[:：—–-]\s*(.+)', text, re.I):
                prose = '\n'.join(body)
                words = len(re.findall(r'\b[A-Za-z]{2,}\b', prose))
                han = len(re.findall(r'[\u3400-\u9fff]', prose))
                if words >= 60 and words > han * 2 and re.search(r'[.!?](?:\s|$)', prose) and re.search(r'[A-Za-z]', keyword[1]):
                    return {'status': 'complete', 'page_number': start + 1, 'has_keywords': True, 'issues': [],
                            'image_heading_bbox': pictures[0], 'first_prose_bbox': first_box,
                            'keyword_page_number': index + 1, 'keyword_bbox': box}
                return None
            if (re.match(r'^(?:abstract|摘要|英文摘要|中文摘要|关键词|关键字)\b', text, re.I)
                    or _INTRO.fullmatch(unnumbered_section_title(text))
                    or _section_key(text) and row.get('font_size', 0) > size * 1.15
                    or (row.get('is_heading') or row.get('font_size', 0) > size * 1.2) and len(text) < 70
                    or len(re.findall(r'[\u3400-\u9fff]', text)) > len(re.findall(r'\b[A-Za-z]{2,}\b', text)) * 2):
                return None
            body.append(text)
    return None


def abstract_sections(pages, profile):
    """Bound native abstract evidence before building any typed Paper nodes.

    Keywords close a thesis abstract; a later abstract/chapter cannot supply its
    missing tail. This checks structure, not prose length or semantic coverage.
    """
    sections = []
    current = None
    recovered_image_abstract = None
    scope = 0
    grammar_rows = _grammar_rows(pages)
    for index, (page, rows) in enumerate(zip(pages, grammar_rows)):
        texts = []
        for source in rows:
            if (texts and texts[-1]['text'].lower() in {'key', 'index'}
                    and re.match(r'^(?:words?|terms)\b', source['text'], re.I)):
                texts[-1]['text'] += ' ' + source['text']
            else:
                texts.append(source)
        contents_page = _contents_page(page)
        if contents_page and not any(is_contents_heading(row['text']) for row in texts):
            # A continuation contents page has no observable heading boundary.
            # A contents boundary closes any preceding fragment: its entries or
            # later loose keywords cannot complete an earlier truncated abstract.
            current = None
            scope += 1
            continue
        if (profile != 'research-article' and current and page.get('images')
                and current.get('keyword_page_index') == index - 1
                and current['keyword_language'] == 'zh'
                and _abstract_statuses([current], profile).get('摘要', {}).get('status') == 'complete'):
            recovered_image_abstract = _image_abstract_section(pages, grammar_rows, index)
        sizes = [row['font_size'] for row in texts if row.get('font_size', 0) > 0]
        normal_size = median(sizes) if sizes else 0
        for source in texts:
            text = source['text']
            compact = re.sub(r'\s+', '', text).lower()
            size, box = source.get('font_size', 0), source.get('bbox', [])
            if contents_page and is_contents_heading(text):
                if current and current.get('keyword_page_index') == index:
                    current['shared_contents_heading'] = {
                        'page_number': index + 1, 'bbox': box, 'text': text,
                    }
                current = None
                scope += 1
                break
            heading = unnumbered_section_title(text)
            chapter = english_chapter_prefix(text) or re.match(r'^第\s*[一二三四五六七八九十百\d\s]+章', text)
            # Preliminary review forms can yield heading-shaped table cells.
            # A body-size typed heading needs a page-opening position.
            typed_chapter = (source.get('is_heading') and size >= normal_size and box
                             and box[1] < page.get('height', 842) * .25)
            chapter_heading = (chapter and len(text) <= 100 and not re.search(r'[，。；;!?！？]', text)
                               and (_BODY.fullmatch(heading) or is_conclusion_heading(text)
                                    or typed_chapter or source.get('is_bold')
                                    or (normal_size and size > normal_size * 1.15)))
            if (compact in {'目录', '目次', 'contents', 'tableofcontents', '致谢', 'acknowledgements'}
                    or (compact in {'参考文献', 'references', 'bibliography'}
                        and _standalone_reference_heading(source, texts))
                    or _INTRO.fullmatch(heading)
                    or chapter_heading):
                return _abstract_statuses(sections, profile, recovered_image_abstract)
            title = re.match(r'^(摘要|中文摘要|英文摘要|abstract)(?:(?:\s*[:：—–-]\s*|\s+)(.*))?$', text, re.I)
            width, height = page.get('width', 595), page.get('height', 842)
            misspelled = (compact == 'abstrct' and box and normal_size and size >= normal_size * 1.08
                          and height * .1 <= box[1] <= height * .45
                          and abs((box[0] + box[2]) / 2 - width / 2) <= width * .08)
            if compact in {'摘要', '中文摘要', '英文摘要', 'abstract'} or misspelled:
                title = re.match(r'(.*)', 'abstract' if misspelled else compact)
            if title:
                width, height = page.get('width', 595), page.get('height', 842)
                # A running section label precedes a later, larger title on a
                # page shared by the last Chinese and first English abstract.
                if (current and index > current['page_index'] and box and size < normal_size * .85
                        and box[1] < height * .12
                        and abs((box[0] + box[2]) / 2 - width / 2) > width * .2):
                    continue
                label = re.sub(r'\s+', '', title[1]).lower()
                # A smaller running header on a continuation page is not a new
                # abstract, including when the preceding page closed keywords.
                if (current and label == current['label'] and index > current['page_index']
                        and size and current['heading_size'] and size < current['heading_size'] * .88
                        and box and box[1] < page.get('height', 842) * .12):
                    continue
                current = {'label': label, 'page_index': index, 'heading_size': size, 'scope': scope,
                           'at_top': bool(box and box[1] < page.get('height', 842) * .12),
                           'body': [], 'keywords': None, 'keyword_language': None, 'keyword_groups': []}
                if misspelled:
                    current['recovered_heading_bbox'] = box
                sections.append(current)
                if title.lastindex and title.lastindex >= 2 and title[2]:
                    current['body'].append(title[2])
                continue
            if not current or re.fullmatch(r'[\d\sivxlcdmIVXLCDM-]+', text):
                continue
            if len(compact) < 50 and re.search(r'(?:博士|硕士|学位)论文$', compact):
                continue
            keyword = re.match(r'^(?:关\s*键\s*[词字]|key\s*words?\b|index\s+terms\b)\s*[:：—–-]?\s*(.*)$', text, re.I)
            # Retain positional observations: small text at the physical edge
            # cannot prove abstract prose or supply an empty keyword list.
            height = page.get('height')
            if (not keyword and box and height and size and size <= 10
                    and (box[3] <= height * .06 or box[1] >= height * .95)):
                continue
            if keyword:
                if current['keywords'] is not None:
                    current['keyword_groups'].append((current['keyword_language'], current['keywords']))
                current['keywords'] = [keyword[1]]
                current['keyword_language'] = 'zh' if re.match(r'^关', text) else 'en'
                current['keyword_page_index'] = index
            elif current['keywords'] is not None:
                current['keywords'].append(text)
            else:
                current['body'].append(text)
    return _abstract_statuses(sections, profile, recovered_image_abstract)


def _abstract_statuses(sections, profile, recovered_image_abstract=None):
    def language(body):
        text = '\n'.join(body)
        han = len(re.findall(r'[\u3400-\u9fff]', text))
        words = len(re.findall(r'\b[A-Za-z]+\b', text))
        return 'en' if words > han * 2 else 'zh' if han else None

    continued = []
    for section in sections:
        previous = continued[-1] if continued else None
        if (previous and previous['label'] == section['label']
                and previous['scope'] == section['scope']
                and section['page_index'] > previous['page_index'] and section['at_top']
                and previous['keywords'] is None
                and (not section['body'] or language(section['body']) == language(previous['body']))):
            previous['body'].extend(section['body'])
            previous['keywords'] = section['keywords']
            previous['keyword_language'] = section['keyword_language']
            previous['keyword_groups'].extend(section['keyword_groups'])
            if section.get('shared_contents_heading'):
                previous['shared_contents_heading'] = section['shared_contents_heading']
        else:
            continued.append(section)
    result = {}
    for section in continued:
        prose = '\n'.join(section['body'])
        han = len(re.findall(r'[\u3400-\u9fff]', prose))
        words = len(re.findall(r'\b[A-Za-z]+\b', prose))
        english = section['label'] in {'英文摘要', 'abstract'} or (words > 0 and words > han * 2)
        name = '英文摘要' if english and profile != 'research-article' else '摘要'
        issues = []
        if not re.search(r'[\u3400-\u9fff]|[A-Za-z]', prose):
            issues.append('未识别到摘要正文')
        expected_language = 'en' if english else 'zh'
        groups = section['keyword_groups'] + [(section['keyword_language'], section['keywords'] or [])]
        has_keywords = any(any(char.isalnum() for char in '\n'.join(values))
                           and (label_language == expected_language or language(values) == expected_language)
                           for label_language, values in groups)
        recovered = section.get('recovered_heading_bbox')
        if recovered and (words < 60 or words <= han * 2 or not any(
                label_language == 'en' and any(char.isalnum() for char in '\n'.join(values))
                for label_language, values in groups)):
            # The isolated misspelling needs its own English prose and labeled
            # keywords within the same abstract scope before it supplies evidence.
            continue
        if profile != 'research-article' and not has_keywords:
            issues.append('未识别到本摘要的非空关键词收尾，无法确认摘要完整')
        evidence = {'status': 'incomplete' if issues else 'complete',
                    'page_number': section['page_index'] + 1, 'has_keywords': has_keywords, 'issues': issues}
        if recovered:
            evidence['recovered_heading_bbox'] = recovered
        if not issues and section.get('shared_contents_heading'):
            evidence['shared_contents_heading'] = section['shared_contents_heading']
        # Repeated labels/noisy empty headings cannot override an independently
        # complete abstract; an incomplete duplicate cannot invent completeness.
        if name not in result or result[name]['status'] != 'complete':
            result[name] = evidence
    if recovered_image_abstract and result.get('英文摘要', {}).get('status') != 'complete':
        result['英文摘要'] = recovered_image_abstract
    return result


def assess_structure(pages, identity):
    page_rows = _grammar_rows(pages)
    positioned_rows = [(index, row) for index, values in enumerate(page_rows) for row in values]
    rows = [(index, row['text']) for index, row in positioned_rows]
    normal_sizes = {index: median([row['font_size'] for row in values if row.get('font_size', 0) > 0] or [0])
                    for index, values in enumerate(page_rows)}
    styles = {(index, row['text']): (row.get('font_size', 0), bool(row.get('is_bold') or any(
        char.get('flags', 0) & 16 for char in row.get('chars', [])))) for index, row in positioned_rows}
    compact = lambda text: re.sub(r'\s+', '', text).lower()
    contents_pages = {index for index, page in enumerate(pages) if _contents_page(page)}
    def heading_text(text):
        value = unnumbered_section_title(text)
        return re.sub(r'\s+', '', value) if re.search(r'[\u3400-\u9fff]', value) else value
    source_rows = [(order, index, text) for order, (index, text) in enumerate(rows) if index not in contents_pages]
    headings = [(order, index, text, heading_text(text)) for order, index, text in source_rows
                if index not in contents_pages and len(text) <= 120 and not _LEADER.search(text)]
    keywords = any(re.match(r'^(?:关键词|关键字|key\s*words?|index\s+terms)(?:\s*[:：—–-]\s*|\s+)\S', text, re.I)
                   or re.match(r'^(?:关键词|关键字)[:：]\S', compact(text)) for _, _, text in source_rows)
    last_contents = max(contents_pages, default=-1)
    intro = [(order, text) for order, index, text, heading in headings
             if _INTRO.fullmatch(heading) or (index > last_contents and is_numbered_preface_heading(text))]
    references = [(order, text) for order, index, text, _ in headings if is_bibliography_heading(text)
                  and _standalone_reference_heading(positioned_rows[order][1], page_rows[index])]
    first_body = min((order for order, _ in intro), default=-1)
    intro_key = _section_key(intro[0][1]) if intro else None
    intro_source = next(((index, text) for order, index, text in source_rows if order == first_body), None)
    intro_style = styles.get(intro_source, (0, False))
    def prominent_opening(index, text):
        return bool(normal_sizes[index] and any(
            row['text'] == text and (box := row.get('bbox'))
            and box[1] < pages[index].get('height', 842) * .25
            and row.get('font_size', 0) > normal_sizes[index] * 1.15
            for row in page_rows[index]))

    def core_conclusion(index, text):
        size, _ = styles.get((index, text), (0, False))
        # A conclusion label in an introductory diagram or a summary subsection
        # is not the paper's final section and cannot close its body scope.
        if size and intro_style[0] and size < intro_style[0] * .88:
            return False
        key = _section_key(text)
        if not (key and intro_key and (key[0] != intro_key[0] or key[2] != intro_key[2])):
            return True
        # A chapter's introduction may be a subsection even when the final
        # conclusion is an independently prominent main chapter.
        return intro_key[2] > 1 and key[2] == 1 and prominent_opening(index, text)
    conclusion = [(order, text) for order, index, text, heading in headings
                  if order > first_body and is_conclusion_heading(text) and core_conclusion(index, text)]
    # A stale Contents running label must not hide an independently prominent
    # final chapter. Keep the original contents classification (and all other
    # section scopes) intact; recover only proven top-level conclusion evidence.
    def has_right_page_reference(index, row):
        box = row.get('bbox')
        return bool(box and any(re.fullmatch(r'\d{1,4}|[ivxlcdm]{1,8}', other['text'], re.I)
                    and (other_box := other.get('bbox')) and other_box[0] >= box[2]
                    and other_box[0] >= pages[index].get('width', 595) * .65
                    and abs(other_box[1] - box[1]) <= max(3, (box[3] - box[1]) * .3)
                    for other in page_rows[index]))
    recovery_intro = min((order for order, (index, text) in enumerate(rows)
                          if _INTRO.fullmatch(heading_text(text))
                          and (key := _section_key(text)) and key[2] == 1
                          and normal_sizes[index] and styles.get((index, text), (0, False))[0] > normal_sizes[index] * 1.15
                          and any(row['text'] == text and not has_right_page_reference(index, row)
                                  for row in page_rows[index])), default=None)
    for index in sorted(contents_pages):
        values = page_rows[index]
        if (_contents_page({**pages[index], 'lines': values})
                or any(_LEADER.search(row['text']) for row in values)):
            continue
        for position, row in enumerate(values):
            text = row['text']
            key = _section_key(text)
            size, _ = styles.get((index, text), (0, False))
            if (not key or key[2] != 1 or not is_conclusion_heading(text)
                    or not normal_sizes[index] or size <= normal_sizes[index] * 1.15
                    or not core_conclusion(index, text) or has_right_page_reference(index, row)):
                continue
            following = '\n'.join(item['text'] for item in values[position + 1:])
            order = next(order for order, pair in enumerate(rows) if pair == (index, text))
            if (recovery_intro is not None and order > recovery_intro
                    and len(re.findall(r'[\u3400-\u9fffA-Za-z]', following)) >= 80
                    and re.search(r'[。！？]|[.!?](?:\s|$)', following)):
                conclusion.append((order, text))
    body_end = min((order for order, _ in conclusion + references if order > first_body), default=len(rows))
    def body_heading(index, text, heading):
        if (len(heading) > 80 or re.search(r'[。；;]|[.!?]$', heading)
                or _INTRO.fullmatch(heading) or is_conclusion_heading(text)
                or is_bibliography_heading(text)):
            return False
        size, bold = styles.get((index, text), (0, False))
        key = _section_key(text)
        # Numbered peer chapters can change font weight while retaining their
        # heading size. Normal-size mentions and lists remain insufficient.
        prominent_chapter = bool(key and key[0] == 'chapter' and normal_sizes[index]
                                 and size > normal_sizes[index] * 1.15)
        if intro_style[0] and (size < intro_style[0] * .88
                              or (intro_style[1] and not bold and size <= intro_style[0]
                                  and not prominent_chapter)):
            return False
        if intro_key:
            # Introduction subsections and its numbered lists are not a main
            # chapter. A separate peer chapter/section must exist after it.
            return bool(key and key[0] == intro_key[0] and key[2] == intro_key[2]
                        and key[1] != intro_key[1] and heading)
        return bool((key and key[2] == 1 and heading) or (not key and _BODY.fullmatch(heading)))
    body = any(first_body < order < body_end and body_heading(index, text, heading)
               for order, index, text, heading in headings)
    if not body and intro_key and intro_key[0] == 'chapter' and conclusion:
        final_chapter = min(order for order, _ in conclusion)
        # With separate chapter bibliographies, a peer body chapter can open
        # after the first references. Require a distinct bibliography after
        # the conclusion and a prominent chapter opening within that interval.
        if body_end < final_chapter and any(rows[order][0] > rows[final_chapter][0]
                                            for order, _ in references):
            body = any(body_end < order < final_chapter and index > rows[body_end][0]
                       and body_heading(index, text, heading) and prominent_opening(index, text)
                       for order, index, text, heading in headings)
    if not body and intro_source and not intro_key:
        # Some theses print unnumbered chapter titles but retain the chapter
        # number in the first subsection. Corroborate both levels on the page.
        def opening_chapter(index, title):
            size, bold = styles.get((index, title), (0, False))
            if (not normal_sizes[index] or size <= normal_sizes[index] * 1.15
                    or not .9 * intro_style[0] <= size <= 1.1 * intro_style[0]
                    or bold != intro_style[1] or _section_key(title)
                    or not title or re.search(r'[。；;]|[.!?]$', title)):
                return None
            values = page_rows[index]
            for position, row in enumerate(values[:-1]):
                if row.get('font_size', 0) >= size * .7:
                    break
            else:
                return None
            if row['text'] != title or not (box := row.get('bbox')) or box[1] >= pages[index].get('height', 842) * .25:
                return None
            subsection = values[position + 1]
            key = _section_key(subsection['text'])
            if (not key or key[2] != 2 or not (number := re.fullmatch(r'([1-9]\d*)\.1', key[1]))
                    or not heading_text(subsection['text']) or not (below := subsection.get('bbox'))
                    or not 0 <= below[1] - box[3] <= size * 3
                    or not size * .7 <= subsection.get('font_size', 0) < size):
                return None
            center_offset = (box[0] + box[2] - pages[index].get('width', 595)) / 2
            return int(number[1]), box[0], center_offset

        opening = opening_chapter(*intro_source)
        if opening:
            opening_number, opening_left, opening_center_offset = opening
            end = next((opening_chapter(*rows[order]) for order, _ in conclusion if order == body_end), None)
            tolerance = intro_style[0]
            # Centered titles have different left edges when their lengths differ.
            body = any(first_body < order < body_end and index > intro_source[0]
                       and not _INTRO.fullmatch(heading) and not is_conclusion_heading(text)
                       and len(heading) <= 80 and (peer := opening_chapter(index, text))
                       and opening_number < peer[0] and (not end or peer[0] < end[0])
                       and (abs(peer[1] - opening_left) <= tolerance
                            or max(abs(peer[2]), abs(opening_center_offset)) <= tolerance)
                       for order, index, text, heading in headings)
    # A required section may not select its own grammar: deleting Contents must
    # never downgrade a thesis, and adding Contents must not upgrade an article.
    chapter_cue = any((key := _section_key(text)) and key[0] == 'chapter' for _, _, text in source_rows)
    degree_cue = any(index < 8 and re.search(r'指导教师|博士生|硕士生|博士研究生|硕士研究生|submitted.*degree|degree\s+of\s+(?:doctor|master)', text, re.I)
                     for index, text in rows)
    is_thesis = identity['signals']['academic_cover'] or chapter_cue or degree_cue
    joined = ''.join(text for _, text in rows)
    chinese = len(re.findall(r'[\u3400-\u9fff]', joined)) > len(re.findall(r'[A-Za-z]+', joined))
    profile = ('chinese-thesis' if chinese else 'english-thesis') if is_thesis else 'research-article'
    abstracts = abstract_sections(pages, profile)
    primary_abstract = '摘要' in abstracts
    english_abstract = '英文摘要' in abstracts if is_thesis else primary_abstract
    keywords = keywords or any(value['has_keywords'] for value in abstracts.values())
    observed = {'摘要': primary_abstract,
                '英文摘要': english_abstract, '关键词': keywords, '目录': bool(contents_pages),
                '引言': bool(intro), '主体': body, '结论': bool(conclusion), '参考文献': bool(references)}
    required = (['摘要', '英文摘要', '关键词', '目录', '引言', '主体', '结论', '参考文献'] if is_thesis else
                ['摘要', '引言', '主体', '结论', '参考文献'])
    missing = [name for name in required if not observed[name]]
    incomplete = [name for name in required if abstracts.get(name, {}).get('status') == 'incomplete']
    return {'profile': profile, 'status': 'rejected' if missing or incomplete else 'accepted',
            'required_sections': required, 'observed_sections': observed, 'missing_sections': missing,
            'incomplete_sections': incomplete, 'abstract_sections': abstracts}
