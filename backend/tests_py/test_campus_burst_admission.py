"""Available rolling quota must not be converted into fixed-spacing delays."""
from contextlib import ExitStack
import sqlite3
import pytest
from paper_compiler import campus_requests as api

URL='https://models.sjtu.edu.cn/api/v1/chat/completions'

class Clock:
    def __init__(self):self.now=1000.0
    def time(self):return self.now
    def monotonic(self):return self.now
    def sleep(self,value):self.now+=value

@pytest.fixture
def ready(tmp_path,monkeypatch):
    clock=Clock();path=tmp_path/'quota.sqlite'
    monkeypatch.setattr(api,'time',clock)
    monkeypatch.setenv('SJTU_API_COORDINATOR_DB',str(path))
    monkeypatch.setenv('SJTU_API_REQUESTS_PER_MINUTE_OVERRIDE','200')
    monkeypatch.setenv('SJTU_API_TOKENS_PER_MINUTE','900000')
    return clock,path

def test_first_two_hundred_dispatch_together_and_next_waits(ready):
    clock,_=ready;starts=[]
    for _ in range(201):
        api.campus_request(URL,{},1,lambda _:starts.append(clock.now),payload={})
    assert starts[:200]==[1000.0]*200
    assert 1060<=starts[200]<=1060.25

def test_single_paper_burst_uses_available_slots_across_instances(ready):
    clock,path=ready;starts=[]
    first=api.CampusRequestCoordinator(path,max_concurrent=16,requests_per_minute=200,tokens_per_minute=900000)
    second=api.CampusRequestCoordinator(path,max_concurrent=16,requests_per_minute=200,tokens_per_minute=900000)
    with ExitStack() as slots:
        for i in range(8):
            gate=first if i%2 else second
            slots.enter_context(gate.slot('same-key',timeout=.1,token_budget={'estimated':100}))
            starts.append(clock.now)
        with sqlite3.connect(path) as db:
            assert db.execute('SELECT count(*) FROM leases').fetchone()[0]==8
    assert starts==[1000.0]*8

def test_stale_spacing_timestamp_does_not_block_available_quota(ready):
    clock,path=ready;gate=api.CampusRequestCoordinator(path,requests_per_minute=200)
    with sqlite3.connect(path) as db:db.execute('INSERT INTO accounts VALUES (?,?,0)',('same',1100))
    with gate.slot('same',timeout=.1):assert clock.now==1000

def test_removing_spacing_preserves_provider_cooldown(ready):
    clock,path=ready;gate=api.CampusRequestCoordinator(path,requests_per_minute=200)
    with sqlite3.connect(path) as db:db.execute('INSERT INTO accounts VALUES (?,0,?)',('same',1002))
    with gate.slot('same',timeout=3):assert 1002<=clock.now<=1002.25

def test_burst_cannot_exceed_http_concurrency_capacity(ready):
    _,path=ready;gate=api.CampusRequestCoordinator(path,max_concurrent=2,requests_per_minute=200)
    with ExitStack() as slots:
        for _ in range(2):slots.enter_context(gate.slot('same',timeout=.1))
        with pytest.raises(TimeoutError):
            with gate.slot('same',timeout=.1):pytest.fail('Third request exceeded capacity')
        with sqlite3.connect(path) as db:assert db.execute('SELECT count(*) FROM leases').fetchone()[0]==2
