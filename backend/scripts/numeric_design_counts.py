"""Recognize coordinated experimental inputs without turning them into outcomes."""
import re


_NUMBER = r'(?<![\d.])\d+(?:\.\d+)?(?![\d.])'
_NUMBERS = re.compile(_NUMBER)
_OBJECT = (r'(?:套\s*(?:专用\s*)?(?:测试\s*)?工装'
           r'|个\s*(?:典型\s*)?(?:安装|插头|固定)?\s*角度'
           r'|件\s*(?:等效\s*)?(?:试样|样品|样本))')
_COUNT = _NUMBER + r'\s*' + _OBJECT
_DESIGN = re.compile(
    r'(?:采用|使用|选取|配置|用)\s*(?P<counts>' + _COUNT +
    r'(?:\s*[、，,和与及]\s*' + _COUNT + r')+)\s*'
    r'(?:做|进行|开展|实施|用于)\s*[\u3400-\u9fffA-Za-z\s-]{0,24}(?:试验|实验|测试)')
_RESULT_QUALIFIER = re.compile(r'仅|只|最[多少大小]|至少|至多|减少|增加|节省|节约|降低|提高|提升')


def experimental_setup_count_spans(text):
    """Return original offsets only for explicit coordinated inputs to a trial.

    Requiring the input verb, named objects, a list and a following trial keeps
    observed counts and claimed resource savings out of this contextual role.
    """
    spans = set()
    for design in _DESIGN.finditer(text):
        start = max(text.rfind(separator, 0, design.start()) for separator in '，,。；;！？') + 1
        if _RESULT_QUALIFIER.search(text[start:design.start()]):
            continue
        spans.update(number.span() for number in _NUMBERS.finditer(text, *design.span('counts')))
    return spans
