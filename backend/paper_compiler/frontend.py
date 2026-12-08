"""PDF observations become a typed tree without rewriting the source document."""
from collections import Counter
import hashlib
from pathlib import Path
import re
import statistics

import pymupdf

from . import structure as source_structure
from .citations import attach_citations
from .contracts import SCHEMA_VERSION, MODEL_VERSION, validate_ir
from .llm import ModelError
from .document_admission import assert_paper_pages
from .structure import _contents_page, is_bibliography_heading, unnumbered_section_title

FRONTEND_VERSION='pdf-source-frontend/1.7'
ENTRY=re.compile(r'^\s*(?:[\[［](\d{1,4})[\]］]|(\d{1,4})[.、．])\s*')
NUMBERED_HEADING=re.compile(r'^(?:(第[一二三四五六七八九十百\d]+章)\s*|((?:\d+\.)*\d+)\s+)(\S.{0,65})$')
BACK_HEADING=re.compile(r'^(?:致\s*谢|Acknowledg(?:e)?ments?|附录(?:[A-Z一二三\d]+)?(?:[.、:：\-—]?\S.{0,65})?|Appendix(?:[A-Z\d])?(?:[:.\-—]?\S.{0,65})?|攻读.*(?:成果|论文|专利)(?:目录|清单)?|学术论文(?:和|与|及)科研成果(?:目录)?|发表论文(?:和|与|及)参加科研情况说明|作者在学期间(?:取得的)?(?:学术|科研)成果|(?:作者(?:简介|简历)|个人简历)(?:及.*(?:成果|论文|专利)(?:目录)?)?|符号(?:与|和|及)标记[（(]附录[A-Z一二三\d]+[）)])\s*$',re.I)


def _box(chars,width,height):
    b=[min(c['bbox'][0] for c in chars),min(c['bbox'][1] for c in chars),max(c['bbox'][2] for c in chars),max(c['bbox'][3] for c in chars)]
    return [max(0,min(width,b[0])),max(0,min(height,b[1])),max(0,min(width,b[2])),max(0,min(height,b[3]))]


def _entry_columns(line):
    """Use source character positions, never the numeric value, for list columns."""
    marker=ENTRY.match(line['text'])
    if not marker:return None,None
    marker_end=len(line['text'][:marker.end()].rstrip())
    chars=line.get('chars',[])
    label=[c for c in chars if c['end']<=marker_end and c['text'].strip()]
    content=[c for c in chars if c['start']>=marker.end() and c['text'].strip()]
    return (label[-1]['bbox'][2] if label else None,
            content[0]['bbox'][0] if content else None)


def _observe(pdf):
    pages=[]
    with pymupdf.open(pdf) as document:
        for index,page in enumerate(document):
            rotation=page.rotation
            label=page.get_label() or None
            page.set_rotation(0)
            width,height=float(page.rect.width),float(page.rect.height)
            lines=[]
            data=page.get_text('rawdict',sort=True,flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
            for bi,block in enumerate(data['blocks']):
                if block.get('type')!=0:continue
                for li,line in enumerate(block.get('lines',[])):
                    chars=[];offset=0
                    for span in line.get('spans',[]):
                        for char in span.get('chars',[]):
                            value=char['c'];end=offset+len(value)
                            chars.append({'text':value,'start':offset,'end':end,'bbox':list(char['bbox']),
                                          'size':float(span['size']),'font':span['font'],'flags':span['flags']})
                            offset=end
                    if not chars or not ''.join(c['text'] for c in chars).strip():continue
                    lines.append({'id':f'p{index}-b{bi}-l{li}','text':''.join(c['text'] for c in chars),
                        'bbox':_box(chars,width,height),'chars':chars,'block_id':bi,
                        'font_size':statistics.median(c['size'] for c in chars),
                        'direction':list(line.get('dir',(1,0)))})
            images=[]
            for image in page.get_image_info():
                rect=pymupdf.Rect(image['bbox']) & page.rect
                if not rect.is_empty:images.append(list(rect))
            pages.append({'page_index':index,'width':width,'height':height,'rotation':rotation,
                'printed_page_label':label,'lines':lines,'images':images,'text_status':'observed' if lines else 'unknown'})
        _recover_unmapped_headings(document, pages)
    return pages


def _recover_unmapped_headings(document, pages):
    """Read a damaged section title from matching evidence within its own page."""
    unusable_cmaps = {}
    for source_page, page in zip(document, pages):
        width, height = page['width'], page['height']
        lines = page['lines']
        first_body = next((index for index, line in enumerate(lines)
                           if line['bbox'][1] >= height * .12), None)
        if first_body is None or first_body == 0:
            continue
        title = lines[first_body]
        x0, y0, x1, _ = title['bbox']
        encoded = re.sub(r'\s+', '', title['text'])
        if (not encoded or re.search(r'[\u3400-\u9fff]', encoded)
                or y0 >= height * .23 or abs((x0 + x1) / 2 - width / 2) > width * .07):
            continue
        # An explicit empty map leaves glyphs visible in the PDF without the
        # character values needed for structure recognition.
        page_fonts = {}
        for xref, _, _, name, *_ in source_page.get_fonts():
            if xref not in unusable_cmaps:
                kind, ref = document.xref_get_key(xref, 'ToUnicode')
                cmap = (document.xref_stream(int(ref.split()[0])) or b'') if kind == 'xref' else b''
                unusable_cmaps[xref] = (b'begincmap' in cmap and b'endcmap' in cmap
                                       and not re.search(rb'beginbf(?:char|range)\b', cmap))
            page_fonts.setdefault(name.split('+', 1)[-1], []).append(unusable_cmaps[xref])
        unmapped = {name for name, maps in page_fonts.items() if all(maps)}
        if sum(char['font'] in unmapped and bool(char['text'].strip())
               for char in title['chars']) < len(encoded) * .7:
            continue

        following = lines[first_body + 1:]
        if not following:
            continue
        body_size = statistics.median(line['font_size'] for line in following)
        if title['font_size'] < body_size * 1.2:
            continue
        candidates = []
        for header in lines[:first_body]:
            hx, hy, _, _ = header['bbox']
            label = re.sub(r'\s+', '', header['text'])
            if (hx < width * .48 or hy < height * .055
                    or header['font_size'] > title['font_size'] * .75
                    or not re.search(r'[\u3400-\u9fff]', label)
                    or abs(len(label) - len(encoded)) > 1):
                continue
            if _corroborates_unmapped_heading(label, page, following, len(pages)):
                candidates.append((label, header['id']))
        if len(candidates) == 1:
            label, header_id = candidates[0]
            title['recovered_heading'] = {'raw_text': title['text'], 'label_line_id': header_id}
            title['text'] = label


def _corroborates_unmapped_heading(label, page, following, page_count):
    texts = [line['text'].strip() for line in following]
    body = '\n'.join(texts)
    opening = texts[:24]
    entries = [int(match[1]) for text in opening
               if (match := re.match(r'^[\[［](\d+)[\]］]', text))]
    if label in {'摘要', '中文摘要'}:
        return (len(re.findall(r'[\u3400-\u9fff]', body)) >= 80
                and any(re.match(r'^\s*关\s*键\s*[词字]\s*[:：]\s*\S', text) for text in texts))
    if label in {'目录', '目次'}:
        return _contents_page({**page, 'lines': following})
    if label in {'参考文献', '參考文獻'}:
        return (entries[:3] == [1, 2, 3]
                and sum(bool(re.search(r'\b(?:18|19|20)\d{2}\b', text)) for text in opening) >= 2)
    if label in {'学术论文和科研成果目录', '学术论文与科研成果目录', '学术论文及科研成果目录'}:
        return (page['page_index'] >= page_count * .75 and entries[:1] == [1]
                and bool(re.search(r'发表|会议|期刊|专利|\b(?:18|19|20)\d{2}\b', body)))
    chapter = re.fullmatch(r'第(\d{1,3})章[\u3400-\u9fffA-Za-z0-9、（）()]{2,40}', label)
    if chapter:
        return (any(re.match(rf'^{chapter[1]}[.．]\s*1', text) for text in opening[:4])
                and len(re.findall(r'[\u3400-\u9fff]', body)) >= 80
                and bool(re.search(r'[。！？]', body)))
    return False


def _repeated_margin_lines(pages):
    margins = [[line for line in page['lines']
                if line['bbox'][1] < 50 or line['bbox'][3] > page['height'] - 35]
               for page in pages]
    counts = Counter(text for lines in margins for text in {line['text'].strip() for line in lines})
    return {line['id'] for lines in margins for line in lines if counts[line['text'].strip()] >= 2}


def _bibliography_heading_parts(pages, excluded_lines):
    """Retain exact source fragments when a PDF splits one heading horizontally."""
    headings={}
    for page in pages:
        lines=page['lines']
        for index,line in enumerate(lines):
            if line['id'] in excluded_lines:
                continue
            parts=[line]
            for following in lines[index+1:index+6]:
                last=parts[-1]
                if (following['id'] in excluded_lines or
                        abs(following['bbox'][1]-line['bbox'][1])>line['font_size']*.25 or
                        following['bbox'][0]<last['bbox'][2] or
                        following['bbox'][0]-last['bbox'][2]>line['font_size']*3):
                    break
                parts.append(following)
            if is_bibliography_heading(''.join(part['text'] for part in parts)):
                headings[line['id']]=[(page,part) for part in parts]
    return headings


def _corroborated_bibliography_heading(pages,candidates,heading_parts):
    """Recover only one prominent source heading with a numbered work list."""
    confirmed=[]
    for candidate in candidates:
        if candidate['page_index'] < len(pages)//2:continue
        page=pages[candidate['page_index']]
        start=next(i for i,line in enumerate(page['lines']) if line['id']==candidate['id'])
        following=page['lines'][start+len(heading_parts[candidate['id']]):start+24]
        # A small running header may precede the actual title on the same page.
        if any(line['id'] in heading_parts for line in following):continue
        markers=[ENTRY.match(line['text'].strip()) for line in following]
        keys=[int(marker.group(1) or marker.group(2)) for marker in markers if marker]
        if keys[:3]!=[1,2,3]:continue
        content=[line for line in following if line['text'].strip()]
        if not content or candidate['font_size'] < statistics.median(line['font_size'] for line in content)*1.2:continue
        if sum(bool(re.search(r'\b(?:18|19|20)\d{2}\b',line['text'])) for line in content)<2:continue
        confirmed.append(candidate['id'])
    return confirmed[0] if len(confirmed)==1 else None


def _bibliography_heading(pages,client,*,observations=None,heading_parts=None):
    flat=[(page,line) for page in pages for line in page['lines']];candidates=[]
    if heading_parts is None:
        heading_parts = _bibliography_heading_parts(pages, _repeated_margin_lines(pages))
    for index,(page,line) in enumerate(flat):
        parts=heading_parts.get(line['id'])
        if not parts:continue
        following=[other['text'] for _,other in flat[index+len(parts):index+len(parts)+12]]
        markers=[ENTRY.match(t.strip()) for t in following];numbers=[int(m.group(1) or m.group(2)) for m in markers if m]
        candidates.append({'id':line['id'],'page_index':page['page_index'],'text':''.join(part['text'] for _,part in parts),'font_size':min(part['font_size'] for _,part in parts),
            'preceding':[other['text'] for _,other in flat[max(0,index-3):index]],'following':following,'first_numeric_key':numbers[0] if numbers else None})
    if not candidates:return None,'not_found'
    if len(candidates)>1 and client is not None:
        try:
            answer=client.complete_json('bibliography-boundary/1.0',
                'Identify the start heading of the MAIN actual bibliography from the supplied source candidates. Exclude table-of-contents labels, diagram labels, prompt examples and running headers. Use following bibliographic entries and page position. Return heading_id (one exact supplied ID, or null if unclear) and reason. Do not invent source IDs.',
                {'page_count':len(pages),'candidates':candidates},1200)
        except ModelError as error:
            recovered=_corroborated_bibliography_heading(pages,candidates,heading_parts)
            if observations is not None:
                observations.append({'task':'bibliography-boundary/1.0','status':'unavailable',
                    'error_type':type(error).__name__,'error_message':str(error),
                    'candidate_line_ids':[candidate['id'] for candidate in candidates],
                    'decision':'source-corroborated candidate selected; coverage remains partial' if recovered else 'unlocated; no corroborated source candidate after optional model failure'})
            if recovered:return recovered,'source_corroborated_after_model_error'
            return None,'model_error_unlocated'
        if answer.get('heading_id') in {c['id'] for c in candidates}:return answer['heading_id'],'model_selected_source_heading'
        if answer.get('heading_id') is not None:raise ValueError('bibliography selector returned an unknown source line')
    # Main bibliography commonly starts at key 1; later diagram labels and running headers do not.
    candidates.sort(key=lambda c:(c['first_numeric_key']==1,c['first_numeric_key'] is not None,c['font_size'],c['page_index']),reverse=True)
    return candidates[0]['id'],'structural_candidate_unverified'

def _is_back_matter_heading(text):
    return BACK_HEADING.fullmatch(re.sub(r'\s+', '', unnumbered_section_title(text)))


def _back_matter_headings(pages, normal):
    """Find independent source headings, including horizontally split PDF glyphs."""
    content_sizes = [line['font_size'] for page in pages for line in page['lines']
        if not is_bibliography_heading(line['text']) and not _is_back_matter_heading(line['text'])]
    normal = min(normal, statistics.median(content_sizes)) if content_sizes else normal
    headings = {}
    for page in pages:
        lines = page['lines']
        for index, line in enumerate(lines):
            parts = [line]
            for following in lines[index + 1:index + 6]:
                last = parts[-1]
                # A PDF can expose spaced heading characters as separate lines.
                # Join only adjacent fragments on the same physical text baseline.
                if (abs(following['bbox'][1] - line['bbox'][1]) > line['font_size'] * .25 or
                        following['bbox'][0] < last['bbox'][2] or
                        following['bbox'][0] - last['bbox'][2] > line['font_size'] * 3):
                    break
                parts.append(following)
            text = ''.join(part['text'] for part in parts)
            if not _is_back_matter_heading(text):
                continue
            size = min(part['font_size'] for part in parts)
            bold = all(any(char.get('flags', 0) & 16 for char in part['chars']) for part in parts)
            gap = line['bbox'][1] - lines[index - 1]['bbox'][3] if index else None
            if (size >= normal * 1.2 or bold) and (gap is None or gap >= normal * .8):
                headings[line['id']] = [(page, part) for part in parts]
    return headings


def _back_matter_page_headers(pages, headings, normal):
    """Keep small, source-corroborated headers before a real back-matter title out of entries."""
    repeated = Counter(line['text'].strip() for page in pages for line in page['lines']
        if line['bbox'][1] < page['height'] * .12 and line['font_size'] < normal * .9)
    headers = set()
    for parts in headings.values():
        page, heading = parts[0]
        title = re.sub(r'\s+', '', ''.join(line['text'] for _, line in parts))
        for line in page['lines']:
            if line['id'] == heading['id']:break
            text = line['text'].strip()
            if (line['bbox'][1] < page['height'] * .12 and line['font_size'] < normal * .9 and
                    not ENTRY.match(text) and (repeated[text] >= 2 or re.sub(r'\s+', '', text) in title)):
                headers.add(line['id'])
    return headers


def build_paper(pdf: Path, *, client=None, layout_cache=None, include_citations=True,
                allow_incomplete_structure=False, thesis_only=False) -> dict:
    pages = _observe(Path(pdf).resolve())
    admission = assert_paper_pages(pages, allow_incomplete_structure=allow_incomplete_structure,
                                   thesis_only=thesis_only)
    abstract_sections = admission.get('structure', {}).get('abstract_sections', {})
    recovered_abstract_headings = {(evidence['page_number'] - 1, tuple(evidence['recovered_heading_bbox']))
                                   for evidence in abstract_sections.values() if evidence.get('recovered_heading_bbox')}
    image_abstract_starts = {(evidence['page_number'] - 1, tuple(evidence['first_prose_bbox']))
                            for evidence in abstract_sections.values() if evidence.get('image_heading_bbox')}
    ir = _build_source_tree(pdf, client=client, layout_cache=layout_cache,
                            include_citations=include_citations, pages=pages,
                            recovered_abstract_headings=recovered_abstract_headings,
                            image_abstract_starts=image_abstract_starts)
    ir['metadata']['document_admission'] = admission
    return ir


def _split_intro_title(page, position, normal):
    """Bind an opening Chinese chapter number to its separate native title."""
    label = page['lines'][position]
    box, size = label['bbox'], label['font_size']
    if size < normal * 1.2 or box[1] < page['height'] * .12:
        return None
    for title in page['lines'][position + 1:position + 4]:
        other, other_size = title['bbox'], title['font_size']
        if (.9 * size <= other_size <= 1.1 * size
                and abs(box[1] - other[1]) <= max(3, size * .3)
                and 0 <= other[0] - box[2] <= size * 2.2
                and (source_structure._INTRO.fullmatch(re.sub(r'\s+', '', title['text']))
                     or source_structure.is_numbered_preface_heading(label['text'] + ' ' + title['text']))
                and not _contents_page(page)):
            return title
    return None


def _build_source_tree(pdf: Path, *, client=None, layout_cache=None, include_citations=True, pages=None,
                       recovered_abstract_headings=(), image_abstract_starts=()) -> dict:
    """Internal structural parser; isolated fragment tests do not assert paper identity."""
    pdf=Path(pdf).resolve()
    digest=hashlib.sha256(pdf.read_bytes()).hexdigest()
    if pages is None:pages=_observe(pdf)
    bibliography_observations=[]
    repeated_margins = _repeated_margin_lines(pages)
    bibliography_parts=_bibliography_heading_parts(pages, repeated_margins)
    bibliography_heading,bibliography_method=_bibliography_heading(pages,client,observations=bibliography_observations,heading_parts=bibliography_parts)
    nodes=[];by_id={}
    def add(kind,text,parent,attrs=None,lines=None,node_id=None):
        nid=node_id or 'n'+str(len(nodes))
        provenance=[];offset=0
        for page,line in lines or []:
            if provenance:offset+=1
            provenance.append({'kind':'source','source_id':'pdf','page_index':page['page_index'],
                'printed_page_label':page['printed_page_label'],'bbox':list(line['bbox']),
                'coordinate_system':'unrotated_top_left_points','rotation':page['rotation'],
                'line_id':line['id'],'text_offsets':[0,len(line['text'])],
                'node_text_start':offset,'node_text_end':offset+len(line['text'])})
            offset+=len(line['text'])
        node={'id':nid,'kind':kind,'text':text,'children':[],'attrs':attrs or {},'provenance':provenance}
        nodes.append(node);by_id[nid]=node
        if parent:by_id[parent]['children'].append(nid)
        return nid
    add('Paper',None,None,node_id='paper')
    add('FrontMatter',None,'paper',node_id='front')
    add('Body',None,'paper',node_id='body')
    add('BackMatter',None,'paper',node_id='back')
    all_sizes=[line['font_size'] for page in pages for line in page['lines']]
    normal=statistics.median(all_sizes) if all_sizes else 12
    back_headings=_back_matter_headings(pages,normal)
    back_page_headers=_back_matter_page_headers(pages,back_headings,normal)
    consumed_heading_lines=set();bibliography_end=None
    bibliography=None;current_entry=None;section_stack=[];mode='front';paragraph=None;previous_line=None;entry_counter=0
    entry_numbering=None
    entry_marker_right=None;entry_content_left=None
    title_added=False
    def append_line(nid,page,line):
        node=by_id[nid];offset=len(node['text'])+1
        node['text']+='\n'+line['text']
        node['provenance'].append({'kind':'source','source_id':'pdf','page_index':page['page_index'],
            'printed_page_label':page['printed_page_label'],'bbox':list(line['bbox']),
            'coordinate_system':'unrotated_top_left_points','rotation':page['rotation'],
            'line_id':line['id'],'text_offsets':[0,len(line['text'])],
            'node_text_start':offset,'node_text_end':offset+len(line['text'])})
    for page in pages:
        for position,line in enumerate(page['lines']):
            text=line['text'].strip()
            if line['id'] in consumed_heading_lines:continue
            if line['id'] in back_page_headers:
                add('UnknownBlock',line['text'],'paper',{'role':'running_header','reason':'small corroborated header before independent back-matter title'},[(page,line)])
                continue
            margin=line['bbox'][1]<50 or line['bbox'][3]>page['height']-35
            if line['id'] in repeated_margins:
                add('UnknownBlock',line['text'],'paper',{'role':'running_header' if line['bbox'][1]<50 else 'running_footer','reason':'repeated page margin'},[(page,line)])
                continue
            if margin and re.fullmatch(r'[ivxlcdmIVXLCDM\d]+',text):
                add('UnknownBlock',line['text'],'paper',{'role':'page_number','reason':'page margin locator'},[(page,line)])
                continue
            if line['id']==bibliography_heading:
                if bibliography is None:bibliography=add('Bibliography',None,'back',{'bibliography_kind':'cited_works'},node_id='bibliography')
                parts=bibliography_parts[line['id']]
                add('Heading','\n'.join(part['text'] for _,part in parts),bibliography,lines=parts)
                consumed_heading_lines.update(part['id'] for _,part in parts[1:])
                mode='bibliography';paragraph=None;current_entry=None;previous_line=None;continue
            back_lines=back_headings.get(line['id'])
            if back_lines or (mode!='bibliography' and _is_back_matter_heading(text)):
                back_lines=back_lines or [(page,line)]
                heading_text='\n'.join(part['text'] for _,part in back_lines)
                if mode=='bibliography':
                    bibliography_end={'line_ids':[part['id'] for _,part in back_lines],
                        'page_index':page['page_index'],'method':'independent_source_back_matter_heading'}
                consumed_heading_lines.update(part['id'] for _,part in back_lines[1:])
                mode='back';paragraph=None;current_entry=None
                back_title=unnumbered_section_title(heading_text)
                kind='Appendix' if re.match(r'附录|Appendix',back_title,re.I) else 'Acknowledgements' if re.match(r'致|Ack',back_title,re.I) else 'Biography'
                section_stack=[(1,add(kind,None,'back'))]
                add('Heading',heading_text,section_stack[-1][1],lines=back_lines)
                previous_line=None;continue
            if mode=='bibliography':
                marker=ENTRY.match(text)
                if marker:
                    marker_style='bracket' if marker.group(1) else 'bare'
                    if entry_numbering is None:
                        if marker.group(1) or current_entry is None:
                            entry_numbering=marker_style
                        else:
                            marker=None
                    elif marker_style!=entry_numbering:
                        marker=None
                if (marker and current_entry is not None and
                        entry_marker_right is not None and entry_content_left is not None):
                    # A bracketed date in the hanging-indent content column is
                    # a continuation. A new column and right-aligned labels remain valid.
                    tolerance=max(1.0,line['font_size']*.12)
                    candidate_left=line['bbox'][0]
                    if (candidate_left>entry_marker_right+tolerance and
                            abs(candidate_left-entry_content_left)<=tolerance):
                        marker=None
                # Once a numbered list is established, publication years,
                # volumes and arXiv continuation lines do not start new entries.
                starts_author=bool(entry_numbering is None and re.match(r'^[A-Za-z\u4e00-\u9fff]',text) and re.search(r'\b(?:18|19|20)\d{2}\b',text) and
                    (current_entry is None or previous_line is None or
                     (page['page_index']==previous_line[0]['page_index'] and line['bbox'][1]-previous_line[1]['bbox'][3]>normal*1.3)))
                if marker or current_entry is None or starts_author:
                    entry_counter+=1
                    key=(marker.group(1) or marker.group(2)) if marker else 'author-year-'+str(entry_counter)
                    current_entry=add('BibliographyEntry',line['text'],bibliography,{'key':key},[(page,line)])
                    entry_marker_right,entry_content_left=_entry_columns(line) if marker else (None,None)
                else:
                    if entry_marker_right is not None and entry_content_left is None:
                        entry_content_left=line['bbox'][0]
                    append_line(current_entry,page,line)
                previous_line=(page,line);continue
            heading=NUMBERED_HEADING.fullmatch(text)
            intro_title = None
            if mode == 'toc' and text.startswith('第') and source_structure._BARE_CHAPTER.fullmatch(text):
                intro_title = _split_intro_title(page, position, normal)
                if intro_title:
                    heading = NUMBERED_HEADING.fullmatch(re.sub(r'\s+', '', text) + ' ' + intro_title['text'].strip())
            english_chapter = source_structure.english_chapter_prefix(text)
            english_heading = (english_chapter and 1 <= len(text[english_chapter.end():]) <= 66
                               and not source_structure._LEADER.search(text))
            named_heading=bool(len(text)<70 and line['font_size']>=normal*1.22 and not re.search(r'[。.!?]$',text))
            source_position = page['page_index'], tuple(line['bbox'])
            abstract_heading = (re.fullmatch(r'Abstract|(?:中文|英文)?摘要', text, re.I)
                                or source_position in recovered_abstract_headings)
            if source_position in image_abstract_starts:
                section_stack=[(1,add('Abstract',None,'front'))];mode='abstract';paragraph=None
                previous_line=None
            contents_heading = source_structure.is_contents_heading(text)
            if mode=='front' and not title_added and not heading and not abstract_heading and not contents_heading:
                add('Title',line['text'],'front',lines=[(page,line)]);title_added=True;previous_line=None;continue
            if abstract_heading:
                section_stack=[(1,add('Abstract',None,'front'))];mode='abstract';paragraph=None
                add('Heading',line['text'],section_stack[-1][1],lines=[(page,line)]);previous_line=None;continue
            if contents_heading:
                section_stack=[(1,add('ToC',None,'front'))];mode='toc';paragraph=None
                add('Heading',line['text'],section_stack[-1][1],lines=[(page,line)]);previous_line=None;continue
            english_title=(english_chapter and english_chapter.end() == len(text)
                           or re.fullmatch(r'Introduction(?:\s+and\s+.{1,50})?|Conclusions?', text, re.I))
            if heading or english_heading or (named_heading and (mode not in {'toc','abstract'} or english_title)):
                level=1 if not heading or heading.group(1) else heading.group(2).count('.')+1
                number=(heading.group(1) or heading.group(2)) if heading else ''
                while section_stack and section_stack[-1][0]>=level:section_stack.pop()
                parent=section_stack[-1][1] if section_stack else 'body'
                sid=add('Section',None,parent,{'number':number,'level':level})
                section_stack.append((level,sid));mode='body';paragraph=None
                heading_lines = [(page, line)]
                if intro_title:
                    heading_lines.append((page, intro_title))
                    consumed_heading_lines.add(intro_title['id'])
                add('Heading','\n'.join(part['text'] for _, part in heading_lines),sid,
                    {'number':number,'level':level},heading_lines)
                previous_line=None;continue
            parent=section_stack[-1][1] if section_stack else 'body'
            caption=re.match(r'^(?:图|表|Figure\s+|Fig\.\s*|Table\s+)([A-Za-z]?\d+(?:[.．-]\d+)*)\s*',text,re.I)
            if caption:
                parent_object=add('Table' if re.match(r'表|Table',text,re.I) else 'Figure',None,parent,{'label':caption.group(1)})
                add('Caption',line['text'],parent_object,{'label':caption.group(1)},[(page,line)])
                paragraph=None;previous_line=None;continue
            can_join=paragraph is not None and previous_line is not None and page['page_index']==previous_line[0]['page_index'] and \
                0<=line['bbox'][1]-previous_line[1]['bbox'][3]<=normal*1.1 and abs(line['bbox'][0]-previous_line[1]['bbox'][0])<normal*3
            if can_join:append_line(paragraph,page,line)
            else:paragraph=add('ToCEntry' if mode=='toc' else 'Paragraph',line['text'],parent,lines=[(page,line)])
            previous_line=(page,line)
    readable=all(page['lines'] for page in pages) and bool(pages)
    ids=[line['id'] for page in pages for line in page['lines']]
    # A protocol completion is not a claim of perfect extraction; ambiguity is explicit.
    complete={'status':'complete','protocol':FRONTEND_VERSION,'evidence_ids':ids[:1]}
    partial={'status':'partial','reason':'one or more pages have no native text; OCR enrichment required'}
    ir={'schema_version':SCHEMA_VERSION,'model_version':MODEL_VERSION,'document_id':'pdf-'+digest[:20],
        'revision':'original-'+FRONTEND_VERSION.rsplit('/',1)[1],
        'source_artifacts':[{'id':'pdf','kind':'pdf','path':str(pdf),'sha256':digest,'page_count':len(pages)}],
        'root_id':'paper','nodes':nodes,'layout':{'pages':pages},
        'coverage':{'pages':dict(complete if readable else partial),
                    'bibliography':{'status':'partial','reason':'main bibliography candidate selected; full field/boundary coverage requires verification'},
                    'reference_uses':{'status':'partial','reason':'numeric and author-year source pass; semantic/OCR coverage verification pending'}},
        'profile':{'id':'archive479-citations-v1'},'metadata':{'frontend_version':FRONTEND_VERSION,'bibliography_heading':bibliography_heading,'bibliography_selection':bibliography_method},'extensions':{}}
    if bibliography_end is not None:ir['metadata']['bibliography_end']=bibliography_end
    if bibliography_observations:
        ir['metadata']['bibliography_observations']=bibliography_observations
    if bibliography_method=='model_error_unlocated':
        ir['coverage']['bibliography']={'status':'partial','reason':'main bibliography unlocated after optional model error; no candidate selected'}
        ir['coverage']['reference_uses']={'status':'partial','reason':'bibliography unlocated; citation binding and semantic coverage remain unverified'}
    if include_citations:attach_citations(ir)
    validate_ir(ir,pdf.parent)
    return ir
