import importlib.util
import json
from pathlib import Path
import pytest
from paper_compiler.llm import load_config, MaasClient
from paper_compiler.budget import BudgetLedger
from paper_compiler import campus_requests
from paper_compiler.account_credit import usage_nano, POLICY
import io
import sys
from paper_compiler import llm


@pytest.fixture
def external(monkeypatch):
    for name, value in {
        'PAPER_LINT_MODEL_PROVIDER': 'external', 'PAPER_LINT_MODEL_ID': 'deepseek-ai/DeepSeek-V4.1-Flash',
        'PAPER_LINT_MODEL_VERSION': '20261017', 'SILICONFLOW_ENABLED': '1',
        'SILICONFLOW_API_KEY': 'external-test-key', 'SJTU_API_KEY': 'campus-test-key',
        'SJTU_API_BASE_URL': 'https://models.sjtu.edu.cn/api/v1', 'SJTU_API_MODEL': 'deepseek-chat',
    }.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_explicit_external_profile_wins_over_inherited_campus_and_legacy_file(external, tmp_path):
    config_file = tmp_path / 'legacy.env'
    config_file.write_text('MAAS_API_KEY=old-key\nMAAS_BASE_URL=https://models.sjtu.edu.cn/api/v1\nMAAS_MODEL=deepseek-chat\n')
    config = load_config(config_file)
    assert config['MAAS_API_KEY'] == 'external-test-key'
    assert config['MAAS_BASE_URL'] == 'https://api.siliconflow.cn/v1'
    assert config['MAAS_MODEL'] == 'deepseek-ai/DeepSeek-V4.1-Flash'


def test_external_detection_sends_without_thinking_spacing_or_campus_admission(external):
    spec = importlib.util.spec_from_file_location('external_semantic', Path(__file__).parents[1] / 'scripts/run_bilingual_semantic_lint.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size):
            return json.dumps({'choices': [{'finish_reason': 'stop', 'message': {'content': '{"findings":[]}'}}],
                               'usage': {'prompt_tokens': 12, 'completion_tokens': 7}}).encode()
    class Opener:
        def open(self, request, *, timeout):
            assert request.full_url == 'https://api.siliconflow.cn/v1/chat/completions'
            calls.append(json.loads(request.data))
            return Response()
    external.setattr(module.urllib.request, 'build_opener', lambda *args: Opener())
    external.setattr(module.time, 'sleep', lambda *args: pytest.fail('external request was paced'))
    external.setattr(campus_requests, '_coordinator', lambda *args: pytest.fail('external entered campus queue'))
    for _ in range(2):
        answer, usage = module.request_json([{'role': 'user', 'content': 'Return JSON'}])
        assert answer == {'findings': []}
    assert len(calls) == 2
    assert calls[0]['enable_thinking'] is False
    assert 'chat_template_kwargs' not in calls[0]
    assert 'response_format' not in calls[0]


def test_external_repair_payload_disables_thinking_and_unsupported_format(external, tmp_path):
    captured = []
    def transport(url, headers, payload, timeout, **kwargs):
        captured.append(payload)
        return {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"status":"suggested"}'}}],
                'usage': {'prompt_tokens': 12, 'completion_tokens': 7}}
    client = MaasClient(':env:', BudgetLedger(tmp_path / 'budget.db', '10'), tmp_path / 'cache', 'website', '10',
                        transport=transport, json_output=True)
    assert client.complete_json('repair-suggestion/1.0', 'Return JSON', {'text': '原文'}, 1024)['status'] == 'suggested'
    assert captured[0]['model'] == 'deepseek-ai/DeepSeek-V4.1-Flash'
    assert captured[0]['max_tokens'] == 1024
    assert 'max_completion_tokens' not in captured[0]
    assert captured[0]['enable_thinking'] is False
    assert 'chat_template_kwargs' not in captured[0]
    assert 'response_format' not in captured[0]


def test_new_external_model_can_be_metered_at_unchanged_website_rates():
    assert 'deepseek-ai/DeepSeek-V4.1-Flash' in POLICY['models']
    assert usage_nano({'prompt_tokens': 100, 'completion_tokens': 50})[0] == 300000


def test_external_repair_uses_separate_ledger_after_campus_repair(external, tmp_path):
    external.setenv('PAPER_LINT_MODEL_PROVIDER', 'campus')
    original = tmp_path / 'budget.sqlite3'
    BudgetLedger(original, '500', model_config=':env:')
    external.setenv('PAPER_LINT_MODEL_PROVIDER', 'external')
    external.setenv('PAPER_COMPILER_LEDGER', str(original))
    external.setenv('PAPER_COMPILER_CACHE_ROOT', str(tmp_path / 'cache'))
    external.setattr(llm, '_http', lambda *args, **kwargs: {
        'choices': [{'finish_reason': 'stop', 'message': {'content': '{"status":"suggested"}'}}],
        'usage': {'prompt_tokens': 12, 'completion_tokens': 7}})
    spec = importlib.util.spec_from_file_location('external_repair_bridge', Path(__file__).parents[1] / 'scripts/repair_model_proposal.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    messages = [{'role': 'system', 'content': 'Return JSON'}, {'role': 'user', 'content': '{"source":"fixture"}'}]
    external.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(json.dumps({'messages': messages}).encode())))
    external.setattr(sys, 'argv', ['repair_model_proposal.py'])
    assert module.main()['answer'] == {'status': 'suggested'}


def test_external_numeric_trace_does_not_persist_paper_or_prompt(external, tmp_path):
    from numeric_run_trace import NumericRunTrace
    marker = 'SENSITIVE_PAPER_MARKER_891'
    trace = NumericRunTrace({'schema_version': 'test', 'text': marker, 'source_artifacts': []}, root=tmp_path)
    trace.save('call_input', {'messages': [{'content': marker}]})
    trace.save('raw_response', {'text': marker, 'usage': {'prompt_tokens': 1, 'completion_tokens': 1}})
    trace.finish({'execution_status': 'completed', 'params': {}, 'findings': [{'message': marker}]})
    for file in trace.path.glob('*.json'):
        assert marker not in file.read_text()


def test_external_429_retries_once_without_entering_campus_queue(external):
    import urllib.error
    spec = importlib.util.spec_from_file_location('external_retry_semantic', Path(__file__).parents[1] / 'scripts/run_bilingual_semantic_lint.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    calls = []; waits = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size): return b'{"choices":[{"finish_reason":"stop","message":{"content":"{\\"ok\\":true}"}}],"usage":{"prompt_tokens":12,"completion_tokens":7}}'
    class Opener:
        def open(self, request, *, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(request.full_url, 429, 'busy', {'Retry-After': '0'}, io.BytesIO(b'busy'))
            return Response()
    external.setattr(module.urllib.request, 'build_opener', lambda *args: Opener())
    external.setattr(module.time, 'sleep', waits.append)
    external.setattr(campus_requests, '_coordinator', lambda *args: pytest.fail('external entered campus queue'))
    assert module.request_json([{'role': 'user', 'content': 'Return JSON'}])[0] == {'ok': True}
    assert len(calls) == 2 and waits == [0]


def test_previous_external1017profile_explicitly_uses_siliconflow(external):
    external.setenv('PAPER_LINT_MODEL_ID','deepseek-v4.1-flash-1017')
    config=load_config(':env:')
    assert config['MODEL_PROVIDER']=='siliconflow'
    assert config['MAAS_MODEL']=='deepseek-ai/DeepSeek-V4.1-Flash'


def test_missing_siliconflow_key_never_falls_back_to_inherited_credentials(external):
    external.delenv('SILICONFLOW_API_KEY')
    external.setenv('HUAWEI_MAAS_ENABLED','1')
    external.setenv('HUAWEI_MAAS_API_KEY','old-key')
    with pytest.raises(ValueError,match='校外模型配置不可用'):load_config(':env:')
