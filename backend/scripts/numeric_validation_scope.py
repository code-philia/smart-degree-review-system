"""Source roles for native archive validation and equivalent gray-level bounds."""
from decimal import Decimal
import re


_COUNT = r'(?<![\d.])(?:\d{1,3}(?:,\d{3})+(?![\d,])|\d+)(?![\d.])'
_DECIMAL = r'\d+(?:\.\d+)?'
_STUDY = r'研究[一二三四五六七八九十\d]+'
_ARCHIVE = re.compile(rf'在\s*{_STUDY}\s*[（(](?P<inputs>[^（）()。；;]{{1,140}})[）)]\s*中完成(?:了)?全档案系统验证')
_ARCHIVE_COUNTS = (
    re.compile(rf'(?P<count>{_COUNT})\s*名\s*参与者'),
    re.compile(rf'(?P<count>{_COUNT})\s*条\s*\d+\s*[-‑–]\s*DoF\s*自由探索回放', re.I),
    re.compile(rf'(?P<count>{_COUNT})\s*对\s*逐帧头眼记录'),
)
_DOF = re.compile(r'(?<![A-Za-z0-9_.])(?P<count>\d{1,2})\s*[-‑–]\s*DoF(?![A-Za-z0-9_])', re.I)
_RENDER_FRAMES = re.compile(
    rf'跨独立进程\s*(?P<count>{_COUNT})\s*帧\s*离线重渲染\s*RGB\s*(?:均方根误差|RMSE)', re.I)
_BLIND_SAMPLE = re.compile(rf'(?P<count>{_COUNT})\s*例\s*双盲人工语义抽检\s*评定一致率')
_STUDY_POPULATION = re.compile(
    rf'在\s*(?P<count>{_COUNT})\s*人次(?:\s*[（(][^（）()。；;]{{1,100}}[）)])?\s*中实施(?:了)?(?P<study>{_STUDY})')
_REPOSITIONING_TRIAL = re.compile(
    rf'(?:经(?:过)?|进行(?:了)?|完成(?:了)?)\s*(?P<count>{_COUNT})\s*次\s*'
    r'(?:正\s*反\s*向|往\s*复|双\s*向|重\s*复)\s*(?:回\s*位|复\s*位|回\s*零|定\s*位)\s*[,，]\s*'
    r'(?=[^。；;！？]{0,100}?(?:偏\s*差|误\s*差|精\s*度|位\s*移|重\s*复\s*性))')
_ANGULAR_TEST_POSE = re.compile(
    rf'(?:在|于|和|与|及|、)\s*[+\-−]?\s*(?P<count>{_DECIMAL})\s*°\s*'
    r'(?:姿\s*态|方\s*位\s*角?|倾\s*角|俯\s*仰\s*角)\s*(?:条\s*件\s*)?下')
_GRAY_METRIC = r'RGB\s*(?:均方根误差|RMSE)'
_GRAY_BOUNDS = re.compile(
    rf'{_GRAY_METRIC}\s*(?:均)?\s*(?:低于|小于|<)\s*(?P<coarse>{_DECIMAL})\s*(?:个\s*)?灰度级'
    rf'\s*[（(]\s*(?:≤|<=)\s*(?P<tight>{_DECIMAL})(?:\s*(?:个\s*)?灰度级)?\s*[）)]', re.I)
_RENDER_VALIDATION_HEADING = re.compile(r'(?:\d+(?:\.\d+)*\s*)?跨独立进程离线回放像素级一致性验证')
_RENDER_PARENT_HEADING = re.compile(r'(?:\d+(?:\.\d+)*\s*)?时空对齐与可复核回放验证')
_NATIVE_RENDER_BOUND = re.compile(rf'(?:渲染\s*)?{_GRAY_METRIC}\s*(?:≤|<=)\s*{_DECIMAL}', re.I)


def _compact(value):
    return re.sub(r'\s+', '', str(value or ''))


def validation_scope_tokens(source):
    """Map local literal offsets to their directly stated setup or identifier role."""
    roles = {match.span('count'): 'identifier' for match in _DOF.finditer(source)}
    for frame in _ARCHIVE.finditer(source):
        for pattern in _ARCHIVE_COUNTS:
            for match in pattern.finditer(source, *frame.span('inputs')):
                roles[match.span('count')] = 'setup'
    for pattern in (_RENDER_FRAMES, _BLIND_SAMPLE, _STUDY_POPULATION, _REPOSITIONING_TRIAL, _ANGULAR_TEST_POSE):
        for match in pattern.finditer(source):
            roles[match.span('count')] = 'setup'
    return roles


def is_study_population_declaration(declaration, span):
    """Identify a locator row that only repeats the stated study population."""
    if (declaration.get('abstract_span_id') != span.get('id')
            or declaration.get('metric') != '人次' or declaration.get('unit') != '人次'):
        return False
    source = span['text']
    supplied = _compact(declaration.get('text'))
    number = str(declaration.get('number', '')).replace(',', '')
    if not supplied or supplied not in _compact(source) or not re.fullmatch(r'\d+', number):
        return False
    for match in _STUDY_POPULATION.finditer(source):
        written = match['count']
        if (int(number) == int(written.replace(',', '')) and declaration.get('condition') == match['study']
                and _compact(written) + '人次' in supplied):
            return True
    return False


def entailed_gray_bound_offsets(declaration, span):
    """Return only the coarser number proved by a quoted, stricter bound."""
    if (declaration.get('abstract_span_id') != span.get('id')
            or not re.fullmatch(_GRAY_METRIC, _compact(declaration.get('metric')), re.I)
            or _compact(declaration.get('unit')) not in {'', '灰度级', '个灰度级'}):
        return set()
    source, start = span['text'], span.get('start')
    quoted = _compact(declaration.get('text'))
    written = str(declaration.get('number', ''))
    if type(start) is not int or not quoted or quoted not in _compact(source) or not re.fullmatch(_DECIMAL, written):
        return set()
    value = Decimal(written)
    return {(start + m.start('coarse'), start + m.end('coarse')) for m in _GRAY_BOUNDS.finditer(source)
            if Decimal(m['tight']) == value < Decimal(m['coarse']) and _compact(m[0]) in quoted}


def gray_parent_result_sections(declaration, model, experiment_ids, native_heading):
    """Identify a native parent result summary for the selected replay experiment."""
    source = declaration.get('text') or ''
    span = {'id': declaration.get('abstract_span_id'), 'text': source, 'start': 0}
    if not (_RENDER_FRAMES.search(source) and entailed_gray_bound_offsets(declaration, span)):
        return set()
    sections = model['sections']
    parents = set()
    for section_id in experiment_ids:
        child = sections[section_id]
        parent_id = child.get('parent_id')
        parent = sections.get(parent_id, {})
        if (_RENDER_VALIDATION_HEADING.fullmatch(_compact(child.get('title')))
                and _RENDER_PARENT_HEADING.fullmatch(_compact(parent.get('title')))
                and native_heading(model, child) and native_heading(model, parent)):
            parents.add(parent_id)
    return parents


def is_native_gray_bound(block):
    page = block.get('page')
    return (type(page) is int and block.get('block_type') == 'Paragraph'
            and bool(_NATIVE_RENDER_BOUND.fullmatch((block.get('text') or '').strip()))
            and any(src.get('kind') == 'source' and src.get('source_id') == 'pdf' and src.get('page_index') == page - 1
                    and src.get('bbox') for src in block.get('provenance') or []))
