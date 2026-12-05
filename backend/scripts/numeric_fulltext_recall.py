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
        number_value, numeric_values, retrieval_signals,
    )
    from numeric_native_tables import native_caption_context, preferred_table_alternatives

    paths = _section_paths(model['sections'])
    known = {candidate['block_id'] for candidate in current}
    identities = {'method', 'dataset', 'condition', 'baseline'}
    has_identity = any(declaration.get(field) for field in identities)
    expected_unit = _canonical_result_unit(_NATIVE_RESULT_UNIT.fullmatch(str(declaration.get('unit') or '').strip()))
    expected_values = numeric_values(str(declaration.get('number') or ''))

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
    from numeric_consistency import numeric_values, require, resolve_citations, retrieval_signals, validated_results, verifier_prompt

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
            expected = numeric_values(str(declaration['number']))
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
