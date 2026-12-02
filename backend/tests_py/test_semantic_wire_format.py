import io
import json
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from test_semantic_response_cache import semantic


def test_schema_applies_to_two_selected_checks_only(semantic):
    module, calls, response, _ = semantic
    prompt = [{'role':'user','content':'example'}]
    response['choices'][0]['message']['content'] = '{"errors":[]}'
    module.request_json(prompt, response_contract='typo-discovery')
    module.request_json(prompt, alignment_counts=(5, 3))
    module.request_json(prompt)
    assert [x['response_format']['type'] for x in calls] == ['json_schema','json_schema','json_object']
    assert all(x['response_format']['json_schema']['strict'] for x in calls[:2])


@pytest.mark.parametrize('status,reason,expected', [
    (400, 'json_schema is unsupported', ['json_schema','json_object']),
    (400, 'input exceeds model limit', ['json_schema']),
    (401, 'invalid key', ['json_schema']),
])
def test_only_explicit_schema_rejection_allows_compatibility_mode(semantic,monkeypatch,status,reason,expected):
    module, _, response, _ = semantic
    calls = []
    def send(req, **kwargs):
        calls.append(json.loads(req.data)['response_format']['type'])
        if len(calls) == 1:
            raise HTTPError(req.full_url,status,'request rejected',{},io.BytesIO(reason.encode()))
        response['choices'][0]['message']['content'] = '{"accepted":false,"reason":"ambiguous"}'
        return io.BytesIO(json.dumps(response).encode())
    monkeypatch.setattr(module.urllib.request, 'build_opener', lambda *args: SimpleNamespace(open=send))
    def run():
        return module.request_json([{'role':'user','content':'example'}], response_contract='typo-review')
    if len(expected) == 2:
        assert run()[0]['accepted'] is False
    else:
        with pytest.raises(RuntimeError):
            run()
    assert calls == expected
