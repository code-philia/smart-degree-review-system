"""Locate experimental evidence for reported operating-state counts."""

import re
import unicodedata


_NUMBERED_SECTION = r'(?:\d+(?:\.\d+)*[.、]?)?'
_FILTER_HEADING = re.compile(rf'{_NUMBERED_SECTION}(?:[一二两三四五六七八九十\d]+级级联)?多状态可重构滤波器')
_EXPERIMENT_HEADING = re.compile(rf'{_NUMBERED_SECTION}原型实现(?:与|和|及)实验验证')
_METRIC = re.compile(r'(?:工作|运行)状态(?:总)?数(?:量)?')
_CONFIGURATION = re.compile(
    r'(?:由|通\s*过|采\s*用)\s*(?P<channels>[一二两三四五六七八九]|\d+)\s*(?:个\s*)?通\s*道'
    r'\s*(?:滤\s*波\s*器\s*)?(?P<potential>可\s*)?实\s*现\s*(?P<states>\d+)\s*种\s*(?:工\s*作|运\s*行)\s*状\s*态'
)
_OBSERVED = re.compile(
    r'(?:得到|获得|测得|实测得到|给出(?:了)?)\d+种(?:工作|运行)?状态下的'
    r'(?:仿真(?:[、和与及]实测)?|实测(?:[、和与及]仿真)?)传输响应'
)
_UNOBSERVED = re.compile(r'预期|预计|如果|假[定设如]|计划|旨在|目标是|理论上|拟(?:通过|采用|测量|得到)|用于')


def operating_state_tokens(source):
    """Return original offsets for achieved state counts, excluding channel counts."""
    offsets = set()
    for clause in re.finditer(r'[^。；;！？]+', source):
        if _UNOBSERVED.search(_compact(clause.group())):
            continue
        for match in _CONFIGURATION.finditer(clause.group()):
            if not match['potential']:
                start, end = match.span('states')
                offsets.add((clause.start() + start, clause.start() + end))
    return offsets


def _compact(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value or '')))


def _channel_counts(text):
    digits = dict(zip('一二三四五六七八九两', '1234567892'))
    return {digits.get(match['channels'], match['channels']) for match in _CONFIGURATION.finditer(text)}


def _native_paragraphs(model, section_id):
    for block in model.get('blocks', []):
        page = block.get('page')
        if (block.get('section_id') == section_id and block.get('block_type') == 'Paragraph'
                and block.get('source_node_id') and type(page) is int
                and any(source.get('kind') == 'source' and source.get('source_id') == 'pdf'
                        and source.get('page_index') == page - 1 and source.get('bbox')
                        for source in block.get('provenance') or [])):
            yield block, _compact(block['text'])


def source_owned_operating_state_section(declaration, model, *, native_heading):
    """Route by device configuration and experiment type independently of the count."""
    if (declaration.get('comparison') != 'absolute' or _compact(declaration.get('unit')) != '种'
            or not _METRIC.fullmatch(_compact(declaration.get('metric')))):
        return None
    channels = _channel_counts(_compact(declaration.get('source_context')))
    if len(channels) != 1:
        return None
    sections = model.get('sections', {})
    found = []
    for section_id, section in sections.items():
        if not (_EXPERIMENT_HEADING.fullmatch(_compact(section.get('title'))) and native_heading(model, section)):
            continue
        config_id = section.get('parent_id')
        config = sections.get(config_id, {})
        if not (_FILTER_HEADING.fullmatch(_compact(config.get('title'))) and native_heading(model, config)):
            continue
        chapter_id = config.get('parent_id')
        if chapter_id not in sections or sections[chapter_id].get('parent_id') is not None:
            continue
        configurations = [(block, values) for block, text in _native_paragraphs(model, config_id)
                          if (values := _channel_counts(text))]
        if len(configurations) != 1 or configurations[0][1] != channels:
            continue
        for block, text in _native_paragraphs(model, section_id):
            clauses = re.split(r'[。；;！？]', text)
            if any(_OBSERVED.search(clause) and not _UNOBSERVED.search(clause) for clause in clauses):
                found.append({'chapter_id': chapter_id, 'section_id': section_id,
                              'configuration_node_id': configurations[0][0]['source_node_id'],
                              'source_node_id': block['source_node_id'], 'page': block['page'],
                              'kind': 'measured_operating_states'})
    return found[0] if len(found) == 1 else None
