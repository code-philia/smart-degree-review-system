"""Verify native positional tolerances and additive angular error budgets."""

from decimal import Decimal, InvalidOperation
import re
import unicodedata


_NUMBER = r'(?<![\d.])[+\-−]?\d+(?:\.\d+)?(?![\d.])'
_MM = r'(?:mm(?![A-Za-z])|毫米)'
_ARCSEC = r'(?:角秒|arc\s*sec(?:ond)?s?(?![A-Za-z])|′′|″)'
_AXIS_LABEL = r'(?:单轴|分轴|逐轴|各(?:坐标)?轴|每(?:个)?轴|坐标(?:轴)?分量|平移分量)'
_AXIS_METRIC = r'(?:位移|位置|平移|装配|坐标)?(?:偏差|误差)'
_AXIS_MAXIMUM = re.compile(
    rf'(?:最大|峰值)\s*{_AXIS_LABEL}\s*{_AXIS_METRIC}'
    rf'\s*(?:为|是|达到|[:：])?\s*(?P<value>{_NUMBER})\s*{_MM}', re.I)
_COMPONENT_ABSOLUTE_MAXIMUM = re.compile(
    rf'{_AXIS_LABEL}(?:\s*[，,：:]?\s*)(?:中的|中|的)?\s*(?:最大|峰值)绝对{_AXIS_METRIC}'
    rf'\s*(?:为|是|达到|[:：])?\s*(?P<value>{_NUMBER})\s*{_MM}', re.I)
_AXIS_LIMIT = re.compile(rf'(?:±|\+/-)\s*(?P<value>{_NUMBER})\s*{_MM}', re.I)
_REQUIREMENT_BEFORE = re.compile(r'(?:满足|符合|要求|公差|允差|容差|限值|允许(?:偏差|误差))[^，,；;。]{0,24}$')
_REQUIREMENT_AFTER = re.compile(r'^\s*(?:的)?(?:公差|允差|容差|限值|(?:精度)?要求)')
_MEASURED_BEFORE = re.compile(r'(?:实测|实测值|实际|观测|测得|最大|峰值)[^，,；;。]{0,22}(?:为|是|达到|[:：])\s*$')
_ANGLE_SCOPE = re.compile(r'夹角|角度|角偏差|角误差|倾角|转角|旋转')
_ALLOWANCE_LABEL = r'(?:加工|制造|装调|安装|装配)(?:允差|容差|公差|余量|裕量)'
_ALLOWANCES = (
    re.compile(rf'(?P<value>{_NUMBER})\s*{_ARCSEC}\s*(?:的)?\s*{_ALLOWANCE_LABEL}', re.I),
    re.compile(rf'{_ALLOWANCE_LABEL}\s*(?:为|是|[:：])?\s*(?P<value>{_NUMBER})\s*{_ARCSEC}', re.I),
)
_ANGULAR_OBSERVATION = re.compile(
    rf'(?:最大(?:测量)?(?:偏差|误差)|(?:实测|测得|实际)(?:夹角|角度)?(?:偏差|误差))'
    rf'\s*(?:为|是|达到|[:：])?\s*(?P<value>{_NUMBER})\s*{_ARCSEC}', re.I)
_COMBINED_ANGLE = re.compile(
    rf'(?:夹角(?:测量)?误差|角度(?:测量)?误差|(?:合成|综合|总计|累计|总)角?(?:误差|偏差)|误差(?:上限|上界))'
    rf'\s*(?:分别为|为|是|不超过|至多|[:：])?\s*(?P<value>{_NUMBER})\s*{_ARCSEC}', re.I)
_ADDITION = re.compile(r'加上|再加|加计|加以|计入|纳入|考虑|叠加|并计|加[入上]|\+')
_SUBTRACTION = re.compile(r'减去|扣除|减掉|不计(?:入)?|不含|忽略')
_MEASURED_MACHINING = re.compile(
    rf'(?:实际|实测|测得)(?:的)?(?:加工|制造|装调|装配)(?:角度|夹角)?(?:误差|偏差)'
    rf'\s*(?:为|是|[:：])?\s*(?P<value>{_NUMBER})\s*{_ARCSEC}', re.I)
_EXCEEDED_ANGLE = re.compile(
    rf'(?<![不未])(?:超过|高于|大于|不满足)\s*(?P<value>{_NUMBER})\s*{_ARCSEC}'
    r'\s*(?:的)?(?:测量|角度|精度)?(?:要求|公差|允差|限值|上限|标准)', re.I)


def _text(value):
    value = unicodedata.normalize('NFKC', value).replace('\N{MINUS SIGN}', '-')
    return re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', value)


def _sentences(value):
    return re.split(r'[。；;！？!?]', _text(value))


def _axis_limits(text):
    for match in _AXIS_LIMIT.finditer(text):
        left = re.split(r'[，,]', text[:match.start()])[-1]
        right = re.split(r'[，,]', text[match.end():], maxsplit=1)[0]
        if (not _MEASURED_BEFORE.search(left)
                and (_REQUIREMENT_BEFORE.search(left) or _REQUIREMENT_AFTER.match(right))):
            yield Decimal(match['value'])


def _allowances(text):
    return sorted((match for pattern in _ALLOWANCES for match in pattern.finditer(text)), key=lambda match: match.start())


def _declaration_source(declaration, context, grounded_quote):
    quote = declaration['text']
    if context is None:
        return quote
    matches = [span['text'] for span in context.get('abstract_spans', [])
               if span['id'] == declaration.get('abstract_span_id') and grounded_quote(quote, span['text'])]
    return matches[0] if len(matches) == 1 else ''


def _mapped(section, sections, experiments):
    seen = set()
    while section and section not in seen:
        if section in experiments:
            return True
        seen.add(section)
        section = sections.get(section, {}).get('parent_id')
    return False


def _quoted_native_paragraphs(evidence, mapping, model, grounded_quote):
    experiments = set(mapping.get('experiment_section_ids', []))
    sections = model.get('sections', {})
    for cite in evidence:
        quote = cite.get('quote')
        page = cite.get('page')
        if (not isinstance(quote, str) or type(page) is not int
                or cite.get('evidence_role') in ('metric_definition', 'experiment_context')
                or not _mapped(cite.get('section_id'), sections, experiments)):
            continue
        candidates = [block for block in model.get('blocks', [])
                      if block.get('block_type') == 'Paragraph' and block.get('page') == page
                      and (block.get('block_id') == cite.get('block_id')
                           or cite.get('source_node_id') and block.get('source_node_id') == cite['source_node_id'])
                      and grounded_quote(quote, block.get('text') or '')
                      and any(span.get('kind') == 'source' and span.get('source_id') == 'pdf'
                              and span.get('page_index') == page - 1 and span.get('bbox')
                              for span in block.get('provenance') or [])]
        if len(candidates) == 1:
            yield candidates[0], quote


def _axis_proof(expected, declared, source, citations):
    if (expected not in set(_axis_limits(_text(declared)))
            or not any(expected in set(_axis_limits(sentence)) and re.search(_AXIS_LABEL, sentence)
                       for sentence in _sentences(source))):
        return None
    paired_requirement = False
    observations = []
    for block, quote in citations:
        sentences = _sentences(quote)
        for index, sentence in enumerate(sentences):
            measured = [abs(Decimal(match['value'])) for pattern in (_AXIS_MAXIMUM, _COMPONENT_ABSOLUTE_MAXIMUM)
                        for match in pattern.finditer(sentence)]
            if measured:
                surrounding = sentences[max(index - 1, 0):index + 2]
                paired_requirement |= expected in set(_axis_limits(sentence)) or any(
                    re.search(_AXIS_LABEL, part) and expected in set(_axis_limits(part)) for part in surrounding)
                observations.extend((value, block) for value in measured)
    if not paired_requirement:
        return None
    maximum, block = max(observations, key=lambda item: item[0])
    return ({'kind': 'native_per_axis_tolerance', 'limit': str(expected), 'unit': 'mm',
             'observed_axis_maximum': str(maximum), 'page': block['page'], 'block_id': block['block_id']},
            maximum <= expected)


def _angular_budget(quote):
    for sentence in _sentences(quote):
        if not _ANGLE_SCOPE.search(sentence):
            continue
        for allowance in _allowances(sentence):
            prefix = sentence[:allowance.start()]
            after = sentence[allowance.end():]
            connector = prefix[-20:] + allowance[0]
            if not _ADDITION.search(connector) or _SUBTRACTION.search(connector):
                continue
            measurements = list(_ANGULAR_OBSERVATION.finditer(prefix))
            combined = _COMBINED_ANGLE.search(after)
            if not measurements or not combined:
                continue
            measured = abs(Decimal(measurements[-1]['value']))
            extra = Decimal(allowance['value'])
            total = Decimal(combined['value'])
            if extra > 0 and total == measured + extra:
                yield measured, extra, total


def _allowance_proof(expected, declared, source, citations):
    if (expected not in {Decimal(match['value']) for match in _allowances(_text(declared))}
            or not any(_ANGLE_SCOPE.search(sentence) and any(Decimal(match['value']) == expected
                       for match in _allowances(sentence)) for sentence in _sentences(source))):
        return None
    matching = []
    for block, quote in citations:
        text = _text(quote)
        if (any(abs(Decimal(match['value'])) > expected for match in _MEASURED_MACHINING.finditer(text))
                or _EXCEEDED_ANGLE.search(text)):
            return None
        for measured, allowance, total in _angular_budget(quote):
            if allowance != expected:
                return None
            matching.append((measured, total, block))
    if not matching or len({(measured, total) for measured, total, _ in matching}) != 1:
        return None
    measured, total, block = matching[0]
    return ({'kind': 'native_additive_angular_allowance', 'allowance': str(expected), 'unit': '角秒',
             'measured_offset': str(measured), 'combined_bound': str(total),
             'page': block['page'], 'block_id': block['block_id']}, True)


def apply_tolerance_evidence(results, model, mappings, context=None):
    """Use source-declared quantity roles before exact-value statistics checks."""
    from numeric_consistency import grounded_quote

    by_declaration = {mapping['declaration_id']: mapping for mapping in mappings}
    proven = set()
    for row in results:
        if row['status'] not in ('consistent', 'inconsistent') or row['declaration_id'] not in by_declaration:
            continue
        declaration = row['declaration']
        if declaration.get('comparison') != 'absolute':
            continue
        unit = _text(str(declaration.get('unit', ''))).strip()
        verifier = (_axis_proof if re.fullmatch(_MM, unit, re.I) else
                    _allowance_proof if re.fullmatch(_ARCSEC, unit, re.I) else None)
        if verifier is None:
            continue
        try:
            expected = Decimal(str(declaration.get('number', '')))
        except InvalidOperation:
            continue
        if not expected.is_finite() or expected <= 0:
            continue
        declared = declaration['text']
        source = _declaration_source(declaration, context, grounded_quote)
        citations = _quoted_native_paragraphs(row['evidence'], by_declaration[row['declaration_id']],
                                              model, grounded_quote)
        if not (decision := verifier(expected, declared, source, citations)):
            continue
        proof, consistent = decision
        status = 'consistent' if consistent else 'inconsistent'
        if status != row['status']:
            if proof['kind'] == 'native_per_axis_tolerance':
                comparison = '在允许范围内' if consistent else '超出允许范围'
                reason = f"正文记录的最大单轴偏差为 {proof['observed_axis_maximum']} mm，{comparison}（±{proof['limit']} mm）。"
            else:
                reason = (f"正文将 {proof['allowance']} 角秒作为加工允差，计入 {proof['measured_offset']} 角秒的实测偏差后，"
                          f"得到 {proof['combined_bound']} 角秒的合计误差。")
            row.update(model_status=row['status'], model_reason=row['reason'], status=status, reason=reason)
            if consistent:
                row['suggestion'] = ''
        row['tolerance_evidence'] = proof
        proven.add(row['declaration_id'])
    return proven
