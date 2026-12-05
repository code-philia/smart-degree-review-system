"""Locate original risk-inventory and intervention measurements."""

import re
import unicodedata


_SECTION_NUMBER = r'(?:\d+(?:\.\d+)*[.、]?)?'
_INVENTORY_HEADING = re.compile(rf'{_SECTION_NUMBER}(?:供应链)?风险识别清单')
_INTERVENTION_HEADING = re.compile(rf'{_SECTION_NUMBER}实施应用的?效果验证')
_INVENTORY_METRIC = re.compile(r'(?:核心|关键)?风险(?:事件)?(?:项目?|条目)?(?:总)?数(?:量)?')
_ABSTRACT_INVENTORY = re.compile(r'(?:交叉识别|筛选)[^。；;！？]{0,28}?(?:形成|得到|获得)[^。；;！？]{0,12}?\d+项(?:核心|关键)风险')
_OBSERVED_INVENTORY = re.compile(r'(?:筛选)?(?:得[到出]|识别出|确定了?|形成(?:包含)?)\d+项(?:核心|关键)风险(?:事件|事项|项目)?')
_HYPOTHETICAL = re.compile(r'预计|预期|计划|假[设如]|如果|目标是|拟(?:通过|采用|筛选)')
_RISK_GRADES = r'A[、,和及与]B等级风险(?:事件)?发生次数'
_RISK_LOSS = r'风险事件(?:总)?损失'
_CHANGE = r'(?:均)?(?:下降|减少|降低|增加|上升|提高|变化)'
_METRICS = {
    _RISK_GRADES: (r'A等级风险(?:事件)?发生次数', r'B等级风险(?:事件)?发生次数'),
    _RISK_LOSS: (rf'{_RISK_LOSS}(?:\((?:万|亿)?元\))?',),
}
_HISTORICAL_COMPARISON = re.compile(r'(?:与|较|相较于)前(?:三|3)年(?:历史)?(?:同期)?(?:风控|风险控制)?数据(?:相)?比?')
_YEAR = re.compile(r'(?<!\d)((?:19|20)\d{2})年')
_NUMBER = r'[+\-−]?\d+(?:,\d{3})*(?:\.\d+)?'
_TABLE_RATE = re.compile(rf'(?:[↑↓]|{_CHANGE})?{_NUMBER}%')
_RISK_DISCIPLINE = re.compile(r'风险|危险|失效|安全|HAZOP|LOPA|FTA', re.I)
_RISK_RESULT_SCOPE = re.compile(r'(?:分析|评[估价]|分级)结果|(?:高(?:后果|风险))?场景识别|割集分析|重要度分析')
_RISK_RESULT_READING = re.compile(
    rf'(?:分析|识别)(?:出|了)?(?:偏差)?{_NUMBER}条(?:偏差)?'
    rf'|筛选(?:出|了)?(?:{_NUMBER}|[一二两三四五六七八九])个高(?:后果|风险)场景'
    rf'|(?:残余频率|残余风险)(?:为|是|等于|降至|超出[^，。；]{{1,14}}){_NUMBER}'
    rf'|{_NUMBER}(?:条|个)(?:(?:一|二|三|最小)阶?|最小)割集')


def _compact(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text or '')))


def risk_analysis_observation(title, sentence):
    """Admit quantitative risk results as evidence scopes alongside experiments."""
    title, sentence = _compact(title), _compact(sentence)
    if (_RISK_RESULT_SCOPE.search(title) and _RISK_DISCIPLINE.search(title + sentence)
            and not _HYPOTHETICAL.search(sentence) and (match := _RISK_RESULT_READING.search(sentence))):
        return match[0]
    return None


def _chapter_id(sections, section_id):
    seen = set()
    while section_id in sections and section_id not in seen:
        seen.add(section_id)
        parent_id = sections[section_id].get('parent_id')
        if parent_id is None:
            return section_id
        section_id = parent_id
    return None


def _inventory_evidence(model, section_id):
    for block in model.get('blocks', []):
        page = block.get('page')
        if (block.get('section_id') != section_id or block.get('block_type') != 'Paragraph'
                or type(page) is not int or not block.get('source_node_id')
                or not any(p.get('kind') == 'source' and p.get('source_id') == 'pdf'
                           and p.get('page_index') == page - 1 and p.get('bbox')
                           for p in block.get('provenance') or [])):
            continue
        clauses = re.split(r'[。；;！？]', _compact(block['text']))
        if any(_OBSERVED_INVENTORY.search(clause) and not _HYPOTHETICAL.search(clause) for clause in clauses):
            yield {'source_node_id': block['source_node_id'], 'page': page, 'kind': 'risk_inventory'}


def _intervention_evidence(model, section_id, year, labels):
    expected_headers = [*(f'{n}年业务周期' for n in range(year - 3, year)),
                        '前三年平均值', f'{year}年业务周期', '变化率']
    for table in model.get('tables', []):
        matrix = table.get('matrix') or []
        source_ids = table.get('source_node_ids') or []
        page = table.get('page')
        if (table.get('section_id') != section_id or table.get('reliability') != 'reliable'
                or table.get('native_cells_grounded') is not True or table.get('cross_page')
                or len(source_ids) != 1 or type(page) is not int or not matrix):
            continue
        if [_compact(cell) for cell in matrix[0]] != ['统计指标', *expected_headers]:
            continue
        observed = [tuple(_compact(cell) for cell in row) for row in matrix[1:] if len(row) == len(matrix[0])]
        for label in labels:
            matched = [row for row in observed if re.fullmatch(label, row[0])]
            if (len(matched) != 1 or any(not re.fullmatch(_NUMBER, cell) for cell in matched[0][1:-1])
                    or not _TABLE_RATE.fullmatch(matched[0][-1])):
                break
        else:
            yield {'source_node_id': source_ids[0], 'page': page, 'kind': 'risk_intervention',
                   'table_id': table['table_id']}


def _intervention_conditions(metric, source):
    if not (_HISTORICAL_COMPARISON.search(source) and re.search(r'实施|应用', source)
            and re.search(r'业务周期|业务期间|业务时段', source)):
        return None
    years = set(_YEAR.findall(source))
    if len(years) != 1:
        return None
    for pattern, labels in _METRICS.items():
        if re.fullmatch(rf'{pattern}{_CHANGE}(?:比例|率)', metric) and re.search(rf'{pattern}{_CHANGE}', source):
            return int(next(iter(years))), labels
    return None


def source_owned_risk_section(declaration, model, *, native_heading):
    """Return a unique native evidence scope, leaving quantities to the verifier."""
    metric = _compact(declaration.get('metric'))
    source = _compact(declaration.get('source_context'))
    unit = _compact(declaration.get('unit'))
    comparison = declaration.get('comparison')
    if (unit == '项' and comparison == 'absolute' and _INVENTORY_METRIC.fullmatch(metric)
            and _ABSTRACT_INVENTORY.search(source)):
        heading, evidence, conditions = _INVENTORY_HEADING, _inventory_evidence, ()
    elif (unit == '%' and comparison == 'relative' and (conditions := _intervention_conditions(metric, source))):
        heading, evidence = _INTERVENTION_HEADING, _intervention_evidence
    else:
        return None
    sections = model.get('sections', {})
    witnesses = []
    for section_id, section in sections.items():
        if heading.fullmatch(_compact(section.get('title'))) and native_heading(model, section):
            owner = _chapter_id(sections, section_id)
            if owner and owner != section_id:
                witnesses.extend(dict(witness, chapter_id=owner, section_id=section_id)
                                 for witness in evidence(model, section_id, *conditions))
    return witnesses[0] if len(witnesses) == 1 else None
