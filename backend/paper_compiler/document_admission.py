"""Establish document identity from source text before creating any Paper nodes.

This is independent of individual completeness checks: a thesis missing an
abstract or bibliography can still be a thesis. Neither its filename nor PDF
metadata, page count or an isolated occurrence of '论文' establishes identity.
"""
import hashlib
import re
import statistics
import unicodedata
from pathlib import Path

import pymupdf
from .structure import _contents_page, assess_structure, is_bibliography_heading, section_display_name
from .document_language import assess_body_language

VERSION = 'paper-admission/2.0'
_SPACE = re.compile(r'\s+')
_NUMBER = re.compile(r'^(?:第[一二三四五六七八九十百\d]+[章篇节]|chapter\s+\d+|[IVXLCDM]+[.]\s*|\d+(?:[.．]\d+)*[.．、]?)[\s:：-]*', re.I)
_RESEARCH = re.compile(r'^(?:绪论|绪言|引言|引论|相关工作|研究背景|研究方法|方法(?:研究)?|实验(?:评估|结果|分析)?|结果(?:与讨论)?|总结(?:与展望)?|结论(?:与展望)?|introduction|background|related\s+work|methods?|methodology|experiments?(?:\s+and\s+results)?|evaluation|results?(?:\s+and\s+discussion)?|discussion|conclusions?(?:\s+and\s+future\s+work)?)$', re.I)
_NON_PAPER = re.compile(
    r'(?:推荐|申请|登记|审批|评审|报名|鉴定|验收|备案|评议|信息采集|申报)表(?:[（(].{0,30}[）)])?$'
    r'|^(?:个人简历|求职简历|履历表|课程表|成绩单|发票|收据|合同|会议议程|会议通知|教学课件|课程讲义|教学大纲)(?:[:：\s].*)?$'
    r'|(?:增值税.*发票|(?:用户|使用|操作|参考|产品)手册|(?:论文|学位).*(?:撰写|写作|编写|格式).*(?:规范|指南|要求|规定|模板|细则))$'
    r'|^(?:curriculum\s+vitae|resume|syllabus|universal\s+declaration\s+of\s+human\s+rights)$'
    r'|^(?:invoice|receipt)(?:\s*(?:no\.?|#)?\s*\d[\w-]*)?$'
    r'|^(?:.{0,50}\b)?(?:application|recommendation)\s+form$'
    r'|^(?:lecture\s+(?:notes|slides))(?:\s*[:—-].*)?$'
    r'|^(?:.{0,50}\b)?(?:reference|user|instruction|installation)\s+manual(?:\s*[\dv. -]+)?$', re.I)
_COVER = re.compile(r'^(?:.{0,12})?(?:博士|硕士|学士)(?:研究生)?(?:学位|毕业)?论文(?:[（(].{0,15}[）)])?$|^(?:.{0,20}\s)?(?:doctoral\s+(?:thesis|dissertation)|master.?s\s+thesis|a\s+(?:thesis|dissertation))$', re.I)
_PROPOSAL_TITLE_ZH = re.compile(
    r'^(?:(?:博士|硕士|学士)?(?:研究生)?(?:学位|毕业)?论文|研究生)?开题(?:答辩(?:报告|汇报|材料)?|报告|汇报)$')
_PROPOSAL_TITLE_EN = re.compile(
    r"^(?:(?:graduate|doctoral|master(?:'s)?|ph\.?d\.?)\s+)?"
    r'(?:thesis(?:\s*/\s*dissertation)?|dissertation)\s+proposal'
    r'(?:\s+defen[sc]e)?(?:\s+(?:report|presentation))?$', re.I)
_PROPOSAL_BODY_START = re.compile(
    r'^(?:中文摘要|英文摘要|摘要|目录|abstract|contents|introduction)(?:\s|[:：—–-]|$)', re.I)
_PROPOSAL_FIELD = re.compile(
    r'^(?:开题答辩|开题)(?P<field>日期|时间|地点)(?:$|:|date\b|time\b|venue\b)', re.I)
_THESIS_TEMPLATE_TITLE = '上海交通大学学位论文格式模板'
_THESIS_TEMPLATE_INSTRUCTIONS = re.compile(
    r'为\s*规范\s*研究生\s*学位\s*论文\s*的\s*撰写|'
    r'特\s*(?:制作|制定|制订|编制)\s*(?:本|此)\s*模板|'
    r'\bthis\s+(?:dissertation\s+)?template\s+(?:is|was|has\s+been)\b', re.I)
_BIBLIOGRAPHY_ENTRY = re.compile(r'^\s*[\[［](\d{1,4})[\]］]\s*', re.M)
_PAPER_IDENTITY_CONFIRMED = '已识别论文正文及相互印证的学术结构。'


def _has_proposal_cover(opening):
    title_found = False
    for text in opening[:8]:
        if _PROPOSAL_BODY_START.match(text):
            break
        if _PROPOSAL_TITLE_ZH.fullmatch(_SPACE.sub('', text)) or _PROPOSAL_TITLE_EN.fullmatch(text):
            title_found = True
            break
    if not title_found:
        return False
    if not any(_COVER.fullmatch(text) or _COVER.fullmatch(_SPACE.sub('', text)) for text in opening):
        return True
    # A thesis cover may use “开题报告” as the research title. In that case
    # require the proposal form's own scheduling fields as independent evidence.
    fields = {match['field'] for text in opening
              if (match := _PROPOSAL_FIELD.match(_SPACE.sub('', text)))}
    return '地点' in fields and bool(fields & {'日期', '时间'})


def _is_non_paper_opening_line(text):
    return (len(text) <= 130 and
            _NON_PAPER.search(_SPACE.sub('', text) if re.search(r'[\u4e00-\u9fff]', text) else text))


def _has_only_template_title_on_thesis_cover(pages):
    for page in pages:
        opening = [unicodedata.normalize('NFKC', line['text']).strip()
                   for line in page['lines'] if line['text'].strip()][:16]
        if opening:
            break
    else:
        return False
    matched = {_SPACE.sub('', text) for text in opening if _is_non_paper_opening_line(text)}
    return (matched == {_THESIS_TEMPLATE_TITLE}
            and any(_COVER.fullmatch(text) or _COVER.fullmatch(_SPACE.sub('', text))
                    for text in opening))


def _has_filled_thesis_template(pages, structure):
    """Corroborate a retained cover title with the manuscript's sections and content."""
    if (structure['profile'] != 'chinese-thesis'
            or not all(structure['observed_sections'].get(name)
                       for name in ('目录', '引言', '主体', '参考文献'))):
        return False
    abstract_pages = []
    for name, pattern, minimum in [('摘要', r'[\u3400-\u9fff]', 80),
                                   ('英文摘要', r'\b[A-Za-z]{2,}\b', 60)]:
        section = structure['abstract_sections'].get(name, {})
        if section.get('status') != 'complete':
            return False
        index = section['page_number'] - 1
        text = '\n'.join(line['text'] for line in pages[index]['lines'])
        if len(re.findall(pattern, text)) < minimum or _THESIS_TEMPLATE_INSTRUCTIONS.search(text):
            return False
        abstract_pages.append(index)
    if len(set(abstract_pages)) != 2:
        return False
    # A contents entry or running title alone does not establish a bibliography.
    for index in range(max(abstract_pages) + 1, len(pages)):
        page = pages[index]
        if _contents_page(page):
            continue
        texts = [line['text'] for line in page['lines']]
        for offset, title in enumerate(texts):
            if not is_bibliography_heading(title):
                continue
            following = texts[offset + 1:]
            if index + 1 < len(pages):
                following += [line['text'] for line in pages[index + 1]['lines']]
            source = '\n'.join(following[:40])
            entries = list(_BIBLIOGRAPHY_ENTRY.finditer(source))
            if [int(entry[1]) for entry in entries[:2]] != [1, 2]:
                continue
            if all(re.search(r'\b(?:18|19|20)\d{2}\b', source[start.end():end])
                   for start, end in [(entries[0], entries[1].start()),
                                      (entries[1], entries[2].start() if len(entries) > 2 else len(source))]):
                return True
    return False


class DocumentAdmissionError(ValueError):
    def __init__(self, assessment):
        self.assessment = assessment
        super().__init__('PDF 未通过论文身份校验，不能创建 Paper Model：' + assessment['reason'])


class DocumentStructureError(DocumentAdmissionError):
    def __init__(self, assessment):
        self.assessment = assessment
        ValueError.__init__(self, '论文结构语法错误，Paper Model 编译失败：' + assessment['reason'])


def assess_pages(pages):
    """Accept independent academic signals; return explicit uncertainty on failure."""
    rows = [(page.get('page_index', index), line['text'].strip())
            for index, page in enumerate(pages) for line in page.get('lines', []) if line['text'].strip()]
    normalized = [(index, unicodedata.normalize('NFKC', text)) for index, text in rows]
    compact = [(index, _SPACE.sub('', text).lower()) for index, text in normalized]
    # Inspect the document's opening identity, never appendices or quoted prose.
    first_page = normalized[0][0] if normalized else 0
    opening = [text for index, text in normalized if index == first_page][:16]
    proposal = _has_proposal_cover(opening)
    non_paper = any(_is_non_paper_opening_line(text) for text in opening)
    cover = any(index < 8 and len(text) <= 80 and _COVER.fullmatch(text)
                for index, text in normalized) or any(index < 8 and _COVER.fullmatch(text) for index, text in compact)
    abstract = any(re.match(r'^(?:摘要|中文摘要|英文摘要|abstract)(?:[:：—–\s-]|$)', text, re.I) for _, text in normalized)
    references = any(text in {'参考文献', '參考文獻', 'references', 'bibliography'} for _, text in compact)
    keywords = any(re.match(r'^(?:关键词|关键字|key\s*words?|index\s+terms)(?:\s*[:：—–-]\s*|\s+)\S', text, re.I) for _, text in normalized)
    sections = set()
    research = set()
    for _, text in normalized:
        if len(text) > 90 or re.search(r'(?:\.\s*){3,}|…|·{3,}', text):
            continue
        heading = _NUMBER.sub('', text).strip()
        if heading != text and len(heading) >= 2:
            sections.add(_SPACE.sub('', heading).lower())
        if _RESEARCH.fullmatch(heading):
            research.add(heading.lower())
    joined = '\n'.join(text for _, text in normalized)
    units = len(re.findall(r'[\u3400-\u9fff]|[A-Za-z0-9]+', joined))
    publisher = bool(re.search(r'\bdoi\s*:|arxiv\s*:|\bjournal\s+of\b|\bproceedings\s+of\b', joined, re.I))
    signals = {'academic_cover': cover, 'abstract': abstract, 'references': references,
               'keywords': keywords, 'section_count': len(sections),
               'research_heading_count': len(research), 'text_units': units}
    if not rows:
        return {'version': VERSION, 'status': 'rejected', 'reason_code': 'pdf_no_extractable_text',
                'reason': 'PDF 没有可提取的文本。', 'signals': signals}
    if proposal:
        return {'version': VERSION, 'status': 'rejected', 'reason_code': 'thesis_proposal_not_thesis',
                'reason': '文档首页表明这是学位论文开题报告或开题答辩材料。', 'signals': signals}
    # No single mandatory chapter: required-section rules must still catch omissions.
    thesis = cover and units >= 200 and (len(sections) >= 2 or len(research) >= 2
                                         or (abstract and (references or keywords)))
    article = units >= 150 and ((abstract and (references or len(research) >= 2)
                                and (research or keywords))
                               or (references and len(research) >= 2 and (publisher or keywords)))
    accepted = bool(not non_paper and (thesis or article))
    reason_code = 'paper_structure_confirmed' if accepted else 'non_paper_identity' if non_paper else 'paper_identity_unconfirmed'
    reason = (_PAPER_IDENTITY_CONFIRMED if accepted else
              '文档首页表明这是表单、说明材料或其他非论文文档。' if non_paper else
              '未能确认论文正文及学术结构；文件可能为非论文、仅有封面或文字不可读取的扫描件。')
    return {'version': VERSION, 'status': 'accepted' if accepted else 'rejected',
            'reason_code': reason_code, 'reason': reason, 'signals': signals}


def assess_pdf(pdf):
    path = Path(pdf)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise ValueError('encrypted PDF')
            # Preserve source lines within columns, matching the Paper frontend.
            # Plain-text sort=True merges unrelated columns on the same baseline.
            pages = []
            for index, page in enumerate(doc):
                page.set_rotation(0)
                data = page.get_text('rawdict', sort=True,
                                     flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
                lines = [{'text': ''.join(char['c'] for span in line.get('spans', []) for char in span.get('chars', [])), 'bbox': list(line['bbox']),
                          'font_size': statistics.median([span['size'] for span in line.get('spans', []) for char in span.get('chars', [])] or [0]),
                          'is_bold': any(span.get('flags', 0) & 16 for span in line.get('spans', []))}
                         for block in data['blocks'] if block.get('type') == 0
                         for line in block.get('lines', [])]
                images = [list(image['bbox']) for image in page.get_image_info()]
                pages.append({'page_index': index, 'width': page.rect.width, 'height': page.rect.height,
                              'lines': lines, 'images': images})
        assessment = assess_document_pages(pages)
    except Exception:
        assessment = {'version': VERSION, 'status': 'rejected', 'reason_code': 'pdf_unreadable',
                      'reason': 'PDF 文件损坏、加密或无法读取，不能确认论文身份。', 'signals': {}}
    return {**assessment, 'sha256': digest}


def assert_paper_pages(pages, *, allow_incomplete_structure=False, thesis_only=False):
    assessment = assess_document_pages(pages, thesis_only=thesis_only)
    if assessment['status'] != 'accepted':
        # Identity has already been established before the structure stage.
        # Partial compilation may relax chapter grammar, never that identity gate.
        if allow_incomplete_structure and assessment.get('stage') == 'structure':
            return {**assessment, 'status': 'accepted', 'stage': 'partial'}
        error = DocumentStructureError if assessment.get('stage') == 'structure' else DocumentAdmissionError
        raise error(assessment)
    return assessment


def assess_document_pages(pages, *, thesis_only=False):
    assessment = assess_pages(pages)
    template_cover = (assessment['reason_code'] == 'non_paper_identity'
                      and assessment['signals']['academic_cover']
                      and _has_only_template_title_on_thesis_cover(pages))
    if assessment['status'] != 'accepted' and not template_cover:
        return {**assessment, 'stage': 'identity'}
    structure = assess_structure(pages, assessment)
    if template_cover:
        if not _has_filled_thesis_template(pages, structure):
            return {**assessment, 'stage': 'identity'}
        assessment = {**assessment, 'status': 'accepted', 'reason_code': 'paper_structure_confirmed',
                      'reason': _PAPER_IDENTITY_CONFIRMED}
    if thesis_only and structure['profile'] == 'research-article':
        return {**assessment, 'status': 'rejected', 'stage': 'identity',
                'reason_code': 'research_article_not_thesis',
                'reason': '上传的 PDF 是独立的研究论文，不是学位论文。'}
    language = assess_body_language(pages, structure)
    if language:
        return {**assessment, 'status': 'rejected', 'stage': 'language',
                'reason_code': 'unsupported_thesis_language', 'reason': '该论文不是中文或英文的学位论文',
                'language_assessment': language}
    if structure['status'] != 'accepted':
        reasons = []
        for name in structure['missing_sections']:
            reasons.append('缺少' + section_display_name(name, structure['profile']) + '：未在论文正文中识别到该章节。')
        for name in structure['incomplete_sections']:
            reasons.append(section_display_name(name, structure['profile']) + '不完整：'
                           + '；'.join(structure['abstract_sections'][name]['issues']) + '。')
        return {**assessment, 'status': 'rejected', 'stage': 'structure',
                'reason_code': 'paper_structure_incomplete',
                'reason': ''.join(reasons),
                'structure': structure,
                **{key: value for key, value in structure.items() if key != 'status'}}
    return {**assessment, 'stage': 'complete', 'structure': structure}
