"""Exercise the native rule without the optional legacy review-pilot engine."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field


@pytest.fixture
def rule():
    source = Path(__file__).resolve().parents[1] / 'scripts' / 'paper_lint_extended_rules.py'
    names = {'_Params', '_lines', 'PageNumberSequenceRule'}
    tree = ast.parse(source.read_text(encoding='utf-8'))
    selected = [node for node in tree.body if getattr(node, 'name', None) in names]
    adapters = {
        'BaseModel': BaseModel, 'Field': Field,
        'PaperLintContext': object, 'RuleExecutionEntry': object, 'RuleRun': object,
        '_finding': lambda rule_id, line, message, suggestion: (line.page_number, message),
        'completed_from_findings': lambda entry, **result: result,
        'unsupported': lambda entry, message: message,
    }
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), 'exec'), adapters)
    return adapters['PageNumberSequenceRule']()


def _execute(rule, *rows):
    lines = [SimpleNamespace(text=text, page_number=page, reading_order=order,
                             bbox=SimpleNamespace(x1=20, y1=y - 8, y2=y, height=100))
             for order, (page, y, text) in enumerate(rows)]
    context = SimpleNamespace(raw=SimpleNamespace(lines=lines))
    entry = SimpleNamespace(rule_id=rule.rule_id, params=None)
    return asyncio.run(rule.execute(context, entry))


def test_non_decimal_footer_markers_do_not_interfere_with_decimal_page_numbers(rule):
    result = _execute(rule, (1, 91, '１２'), (1, 87, '②'), (2, 87, '³'), (2, 91, '١٣'))

    assert result['findings'] == []


@pytest.mark.parametrize('middle_digits', [[], [(8, 81, '10'), (8, 87, '②')]])
def test_decimal_page_gap_survives_decorative_marker_and_body_digit(rule, middle_digits):
    result = _execute(rule, (7, 92, '9'), *middle_digits, (8, 92, '11'))

    assert result['findings'] == [(8, '页码不连续：上一页显示 9，当前页显示 11。')]


def test_only_decorative_digits_keeps_missing_number_behavior(rule):
    assert _execute(rule, (1, 90, '②'), (2, 90, '³')) == 'page_numbers_not_detected'
