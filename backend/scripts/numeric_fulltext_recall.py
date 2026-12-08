"""Search native body evidence again when a claim has no reliable verdict."""

import re


_NON_RESULT_SECTION = re.compile(
    r'^(?:(?:[0-9.]+|第[一二三四五六七八九十0-9]+章)\s*)?'
    r'(?:摘要|绪论|引言|相关工作|文献综述|研究背景|参考文献|致谢|目录|'
    r'abstract\b|introduction\b|related work\b|literature review\b|'
    r'background\b|references\b|bibliography\b|acknowledg\w*|contents\b)', re.I)
_RESULT_SECTION = re.compile(
    r'实验|实测|验证|评估|评测|性能|测量|结果|案例|对比|分析|'
    r'\b(?:experiment\w*|evaluat\w*|validat\w*|measurement\w*|results?|findings|comparison\w*)\b', re.I)
_AUTHORED_RESULT = re.compile(
    r'本(?:文|研究|实验|试验|方法|模型|系统)|实测|测得|实验结果|试验结果|'
    r'\b(?:our|we measured|measured|experimental results?)\b', re.I)
_TEST_COHORT = re.compile(
    r'(?<![\d.,])(?P<count>\d+(?:,\d{3})*)\s*'
    r'(?:(?P<chinese>组|次|例|名|份|条|个)'
    r'(?=(?P<subject>(?:(?!训练|调参)[\u3400-\u9fff]){0,12}?)(?:测试|验证|试验|实验|评估))'
    r'|(?:test|experiment(?:al)?|validation|evaluation)\s+(?P<english>cases?|samples?|trials?|groups?|participants?)\b)',
    re.I,
)
_OBSERVED_DURATION_PREFIX = re.compile(
    r'\s*(?:仅(?:为)?|约(?:为)?|为|是|达到?|was|is|of|only|approximately)?\s*', re.I)
_UNMEASURED_DURATION = re.compile(r'预计|预期|计划|假设|设定|并未|未能|\b(?:expected|planned|hypothetical)\b', re.I)
_RECOGNITION_RATE_NAMES = {'识别率', '识别准确率', '识别成功率', '识别正确率'}
_METHOD_JOIN = re.compile(r'与|和|及|结合|融合|[+＋&＆]|\band\b', re.I)
_METHOD_COMPARISON = re.compile(r'[，,。；;]|优于|相比|比较|对比|高于|低于|\b(?:versus|vs\.?)\b', re.I)


def _test_cohorts(text):
    return {(match['count'].replace(',', ''), match['chinese'] or match['english'].lower().rstrip('s'))
            for match in _TEST_COHORT.finditer(text)}


def cohort_measurement_target(declaration):
    """Prepare a witnessed time or percentage reading for a declared test cohort."""
    from numeric_consistency import _ACQUISITION_DURATION, _NUMBER, normalized

    unit = declaration.get('unit') or ''
    percentage = unit in {'%', '％'}
    if (declaration.get('comparison') not in (None, '', 'absolute')
            or not (percentage or _ACQUISITION_DURATION.fullmatch(f'0 {unit}'))):
        return None
    metric = normalized(declaration.get('metric') or '')
    condition = normalized(declaration.get('condition') or '')
    cohorts = _test_cohorts(condition)
    method = declaration.get('method') or ''
    method_names = [normalized(part) for part in re.split(r'[+＋&＆]', method)] if method.strip() else []
    if not metric or len(cohorts) != 1 or not all(len(part) >= 3 for part in method_names):
        return None
    subjects = {match['subject'] for match in _TEST_COHORT.finditer(condition) if match['subject']}
    aliases = _RECOGNITION_RATE_NAMES if percentage and metric in _RECOGNITION_RATE_NAMES else {metric}
    metric_pattern = '(?:' + '|'.join(re.escape(alias) for alias in sorted(aliases)) + ')'
    reading = rf'{_NUMBER.pattern}\s*[%％]' if percentage else _ACQUISITION_DURATION.pattern
    bound = rf'{metric_pattern}{_OBSERVED_DURATION_PREFIX.pattern}{reading}'
    if percentage:
        bound += rf'|(?:实现|达到|测得|取得|获得)\s*{reading}(?:的)?[\u3400-\u9fff]{{0,12}}?{metric_pattern}'
    methods = tuple(re.compile(rf'(?<![A-Za-z0-9_-]){re.escape(part)}(?![A-Za-z0-9_-])', re.I)
                    for part in method_names)
    return re.compile(bound, re.I), cohorts, subjects, methods


def _cohort_method_matches(statement, methods):
    end = 0
    for name in methods:
        match = name.search(statement, end)
        if not match:
            return False
        if end:
            join = statement[end:match.start()]
            if len(join) > 40 or not _METHOD_JOIN.search(join) or _METHOD_COMPARISON.search(join):
                return False
        end = match.end()
    return True


def native_cohort_measurement_witness(target, block):
    from numeric_consistency import _BACKGROUND_ATTRIBUTION, _native_result_paragraph, normalized

    if not target or not _native_result_paragraph(block):
        return False
    measurement, cohorts, subjects, methods = target
    for statement in re.split(r'[。；;！？!?]|(?<!\d)\.\s+|\.\s+(?=[A-Z])', normalized(block['text'])):
        if (_BACKGROUND_ATTRIBUTION.search(statement) or _UNMEASURED_DURATION.search(statement)
                or _test_cohorts(statement) != cohorts or not _cohort_method_matches(statement, methods)
                or (not methods and any(subject not in statement for subject in subjects))):
            continue
        if measurement.search(statement):
            return True
    return False


def _section_paths(sections):
    paths = {}
    for section_id in sections:
        path, seen = [], set()
        current = section_id
        while current in sections and current not in seen:
            seen.add(current)
            section = sections[current]
            path.append({'section_id': current, 'title': section.get('title') or ''})
            current = section.get('parent_id')
        paths[section_id] = list(reversed(path))
    return paths


def add_fulltext_candidates(declaration, current, model):
    """Scan all source blocks. Send only relevant measurements with verifiable provenance."""
    from numeric_consistency import (
        _BACKGROUND_ATTRIBUTION, _HYPOTHETICAL_RESULT, _NATIVE_RESULT_UNIT, _NUMBER,
        _canonical_result_unit, _locator_source_unit, _physical_table_candidate, _table_quote,
        number_value, numeric_declaration_values, numeric_values, retrieval_signals,
    )
    from numeric_native_tables import native_caption_context, preferred_table_alternatives

    paths = _section_paths(model['sections'])
    known = {candidate['block_id'] for candidate in current}
    identities = {'method', 'dataset', 'condition', 'baseline'}
    has_identity = any(declaration.get(field) for field in identities)
    expected_unit = _canonical_result_unit(_NATIVE_RESULT_UNIT.fullmatch(str(declaration.get('unit') or '').strip()))
    expected_values = numeric_declaration_values(declaration)

    def rank(source):
        path = paths.get(source['section_id'], [])
        titles = [section['title'] for section in path]
        if any(_NON_RESULT_SECTION.search(title.strip()) for title in titles):
            return None
        if not numeric_values(source['text']):
            return None
        score, signals = retrieval_signals(declaration, source)
        kinds = {signal['kind'] for signal in signals}
        context_score, context_signals = retrieval_signals(
            declaration, {**source, 'text': source['text'] + '\n' + '\n'.join(titles)})
        context_kinds = {signal['kind'] for signal in context_signals}
        if 'metric' not in context_kinds and 'sample_count' not in kinds:
            return None
        if has_identity and not (identities & context_kinds or 'literal_percentage_measurement' in kinds):
            return None
        if not (any(_RESULT_SECTION.search(title) for title in titles)
                or _AUTHORED_RESULT.search(source['text'])):
            if not (expected_unit and expected_values and 'metric' in kinds and identities & context_kinds):
                return None
            matching_values = {number_value(hit) for hit in _NUMBER.finditer(source['text'])
                               if _locator_source_unit(source['text'], hit.end()) == expected_unit}
            if not expected_values <= matching_values:
                return None
        return max(score, context_score), path

    hits = []
    for block in model['blocks']:
        if (block['block_id'] in known or block['block_type'] != 'Paragraph'
                or not any(span.get('bbox') for span in block.get('provenance') or [])):
            continue
        if (_BACKGROUND_ATTRIBUTION.search(block['text'])
                or _HYPOTHETICAL_RESULT.match(block['text'].lstrip())):
            continue
        placement = rank(block)
        if placement:
            hits.append((placement, block))
    for table in preferred_table_alternatives(model.get('tables', [])):
        if table['table_id'] in known or table.get('reliability') != 'reliable' or not table.get('bbox'):
            continue
        table = {**table, 'native_caption_context': native_caption_context(table, model)}
        placement = rank({'text': _table_quote(table, declaration), 'section_id': table.get('section_id'),
                          'block_type': 'StructuredTable'})
        if placement:
            hits.append((placement, _physical_table_candidate(table, declaration, 0)))

    hits.sort(key=lambda hit: (-hit[0][0], hit[1]['page'], hit[1]['block_id']))
    expanded, chars = [], 0
    for index, ((_, path), block) in enumerate(hits, start=1):
        if len(expanded) >= 12 or chars + len(block['text']) > 14000:
            continue
        chars += len(block['text'])
        expanded.append({**block, 'declaration_id': declaration['id'],
                         'candidate_id': f"{declaration['id']}:full{index}",
                         'retrieval_rank': index, 'is_primary': True,
                         'source_section_path': path, 'context': []})
    return expanded, len(hits)


def recover_verifier_results(structure, results, candidates, errors, model, call, *, compact_available):
    """Retry only affected claims and retain earlier valid answers and citations."""
    from numeric_consistency import (numeric_declaration_values, numeric_values, require, resolve_citations,
                                     retrieval_signals, validated_results, verifier_prompt)

    group_errors = {issue['declaration_id'] for issue in errors if issue.get('declaration_id')}
    unassigned_errors = [issue for issue in errors if not issue.get('declaration_id')]
    recoveries = []
    for index, previous in enumerate(results):
        declaration = previous['declaration']
        did = declaration['id']
        failed = did in group_errors
        recheck_warning = not failed and previous['status'] == 'inconsistent'
        if not failed and previous['status'] not in {'inconclusive', 'inconsistent'}:
            continue
        scoped = [candidate for candidate in candidates if candidate['declaration_id'] == did]
        expanded, matching = add_fulltext_candidates(declaration, scoped, model)
        if not failed and not expanded:
            continue
        if recheck_warning:
            expected = numeric_declaration_values(declaration)
            direct_matches = {
                candidate['candidate_id'] for candidate in expanded
                if expected and expected <= numeric_values(candidate['text'])
                and any(signal['kind'] == 'metric' for signal in retrieval_signals(declaration, candidate)[1])
            }
            if not direct_matches or matching > len(expanded):
                continue
        task = {**structure, 'declarations': [declaration],
                'mappings': [mapping for mapping in structure['mappings'] if mapping['declaration_id'] == did]}
        fresh = scoped + expanded
        prompt = verifier_prompt(task, fresh)
        if len(prompt) > 100000 or (failed and matching > len(expanded)):
            # The ordinary per-item evidence stays available if the combined
            # packet cannot fit. A recall-only result may not replace it.
            if not failed:
                continue
            fresh, expanded = scoped, []
            prompt = verifier_prompt(task, fresh)
        attempts = []
        recovery = {'declaration_id': did, 'fulltext_matches': matching,
                    'added_sources': [candidate['block_id'] for candidate in expanded],
                    'attempts': attempts}
        recoveries.append(recovery)
        new_ids = {candidate['candidate_id'] for candidate in expanded}
        for attempt in range(2):
            try:
                require(len(prompt) <= 100000, 'single declaration context exceeds budget')
                instruction = (
                    'numeric_verifier_retry：根据这一项的原始证据独立核验，只返回这一项完整的JSON。'
                    '如有全文补检证据，须逐条核对指标、样本、方法和工况。'
                    '仅有相同数字、引文或其他实验条件时不得作一致或不一致定论。'
                )
                if recheck_warning:
                    instruction += (
                        '核对全文中直接给出摘要数值的新证据与原候选是否属于同一指标、样本、方法和工况。'
                        '只有新证据明确支持原声明、且能用原文说明其他数值属于不同情形，才可改判一致。'
                    )
                output = call(instruction + '\n' + prompt, compact=bool(attempt) and compact_available)
                reviewed, problems = validated_results(resolve_citations(output, fresh), [declaration], fresh)
            except Exception as exc:
                attempts.append({'type': type(exc).__name__, 'message': str(exc)})
                continue
            attempts.append({'diagnostics': problems})
            if problems:
                continue
            row, = reviewed
            cited_new = new_ids & {evidence['candidate_id'] for evidence in row['evidence']}
            if recheck_warning and (row['status'] != 'consistent' or not cited_new & direct_matches):
                break
            if not failed and (not cited_new or (matching > len(expanded) and row['status'] != 'inconclusive')):
                break
            results[index] = row
            candidates.extend(expanded)
            errors = [issue for issue in errors if issue.get('declaration_id') != did]
            recovery['accepted'] = True
            break
    discarded_extras = unassigned_errors and len(results) == len(structure['declarations']) and all(
        review['status'] != 'execution_error' for review in results)
    if discarded_extras:
        # Extraneous model IDs cannot invalidate a complete set of
        # independently validated results for the expected declarations.
        errors = [issue for issue in errors if issue.get('declaration_id')]
    return errors, recoveries, unassigned_errors if discarded_extras else []
