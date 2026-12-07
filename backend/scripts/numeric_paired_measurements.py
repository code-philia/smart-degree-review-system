"""Source-bound physical settings and the coefficients reported for each setting."""

from dataclasses import dataclass
from decimal import Decimal
import re


_NUMBER = r"\d+(?:\.\d+)?"
_SEPARATOR = r"\s*(?:、|[,，]\s*(?:and\b)?|和|与|及|\band\b)\s*"
_NUMBER_LIST = rf"{_NUMBER}(?:{_SEPARATOR}{_NUMBER})+"
_UNIT = r"mm|cm|m|毫米|厘米|米|kPa|MPa|GPa|Pa|mV|V|kHz|Hz|℃|°\s*C"
_UNIT_END = r"(?![a-zA-Z0-9/^⁰¹²³⁴⁵⁶⁷⁸⁹])"
_METRIC_ZH = r"[\u3400-\u9fff\s]{0,28}?(?:系\s*数|常\s*数)"
_METRIC_EN = r"(?:[a-z]+[ \t\n]+){0,9}(?:coefficients?|constants?)"
_CHINESE = re.compile(
    rf"(?:在|于|当)\s*"
    rf"(?:[\u3400-\u9fff]{{0,12}}?(?:直径|半径|长度|温度|电压|压力|频率))\s*"
    rf"(?:为\s*)?(?P<settings>{_NUMBER_LIST})\s*(?P<unit>{_UNIT}){_UNIT_END}"
    rf"[\u3400-\u9fff\s]{{0,14}}[，,]\s*(?P<metric>{_METRIC_ZH})\s*分别\s*(?:为|是|达到)\s*"
    rf"(?P<values>{_NUMBER_LIST})(?=\s*(?:$|[。！？，；,;]))"
)
_ENGLISH = re.compile(
    rf"\b(?:at|under|for)\s+(?:[a-z]+\s+){{0,5}}?"
    rf"(?:diameters?|radii|lengths?|temperatures?|voltages?|pressures?|frequencies?)\s+of\s+"
    rf"(?P<settings>{_NUMBER_LIST})\s*(?P<unit>{_UNIT}){_UNIT_END}\s*,\s*"
    rf"(?P<metric>{_METRIC_EN})\s+(?:were|are|equal(?:led)?|reached)\s+"
    rf"(?P<values>{_NUMBER_LIST})\s*,?\s*respectively\b", re.I,
)
_INLINE_PAIR = rf"{_NUMBER}\s+at\s+{_NUMBER}\s*(?:{_UNIT}){_UNIT_END}"
_INLINE_VECTOR = re.compile(
    rf"(?P<metric>{_METRIC_EN}|[a-z]{{2,5}}\s+(?:mean|peak))\s+"
    rf"(?:(?:increased|decreased|changed|ranged)\s+from|(?:was|were)\s+)"
    rf"\s*(?P<pairs>{_INLINE_PAIR}(?:(?:\s+to\s+|{_SEPARATOR}){_INLINE_PAIR})+)",
    re.I,
)
_INLINE_FIELDS = re.compile(
    rf"(?P<result>{_NUMBER})\s+at\s+(?P<setting>{_NUMBER})\s*(?P<unit>{_UNIT}){_UNIT_END}", re.I,
)


def _normalize_unit(unit):
    aliases = {"毫米": "mm", "厘米": "cm", "米": "m", "°c": "℃"}
    return aliases.get(re.sub(r"\s+", "", unit).casefold(), unit)


def _decimal(value):
    return format(Decimal(value).normalize(), "f")


def _metric_key(metric):
    metric = " ".join(metric.casefold().split())
    metric = re.sub(r"(?<=t)s$", "", metric)
    if re.fullmatch(r"(?:mean|average) (?:lesion )?recovery coefficient|rc mean", metric):
        return "mean recovery coefficient"
    if re.fullmatch(r"(?:peak|max(?:imum)?) (?:lesion )?recovery coefficient|rc peak", metric):
        return "peak recovery coefficient"
    return metric.replace(" ", "") if re.search(r"[\u3400-\u9fff]", metric) else metric


@dataclass(frozen=True)
class PairedMeasurement:
    metric: str
    source: str
    settings: tuple
    values: tuple
    unit: str
    setting_offsets: tuple
    value_offsets: tuple


def paired_measurements(text):
    """Pair explicit parallel lists only when their arity and ordered syntax agree."""
    for pattern in (_CHINESE, _ENGLISH):
        for match in pattern.finditer(text):
            settings = list(re.finditer(_NUMBER, match["settings"]))
            values = list(re.finditer(_NUMBER, match["values"]))
            if len(settings) != len(values) or len({Decimal(row[0]) for row in settings}) != len(settings):
                continue
            yield PairedMeasurement(
                metric=" ".join(match["metric"].split()), source=match[0],
                settings=tuple(_decimal(row[0]) for row in settings),
                values=tuple(_decimal(row[0]) for row in values), unit=_normalize_unit(match["unit"]),
                setting_offsets=tuple((match.start("settings") + row.start(), match.start("settings") + row.end())
                                      for row in settings),
                value_offsets=tuple((match.start("values") + row.start(), match.start("values") + row.end())
                                    for row in values),
            )


def paired_reading_offsets(text):
    settings, values = {}, {}
    for reading in paired_measurements(text):
        settings.update(dict.fromkeys(reading.setting_offsets, reading.unit))
        values.update((offset, f"{setting} {reading.unit}")
                      for offset, setting in zip(reading.value_offsets, reading.settings))
    return settings, values


def paired_metric_keys(reading, counterpart):
    """Accept a bilingual metric alias only if both sets of ordered source pairs match."""
    signature = (reading.settings, reading.values, reading.unit)
    aliases = {_metric_key(candidate.metric) for candidate in paired_measurements(counterpart)
               if (candidate.settings, candidate.values, candidate.unit) == signature}
    return {_metric_key(reading.metric)} | (aliases if len(aliases) == 1 else set())


def paired_body_values(text, *, metric_keys, settings, unit):
    """Read the same metric at the same physical settings without requiring matching outcomes."""
    for row in paired_measurements(text):
        if row.unit == unit and _metric_key(row.metric) in metric_keys and row.settings == settings:
            yield row.values
    for match in _INLINE_VECTOR.finditer(text):
        if _metric_key(match["metric"]) not in metric_keys:
            continue
        pairs = list(_INLINE_FIELDS.finditer(match["pairs"]))
        native_settings = tuple(_decimal(pair["setting"]) for pair in pairs)
        if native_settings == settings and all(_normalize_unit(pair["unit"]) == unit for pair in pairs):
            yield tuple(_decimal(pair["result"]) for pair in pairs)
