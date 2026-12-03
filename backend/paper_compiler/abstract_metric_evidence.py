"""Locate explicit metric-and-direction evidence for bilingual abstract review.

The returned indices identify candidate target sentences. An empty list does
not indicate a missing translation: unrecognized paraphrases require review.
"""
import re
from decimal import Decimal
from unicodedata import normalize


_DEPENDENCY = (r'(?:(?:the|these|those|such)\s+)?'
               r'(?:(?:loop[- ]?carried|inter[- ]?iteration|data|control|resource|scheduling)\s+)?'
               r'(?:dependenc(?:y|ies)|constraints?)')
_PIPELINE = r'(?:pipelining|pipeline execution)(?: and (?:parallel execution|operator parallelism))?'
_METHOD = r'(?:dependenc(?:e|y) anal-?ysis|loop transformations?|hardware mapping)'
_GENERAL_PIPELINING_EN = re.compile(
    r'(?:at the (?:operator|loop|hardware) level,\s*)?'
    rf'(?:{_DEPENDENCY}\s+(?:(?:may|can|might)\s+)?(?:limit|constrain|restrict|hinder)s?\s+{_PIPELINE}|'
    rf'{_PIPELINE}\s+(?:is|are|may be|can be)\s+(?:limited|constrained|restricted|hindered)(?: by {_DEPENDENCY})?)'
    rf'(?:,\s*requiring\s+{_METHOD}(?:(?:,\s*(?:and\s+)?|\s+and\s+){_METHOD})*'
    r'(?: at (?:different|multiple) abstraction levels)?)?\.?', re.I)
_GENERAL_PIPELINING_ZH = re.compile(
    r'(?:在(?:算子|循环|硬件)层(?:面|级)?[,，]?)?'
    r'(?:循环(?:携带|间)?依赖|数据依赖|控制依赖|资源约束|调度约束|这些依赖)(?:关系)?'
    r'(?:可能|会|可)?(?:限制|制约|约束|阻碍)(?:了)?流水线(?:化|执行)?'
    r'(?:[和与及](?:并行执行|算子并行度))?[。.]?')


def generic_metric_context(metric, target_text):
    """Recognize an entire broad statement; an unfamiliar clause always defers to review."""
    if metric != 'initiation_interval' or not isinstance(target_text, str):
        return False
    text = normalize('NFKC', target_text)
    text = re.sub(r'(?<=[A-Za-z])-\s+(?=[A-Za-z])', '', text)
    text = ' '.join(text.split())
    return bool(_GENERAL_PIPELINING_EN.fullmatch(text) or _GENERAL_PIPELINING_ZH.fullmatch(text))


_EN_STARTS = (r'(?:consecutive|successive)\s+(?:(?:loop|pipeline|iteration|task)\s+)?'
              r'(?:starts?|launches|initiations|iterations?)')
_METRICS = {
    'initiation_interval': (
        r'(?:流水线|管线|循环|迭代)?(?:启动|发射|起始)间隔|'
        r'(?:相邻|连续)(?:两次|两个)?(?:迭代|循环)?启动之间的(?:时钟)?周期数|'
        r'\b(?:(?:pipeline|loop|iteration)\s+)?(?:initiation|issue|launch)\s+intervals?\b(?:\s*\((?-i:II)\))?|'
        r'\bpipeline\s+(?-i:II)\b|'
        r'\b(?:clock\s+)?cycles?\s+between\s+(?:two\s+)?' + _EN_STARTS + r'\b|'
        r'\b(?:time|interval|spacing|delay)\s+between\s+(?:two\s+)?' + _EN_STARTS + r'\b'
    ),
    'latency': (r'(?:端到端)?(?:时延|延迟)|\bend[\s-]+to[\s-]+end\s+(?:delay|latency)\b|'
                r'\b(?:network|processing|transmission|queuing|queueing|packet)\s+delay\b|\blatenc(?:y|ies)\b'),
    'jitter': r'抖动|\bjitter\b',
    'packet_loss': r'丢包率|\bpacket[\s-]+loss(?:\s+rate)?\b',
    'throughput': r'吞吐(?:量|率)|\bthroughput\b',
    'memory_usage': r'内存(?:占用(?:量)?|用量|使用量|开销)|\bmemory\s+(?:usage|consumption|footprint)\b',
    'error_rate': r'(?:错误|出错|误码)率|\b(?:bit\s+)?error\s+rates?\b',
    'accuracy': r'(?:分类|识别|预测)?准确率|\b(?:(?:classification|recognition|prediction)\s+)?accuracy\b',
    'energy_consumption': r'能耗|能量消耗|\benergy\s+(?:usage|consumption)\b',
}
_METRICS = {key: re.compile(pattern, re.I) for key, pattern in _METRICS.items()}
_RISE = (r'增大|增多|增加|上升|升高|提高|提升|延长|加长|增长|变长|变大|'
         r'\b(?:increas(?:e[ds]?|ing)|ris(?:e[sn]?|ing)|rose|rais(?:e[ds]?|ing)|'
         r'lengthen(?:s|ed|ing)?|extend(?:s|ed|ing)?|grow(?:s|n|ing)?|grew|'
         r'higher|larger|greater|longer|more|additional|extra)\b')
_FALL = (r'减小|减低|减少|下降|降低|缩短|缩小|变短|变小|'
         r'\b(?:decreas(?:e[ds]?|ing)|reduc(?:e[ds]?|ing|tions?)|lower(?:s|ed|ing)?|'
         r'drop(?:s|ped|ping)?|shorten(?:s|ed|ing)?|fell|fall(?:s|en|ing)?|'
         r'smaller|less|fewer|shorter)\b')
_IMPROVE = r'改善|\bimprov(?:e[ds]?|ing)\b'
_TREND = re.compile(f'(?P<increase>{_RISE})|(?P<decrease>{_FALL})|(?P<improve>{_IMPROVE})', re.I)
_PREFIX_LINK = re.compile(
    r'(?:了|的|其|该|系统的|算法的|平均|整体|显著|所需的|\s)*|'
    r'\s+(?:(?:in|the|its|an?|their|average|overall|mean|pipeline|inference|training)\s+)*', re.I)
_SUFFIX_LINK = re.compile(
    r'[\s]*(?:(?:则|可能|会|有所|得到|显著|明显|进一步|正在|将|并未|没有|未|不再|不|被)\s*)*|'
    r'\s+(?:(?:may|might|can|could|will|would|is|are|was|were|be|being|been|has|have|had|'
    r'does|did|do|not|never|significantly|slightly|generally|potentially|substantially|'
    r'become|becomes|became)\s+)*', re.I)
_NEGATED = re.compile(r'(?:并未|没有|未能|并非|不再|不会|不能|避免(?:了)?|未|不)\s*$|'
                      r"\b(?:not|never|no|without|cannot|can['’]t|\w+n['’]t|prevent(?:s|ed|ing)?|avoid(?:s|ed|ing)?)"
                      r'(?:\s+(?:be|been|being|become|require|necessarily|significantly|expected|to|an?|the))*\s*$', re.I)
_DENIED_RESULT = re.compile(
    r'^\s*(?:(?:was|were|is|are|has|have|had|could)\s+(?:not|never)\s+(?:be(?:en)?\s+)?'
    r'(?:observed|measured|attained|achieved|found|supported)|(?:未|没有)(?:观察到|实现|发生))', re.I)
_SPLIT = re.compile(r'[。！？；;，,]|\.(?=\s|$)|\b(?:whereas|while|but|and)\b|但是|而且|然而|相反|并且', re.I)
_UNASSERTED = re.compile(r'是否|能否|能不能|\b(?:whether|investigat(?:e|ed|ing)\s+if)\b|[?？]', re.I)
_SUBJECT = re.compile(
    r'(?i:\b(?:method|model|design|algorithm|scheme|variant|system|approach))\s+'
    r'([A-Z](?:[-_A-Za-z0-9]*[A-Za-z0-9])?)(?![a-zA-Z0-9])|'
    r'(?:方法|模型|方案|算法|系统)\s*([A-Z][A-Za-z0-9_-]*|[甲乙丙丁])|'
    r'(?<![A-Za-z0-9])([A-Z][A-Za-z0-9_-]*)\s*(?:方法|模型|方案|算法|系统)')
_CONTEXTS = {
    'training': r'训练|(?i:\btraining\b)',
    'inference': r'推理|(?i:\binference\b)',
    'baseline': r'基线|基准方法|(?i:\bbaseline\b)',
    'read': r'读取|读延迟|(?i:\bread\s+latency\b)',
    'write': r'写入|写延迟|(?i:\bwrite\s+latency\b)',
    'classification': r'分类|(?i:\bclassification\b)',
    'prediction': r'预测|(?i:\bprediction\b)',
    'recognition': r'识别|(?i:\brecognition\b)',
}


def _subjects(text):
    labels = str.maketrans('甲乙丙丁', 'abcd')
    named = {next(token for token in match.groups() if token).casefold().translate(labels)
             for match in _SUBJECT.finditer(text)}
    contexts = {name for name, pattern in _CONTEXTS.items() if re.search(pattern, text)}
    return named, contexts


def _trends(text, metric):
    """Require a grammatical link between the metric and its change term."""
    trends = set()
    if _UNASSERTED.search(text):
        return trends
    for clause in _SPLIT.split(text):
        for mention in _METRICS[metric].finditer(clause):
            for term in _TREND.finditer(clause):
                if term.end() <= mention.start():
                    link = clause[term.end():mention.start()]
                    if not _PREFIX_LINK.fullmatch(link):
                        continue
                    prior = clause[:term.start()]
                elif mention.end() <= term.start():
                    link = clause[mention.end():term.start()]
                    if not _SUFFIX_LINK.fullmatch(link):
                        continue
                    prior = link
                else:
                    continue
                direction = term.lastgroup
                if direction == 'improve':
                    if metric == 'latency':
                        direction = 'decrease'
                    elif metric in {'accuracy', 'throughput'}:
                        direction = 'increase'
                    else:
                        continue
                denial = _NEGATED.search(prior) or _DENIED_RESULT.match(clause[max(term.end(), mention.end()):])
                trends.add((direction, bool(denial)))
    # A trailing contrast can change the same metric without repeating its
    # name. Defer the whole sentence if the omitted subject is ambiguous.
    if trends and re.search(r'\b(?:and|but|whereas|while)\s+(?:also\s+)?(?:' + _RISE + '|' + _FALL + r')', text, re.I):
        return set()
    return trends


_NUMBER = r'\d+(?:\.\d+)?'
_COUNTERPART_MEASURE = re.compile(
    rf'(?<![A-Za-z0-9_.+-])(?P<value>[+-]?{_NUMBER})\s*(?:'
    r'(?P<plant>g\s*(?:/\s*(?:株|tree\b)|per\s+tree\b|tree\s*\^?\s*-\s*1\b))'
    r'|(?P<decibel>dB\b)|(?P<percentage>%))',
    re.I,
)
_PERCENT = re.compile(r'(?<![\d.])(' + _NUMBER + r')\s*(?:(?:%\s*)?'
                      r'(?:[-‐‑‒–—~～至到]|\bto\b)\s*(' + _NUMBER + r')\s*)?%', re.I)
_ACTOR = re.compile(r'\b([A-Z][A-Z0-9_-]{1,20})\s+(?:(?i:can|may|could|significantly)\s+)*'
                    r'(?i:reduces?|achieves?|increases?|improves?|lowers?|decreases?|yields?)\b|'
                    r'(?<![A-Za-z0-9])([A-Z][A-Z0-9_-]{1,20})\s*(?:可|能|会|能够|可有效)?(?:将|使|降低|减少|提高|增加)')
_COMPARISON = re.compile(r'(?:与|相较于?|相比于?)\s*(?:基线|基准|其他|现有)[^，,。;；]{0,28}(?:相比|比较)|'
                         r'\bcompar(?:ed|ison)\s+(?:to|with)\s+[^.;,]{0,84}?'
                         r'(?:baselines?|methods?|schemes?|approaches?|algorithms?)\b', re.I)
_CLAUSE_BOUNDARY = re.compile(r'[，,。;；!?！？]|\.(?=\s|$)|\b(?:whereas|while|but)\b', re.I)
_PERCENT_AFTER = re.compile(
    r'\s*(?:可能|可|显著|有所|了|约|达|增大|增多|增加|上升|升高|提高|提升|延长|增长|'
    r'减小|减少|下降|降低|缩短|缩小|\s)*|'
    r'\s+(?:(?:is|was|were|are|has|been|reduced|decreased|increased|improved|dropped|drops|'
    r'decreases|increases|improves|approximately|about)\s+)*by\s+', re.I)
_SHARED_PERCENT = re.compile(r'\b(reductions?|increases?)\s+of\s*$', re.I)
_RETRACTED_CHANGE = re.compile(
    r'\b(?:this|that|the reported)\s+(?:reduction|decrease|increase|improvement|change)\s+'
    r'(?:was|is|has|had|could)\s+(?:not|never)\s+(?:(?:actually|be|been)\s+)*(?:observed|confirmed|measured)\b|'
    r'(?:该|这一|上述)(?:降幅|增幅|下降|提升|增长|改进|变化)(?:并)?(?:未|没有)(?:能|被|实际|实验)?(?:观测到|观察到|证实|测得)', re.I)


def _percentage_claims(text):
    """Associate a relative change amount with its own metric, including parallel lists."""
    if _RETRACTED_CHANGE.search(text):
        return {}
    claims = {}
    shared = None
    start = 0
    for boundary in _CLAUSE_BOUNDARY.finditer(text + ';'):
        clause = text[start:boundary.start()]
        start = boundary.end()
        values = list(_PERCENT.finditer(clause))
        mentions = [(name, m) for name, pattern in _METRICS.items() for m in pattern.finditer(clause)]
        inherited, shared = shared, None
        if len(mentions) != 1 or len(values) != 1 or _UNASSERTED.search(clause):
            continue
        metric, mention = mentions[0]
        value = values[0]
        low = Decimal(value[1])
        high = Decimal(value[2]) if value[2] else low
        if high < low:
            continue
        if mention.end() <= value.start():
            if not _PERCENT_AFTER.fullmatch(clause[mention.end():value.start()]):
                continue
            trends = _trends(clause, metric)
        elif value.end() <= mention.start() and re.fullmatch(r'\s+(?:in|for)\s+', clause[value.end():mention.start()], re.I):
            lead = clause[:value.start()]
            head = _SHARED_PERCENT.search(lead)
            if head and not _NEGATED.search(lead[:head.start()]):
                trend = 'decrease' if head[1].lower().startswith('reduction') else 'increase'
            elif inherited and re.fullmatch(r'\s*(?:and\s+)?', lead, re.I):
                trend = inherited
            else:
                continue
            if boundary.group() == ',':
                shared = trend
            trends = {(trend, False)}
        else:
            continue
        if len(trends) == 1:
            trend, negated = next(iter(trends))
            claims.setdefault(metric, set()).add((low, high, trend, negated))
    return claims


def _measurement_scope(text):
    # Keep a comparator (the baseline) distinct from the method that obtained
    # the result. Leave a comparison between two specifically named methods to review.
    comparator = _COMPARISON.search(text)
    subject_text = _COMPARISON.sub(' ', text)
    named, contexts = _subjects(subject_text)
    named.update(next(v for v in m.groups() if v).casefold() for m in _ACTOR.finditer(subject_text))
    if re.search(r'端到端|\bend[\s-]+to[\s-]+end\b', text, re.I):
        contexts.add('end-to-end')
    return named, contexts, bool(comparator)


def counterpart_measurement_hints(source, targets):
    """Locate sentences sharing explicit measured values and units for semantic review."""
    def measurements(text):
        normalized = normalize('NFKC', text).replace('−', '-')
        return {(Decimal(match['value']), match.lastgroup)
                for match in _COUNTERPART_MEASURE.finditer(normalized)}

    source_values = measurements(source)
    if len(source_values) < 2:
        return []
    indices = []
    for i, target in enumerate(targets, 1):
        shared = source_values & measurements(target)
        if len(shared) >= 2 and any(unit != 'percentage' for _, unit in shared):
            indices.append(i)
    return indices


def _quantified_evidence(source, targets, metrics):
    claims = _percentage_claims(source)
    if (set(claims) != set(metrics) or any(len(v) != 1 for v in claims.values())
            or len(claims) != len(list(_PERCENT.finditer(source)))):
        return None
    changes = {value[2:] for values in claims.values() for value in values}
    if len(changes) != 1:
        return None
    direction, negated = next(iter(changes))
    if negated:
        return None
    owners, contexts, comparator = _measurement_scope(source)
    if len(owners) > 1:
        return None
    supporting, opposing, other = [], [], []
    for i, original in enumerate(targets, start=1):
        target = normalize('NFKC', original)
        if not any(_METRICS[m].search(target) for m in metrics):
            continue
        target_owners, target_contexts, target_comparator = _measurement_scope(target)
        if owners != target_owners or contexts != target_contexts or (comparator and not target_comparator):
            other.append(i)
            continue
        target_claims = _percentage_claims(target)
        votes = []
        for m, singleton in claims.items():
            low, high, trend, _ = next(iter(singleton))
            observed = target_claims.get(m, set())
            if len(observed) == 1:
                left, right, target_trend, denied = next(iter(observed))
                if left == low and right == high:
                    if not denied:
                        votes.append('yes' if trend == target_trend else 'opposite')
                    elif trend == target_trend:
                        votes.append('opposite')
        if len(votes) == len(claims) and len(set(votes)) == 1:
            (supporting if votes[0] == 'yes' else opposing).append(i)
        else:
            other.append(i)
    return {'metric': '+'.join(metrics), 'direction': direction, 'supporting_indices': supporting,
            'opposing_indices': opposing, 'other_metric_indices': other}


def metric_evidence(source_quote, targets, direction):
    """Return one-based target sentence indices for one unambiguous source effect."""
    if direction not in {'from_chinese', 'from_english'} or not isinstance(source_quote, str):
        return None
    source = normalize('NFKC', source_quote)
    metrics = [name for name, pattern in _METRICS.items() if pattern.search(source)]
    if metrics and _PERCENT.search(source):
        return _quantified_evidence(source, targets, metrics)
    if len(metrics) != 1:
        return None
    metric = metrics[0]
    changes = _trends(source, metric)
    if len(changes) != 1:
        return None
    change, negated = next(iter(changes))
    if negated:
        return None
    owners = _subjects(source)
    if len(owners[0]) > 1:
        return None
    supporting, opposing, other = [], [], []
    for index, target in enumerate(targets, start=1):
        sentence = normalize('NFKC', target)
        if not _METRICS[metric].search(sentence):
            continue
        changes = _trends(sentence, metric) if _subjects(sentence) == owners else set()
        if changes == {(change, False)}:
            supporting.append(index)
        elif changes == {(change, True)} or changes == {('decrease' if change == 'increase' else 'increase', False)}:
            opposing.append(index)
        else:
            other.append(index)
    return {'metric': metric, 'direction': change, 'supporting_indices': supporting,
            'opposing_indices': opposing, 'other_metric_indices': other}
