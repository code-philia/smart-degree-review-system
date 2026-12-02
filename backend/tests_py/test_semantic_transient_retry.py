import errno
import socket
import sqlite3
from urllib.error import HTTPError, URLError
from unittest.mock import Mock

import pytest

from paper_compiler.timeout_recovery import ReadTimeoutExhausted
from semantic_recovery import is_transient_failure, retry_transient_operation


def rejected(code):
    return HTTPError('https://example.invalid', code, 'test response', {}, None)


def test_retries_failed_operation_and_counts_known_usage_once(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr('semantic_recovery.time.sleep', sleep)
    err = rejected(503)
    err.known_model_usage = {'input_tokens': 2, 'output_tokens': 1}
    call = Mock(side_effect=[err, ('answer', {'input_tokens': 5, 'output_tokens': 3})])
    assert retry_transient_operation(call) == ('answer', {'input_tokens': 7, 'output_tokens': 4})
    assert call.call_count == 2 and sleep.call_count == 1


def test_retry_budget_is_bounded_and_last_error_keeps_known_usage(monkeypatch):
    monkeypatch.setattr('semantic_recovery.time.sleep', lambda _: None)
    errors = [rejected(502) for _ in range(3)]
    for e in errors:
        e.known_model_usage = {'input_tokens': 1, 'output_tokens': 2}
    call = Mock(side_effect=errors)
    with pytest.raises(HTTPError) as caught:
        retry_transient_operation(call)
    assert caught.value is errors[-1] and call.call_count == 3
    assert caught.value.known_model_usage == {'input_tokens': 3, 'output_tokens': 6}


@pytest.mark.parametrize('error', [
    rejected(401), rejected(403), rejected(400), ValueError('invalid evidence'),
    RuntimeError('当前检测任务已停止'), RuntimeError('可用额度不足'),
    ReadTimeoutExhausted('read timed out'), sqlite3.OperationalError('database is locked'),
    URLError(socket.gaierror(socket.EAI_NONAME, 'not found')),
])
def test_permanent_errors_and_ambiguous_settlement_are_not_replayed(error):
    call = Mock(side_effect=error)
    with pytest.raises(type(error)) as caught:
        retry_transient_operation(call)
    assert caught.value is error and call.call_count == 1


def test_recover_only_pre_dispatch_database_lock_and_temporary_network_errors():
    lock = sqlite3.OperationalError('database is locked')
    lock.request_not_sent = True
    assert is_transient_failure(lock)
    assert is_transient_failure(URLError(ConnectionResetError(errno.ECONNRESET, 'reset')))
    assert is_transient_failure(URLError(socket.gaierror(socket.EAI_AGAIN, 'try again')))
    try:
        raise RuntimeError('校内 DeepSeek 请求失败') from rejected(503)
    except RuntimeError as propagated:
        assert is_transient_failure(propagated)
