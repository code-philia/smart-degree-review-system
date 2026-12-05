"""Recover explicit percentage measurements without inventing metric labels."""

from decimal import Decimal
import re


_NUM = r'\d+(?:\.\d+)?'
_CHANGE = r'(?:升(?:高)?|上升|提高|提升|增加|降(?:低)?|下降|减少|缩减)'
_MOVEMENT = (rf'(?:由|从)(?P<before>{_NUM})[%％](?:逐步|逐渐|最终|明显|大幅)?'
             rf'{_CHANGE}(?:至|到|为)(?:约|近)?(?P<after>{_NUM})[%％]')
_AGGREGATE = re.compile(
    rf'(?P<subject>[两三四五六七八九十多若干二零一\d]+(?:项|类|组|种)[\u3400-\u9fff]{{2,16}}?)合计{_MOVEMENT}')
_ACTION = re.compile(r'(?P<subject>[\u3400-\u9fff]{3,22}?)(?P<action>压缩|缩减|减少|降低|提高|提升|增加)(?:比例|幅度|率)$')
_SHARE = re.compile(r'(?P<subject>[\u3400-\u9fff]{4,28}?)占(?:(?P<denominator>[\u3400-\u9fff]{2,16})比例|比)$')
_GROUP_SUBJECT = re.compile(r'(?P<count>[两三四五六七八九十多若干二零一\d]+(?:项|类|组|种))(?:核心)?(?P<label>[\u3400-\u9fff]{2,16})')
_NON_OBSERVATION = re.compile(r'假设|假如|预计|预期|目标为|计划|拟将|模拟数据示例|文献[称中]|他人研究')


def compact(text):
    return re.sub(r'\s+', '', text)


def readings(value):
    return {Decimal(number) for number in re.findall(_NUM, str(value or ''))}


def bound_aggregate(declaration):
    if (declaration.get('unit') not in {'%', '％'} or
            declaration.get('comparison') not in {None, '', 'absolute', 'before_after', 'baseline_comparison'}):
        return None
    values = readings(declaration.get('number'))
    quote = compact(declaration.get('text') or '')
    hits = [hit for hit in _AGGREGATE.finditer(quote)
            if values and values <= {Decimal(hit['before']), Decimal(hit['after'])}]
    return hits[0] if len(hits) == 1 else None


def bind_aggregate_percentage(declaration):
    """Ground the named group in the abstract before retrieving its evidence."""
    hit = bound_aggregate(declaration)
    if not hit:
        return
    declaration['metric'] = hit['subject'] + '合计'
    abstract = compact(declaration.get('source_context') or declaration['text'])
    for key in ('condition', 'dataset', 'method', 'baseline'):
        value = declaration.get(key)
        if value and compact(value) not in abstract:
            declaration[key] = ''


def literal_percent_witness(declaration, source):
    """Match the abstract's explicit quantity syntax in a single body sentence."""
    if declaration.get('unit') not in {'%', '％'}:
        return False
    quote = compact(declaration.get('text') or '')
    text = compact(source)
    if aggregate := bound_aggregate(declaration):
        subject = re.escape(aggregate['subject'])
        name = r'(?:合计|总发生率|的?(?:发生率|失效率|占比|比例))'
        pattern = re.compile(rf'{subject}{name}{_MOVEMENT}')
    else:
        values = readings(declaration.get('number'))
        if len(values) != 1:
            return False
        metric = compact(declaration.get('metric') or '')
        if action := _ACTION.fullmatch(metric):
            subject, verb = map(re.escape, action.groups())
            if not re.search(rf'{subject}(?:需|需要|应)?{verb}(?:约)?{_NUM}[%％]', quote):
                return False
            pattern = re.compile(rf'{subject}(?:需|需要|应)?{verb}(?:约)?(?P<value>{_NUM})[%％]')
        elif share := _SHARE.fullmatch(metric):
            subject = re.escape(share['subject'])
            denominator = share['denominator']
            if denominator and (group := _GROUP_SUBJECT.fullmatch(share['subject'])):
                subject = re.escape(group['count']) + '(?:核心)?' + re.escape(group['label'])
            qualifier = (re.escape(denominator) + '的?' if denominator else r'(?:比|[^，。；%％]{0,12}的)?')
            if not re.search(rf'{subject}占{qualifier}{_NUM}[%％]', quote):
                return False
            subject = re.sub(r'[和与及]', '[和与及]', subject)
            pattern = re.compile(rf'{subject}(?:合计{_NUM}[^，。；%％]{{0,9}}[，,])?'
                                 rf'占{qualifier}(?P<value>{_NUM})[%％]')
        else:
            return False
    for sentence in re.split(r'[。；;！？]', text):
        if _NON_OBSERVATION.search(sentence):
            continue
        for match in pattern.finditer(sentence):
            if aggregate or Decimal(match['value']) in values:
                return True
    return False
