import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "run_rule_regression.py"
spec = importlib.util.spec_from_file_location("rule_regression", SCRIPT)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)


def test_typo_contract_requires_pairs_rejects_false_positives_and_duplicates():
    case = {"engine": "typo", "must_find": [{"text": "布署", "suggestion": "部署"}],
            "must_not_find": ["降低至"], "no_duplicate_locations": True}
    result = {"findings": [{"message": "疑似错别字：布署", "suggestion": "部署",
                            "location": {"page_number": 2, "bounding_rect": {"x1": 1, "y1": 2, "x2": 3, "y2": 4}}}]}
    assert mod.evaluate_case(case, result) == []
    result["findings"].append({"message": "疑似错别字：降低至", "suggestion": "降低到",
                               "location": {"page_number": 2, "bounding_rect": {"x1": 1, "y1": 2, "x2": 3, "y2": 4}}})
    failures = mod.evaluate_case(case, result)
    assert any("unexpected" in item for item in failures)


def test_fast_local_contract_uses_rule_token():
    case = {"engine": "fast_local", "rule": 38, "must_find": ["第2章方法"], "min_findings": 1}
    result = {"rules": {"38": {"findings": [{"token": "第2章方法"}]}}}
    assert mod.evaluate_case(case, result) == []


def test_offline_typo_replay_accepts_the_live_discovery_and_review_contracts(monkeypatch):
    ir = {'nodes': [{'id': 'body', 'kind': 'Body', 'children': ['p']},
                    {'id': 'p', 'kind': 'Paragraph', 'text': '在一次布署中的相应位置。',
                     'provenance': [{'page_index': 26, 'bbox': [10, 20, 290, 41]}]}]}
    monkeypatch.setattr(mod, 'build_paper', lambda *args, **kwargs: ir)
    monkeypatch.setattr(mod.semantic_lint, '_native_typo_input', lambda source: (source, None))
    case = {'engine': 'typo', 'must_find': [{'text': '布', 'suggestion': '部', 'source': '布署'}]}
    result = mod.run_case(case, Path('unused.pdf'), live_llm=False)
    assert result['execution_status'] == 'completed'
    assert mod.typo_pairs(result) == [('布', '部')]


def test_abstract_contract_requires_the_expected_issue_in_the_report():
    case = {"engine": "bilingual_abstract", "must_find": [{
        "mismatch_type": "missing_in_english",
        "evidence": {"chinese_claim": "流水线启动间隔"},
        "message_any": ["启动间隔"],
    }]}
    result = {
        "execution_status": "completed", "outcome": "issues_found",
        "params": {"mismatches": [{"mismatch_type": "missing_in_english",
                                  "chinese_claim": "可能增大流水线启动间隔"}]},
        "findings": [{"message": "英文遗漏流水线启动间隔的变化。"}],
    }
    assert mod.evaluate_case(case, result) == []
    result["findings"][0]["message"] = "中英文摘要有差异。"
    assert mod.evaluate_case(case, result) == ["report message omits the expected substantive difference"]
