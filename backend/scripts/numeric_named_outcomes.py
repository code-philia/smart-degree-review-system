"""Identify study outcomes through the printed label, value and measurement unit."""
from __future__ import annotations

import re
from dataclasses import dataclass


_NUMBER = r'(?<![\d.])(?P<value>\d+(?:\.\d+)?)(?![\d.])'
_READING = r'\s*(?:[（(][A-Z]+[）)])?\s*(?:达到?|提高到|升至|约(?:为)?|为|是|[=:：])?\s*'
_PERCENT = r'(?P<unit>[%％])'
_ELECTRIC_PRICE = r'(?P<unit>(?:元|yuan|CNY)\s*[/／]\s*kWh)'
_ROW_END = r'(?![A-Za-z0-9])'
_SPECULATIVE_OR_EXTERNAL = re.compile(
    r'预计|预期|有望|设计目标|拟将|假设|假定|已有研究|文献.{0,10}(?:指出|报道)|'
    r'\b(?:forecast|expected|projected|previous (?:work|studies))\b', re.I
)


@dataclass(frozen=True)
class Outcome:
    metric: str
    quantity: str
    unit: str
    text: str
    value_offset: int
    before_after: bool = False


def _rate(labels):
    return rf'(?:{labels}){_READING}{_NUMBER}\s*{_PERCENT}'


_PATTERNS = (
    ('自消纳率', '%', _rate(r'(?:自\s*消\s*纳\s*率|self[- ]consumption rate|SCR(?![A-Za-z]))')),
    ('内部收益率', '%', _rate(r'(?:内\s*部\s*收\s*益\s*率|internal rate of return|IRR(?![A-Za-z]))')),
    ('平准化度电成本', '元/kWh',
     rf'(?:平\s*准\s*化\s*度\s*电\s*成\s*本|leveli[sz]ed cost of energy|LCOE(?![A-Za-z])){_READING}{_NUMBER}\s*{_ELECTRIC_PRICE}{_ROW_END}'),
    ('数据采集周期', 'ms',
     rf'(?:数\s*据\s*采\s*集\s*(?:周\s*期|间\s*隔)|data (?:acquisition|sampling) (?:period|interval))'
     rf'{_READING}{_NUMBER}\s*(?P<unit>ms){_ROW_END}(?:\s*级)?'),
    ('远期优化光伏容量', 'kW',
     rf'(?:推荐的?\s*远期[^。；;]{{0,28}}?配置[^。；;]{{0,14}}?'
     rf'|方案\s*[A-Z]\s*[（(][^（）()。；;]{{1,18}}[）)]\s*[:：]\s*)'
     rf'光\s*伏\s*(?:装\s*机|容\s*量)?\s*(?:为|[:：])?\s*{_NUMBER}\s*(?P<unit>kW){_ROW_END}'),
    ('表面粗糙度', 'nm',
     rf'(?:表\s*面\s*)?粗\s*糙\s*度\s*(?:为|约为|达)\s*'
     rf'(?:(?:本组|该组|该时间系列)\s*最\s*低\s*的\s*)?{_NUMBER}\s*(?P<unit>nm){_ROW_END}'),
    ('沉积电压', 'V',
     rf'(?:选定|确定)\s*{_NUMBER}\s*(?P<unit>V){_ROW_END}\s*(?:为|作\s*为)\s*沉\s*积\s*电\s*压'),
    ('沉积电压', 'V',
     rf'(?:因此|由此|据此)[，,\s]*(?:后续\s*)?(?:将\s*)?沉\s*积\s*电\s*压\s*'
     rf'(?:固定|设定|选定)\s*(?:为|在)\s*{_NUMBER}\s*V{_ROW_END}'),
)
_ADSORPTION_LABEL = r'吸\s*附\s*能|adsorption energy'
_ADSORPTION_DIFFERENCE = re.compile(
    rf'(?:比(?!较)|相\s*对)[^。；;]{{1,40}}?(?:低|高)(?:约|了)?\s*{_NUMBER}\s*'
    r'(?P<unit>eV\s*[/／]\s*[A-Z][a-z]?)(?![A-Za-z])')


_RELIABILITY = r'(?:供\s*电\s*可\s*靠\s*(?:率|性)|power supply reliability)'
_OUTCOMES = tuple((name, unit, re.compile(pattern, re.I)) for name, unit, pattern in _PATTERNS) + (
    ('供电可靠率', '%', re.compile(
        rf'{_RELIABILITY}\s*(?:由[^。；;]{{0,38}}?(?:提升到|提高到|升至|提高至)|{_READING})'
        rf'{_NUMBER}\s*{_PERCENT}', re.I)),
)


_TRANSITION = r'[\s\S]{{0,6}}?(?:由|从)\s*(?P<before>\d+(?:\.\d+)?)\s*{unit}\s*' \
              r'(?:降(?:低)?|降到|下降|提升|升高|升|增加|压低|压到|提高)(?:至|到)?\s*' \
              r'(?P<after>\d+(?:\.\d+)?)\s*{unit}(?![A-Za-z0-9])'
_VOLTAGE_TRANSITION = re.compile(
    r'电\s*压\s*瞬\s*变' + _TRANSITION.format(unit='V'))
_LOAD_TRANSITION = re.compile(
    r'(?:峰\s*值\s*)?负\s*载\s*率' + _TRANSITION.format(unit='[%％]'))


_RESISTIVITY_UNIT = r'[μµu]\s*Ω\s*[·⋅×]\s*cm'
_RESISTIVITY_TRANSITION = re.compile(
    r'电\s*阻\s*率' + _TRANSITION.format(unit=_RESISTIVITY_UNIT))
_RESISTIVITY_SERIES = re.compile(
    r'(?:低|较低)[、，,]\s*中[、，,]\s*(?:高|较高)[^。；;]{0,18}?电\s*阻\s*率\s*分别为\s*'
    r'(?P<before>\d+(?:\.\d+)?)\s*(?:[、，,]\s*\d+(?:\.\d+)?)+\s*(?:和|与|及)[\s\n]*'
    rf'(?P<after>\d+(?:\.\d+)?)\s*{_RESISTIVITY_UNIT}(?![A-Za-z0-9])')


def named_outcomes(text):
    """Return explicitly associated readings without treating projections as observations."""
    offset = 0
    recent = []
    for sentence in re.split(r'(?<=[。！？；;])', text):
        if not _SPECULATIVE_OR_EXTERNAL.search(sentence):
            for metric, unit, pattern in _OUTCOMES:
                for reading in pattern.finditer(sentence):
                    yield Outcome(metric, reading['value'], unit, reading[0], offset + reading.start('value'))
            for metric, unit, pattern in (('电压瞬变', 'V', _VOLTAGE_TRANSITION),
                                          ('峰值负载率', '%', _LOAD_TRANSITION),
                                          ('电阻率', 'μΩ·cm', _RESISTIVITY_TRANSITION),
                                          ('电阻率', 'μΩ·cm', _RESISTIVITY_SERIES)):
                for reading in pattern.finditer(sentence):
                    yield Outcome(metric, reading['before'] + ' → ' + reading['after'], unit, reading[0],
                                  offset + reading.start('before'), before_after=True)
            if re.search(_ADSORPTION_LABEL, ''.join([*recent, sentence]), re.I):
                for reading in _ADSORPTION_DIFFERENCE.finditer(sentence):
                    unit = re.sub(r'\s+', '', reading['unit']).replace('／', '/')
                    quote = reading[0] if not re.search(_ADSORPTION_LABEL, sentence, re.I) else sentence.strip()
                    yield Outcome('吸附能差值', reading['value'], unit, quote, offset + reading.start('value'))
            recent = [*recent[-1:], sentence]
        else:
            recent = []
        offset += len(sentence)
