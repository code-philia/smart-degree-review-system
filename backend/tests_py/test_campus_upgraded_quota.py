"""Explicit raised quotas preserve the production dispatch policy."""
import pytest
from paper_compiler import campus_requests as api

class Clock:
    def __init__(self): self.now = 1000.0
    def time(self): return self.now
    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds

@pytest.fixture
def clocked(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(api, 'time', clock)
    monkeypatch.setenv('SJTU_API_COORDINATOR_DB', str(tmp_path / 'quota.sqlite'))
    monkeypatch.delenv('SJTU_API_REQUESTS_PER_MINUTE_OVERRIDE', raising=False)
    monkeypatch.delenv('SJTU_API_TOKENS_PER_MINUTE', raising=False)
    return clock, tmp_path / 'quota.sqlite'


def test_upgraded_rpm_paces_two_hundred_requests_per_minute(clocked, monkeypatch):
    clock, _ = clocked
    monkeypatch.setenv('SJTU_API_REQUESTS_PER_MINUTE_OVERRIDE', '200')
    sent = []
    for _ in range(201):
        api.campus_request('https://models.sjtu.edu.cn/api/v1/chat/completions', {}, 1,
                           lambda timeout: sent.append(clock.now), payload={})
    assert sent[:200] == pytest.approx([1000.0 + i * .3 for i in range(200)])
    assert 1060.0 <= sent[200] <= 1060.25


def test_upgraded_tpm_uses_nine_hundred_thousand_before_waiting(clocked, monkeypatch):
    clock, _ = clocked
    monkeypatch.setenv('SJTU_API_TOKENS_PER_MINUTE', '900000')
    sent = []
    payload = {'max_tokens': 450000}
    def send(timeout):
        sent.append(clock.now)
        return {'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}
    for _ in range(3):
        api.campus_request('https://models.sjtu.edu.cn/api/v1/chat/completions', {}, 1,
                           send, payload=payload)
    assert sent[:2] == pytest.approx([1000.0, 1000.6])
    assert 1060.0 <= sent[2] <= 1060.25


@pytest.mark.parametrize('rpm,tpm', [(201, 900000), (200, 900001)])
def test_coordinator_rejects_values_above_upgraded_limits(tmp_path, rpm, tpm):
    with pytest.raises(ValueError):
        api.CampusRequestCoordinator(tmp_path / 'invalid.sqlite',
                                     requests_per_minute=rpm, tokens_per_minute=tpm)
