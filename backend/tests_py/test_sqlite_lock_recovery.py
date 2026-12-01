"""Transient real database locks must not resend successful paid requests."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import json,sqlite3
from urllib.error import HTTPError
import pytest
from test_account_credit import account, row, response, RULE, PAYLOAD
from paper_compiler.account_credit import bill_model_request
from paper_compiler.campus_requests import CampusRequestCoordinator
from paper_compiler.sqlite_recovery import retry_busy


def test_recovery_has_bounded_diagnostic_timeout():
    attempts=[]
    def busy():
        attempts.append(True)
        raise sqlite3.OperationalError('database is locked')
    with pytest.raises(sqlite3.OperationalError,match='account_credit.settle.commit'):
        retry_busy(busy,stage='account_credit.settle.commit',timeout=.01)
    assert len(attempts)>=2


def test_recovery_does_not_retry_non_lock_errors():
    attempts=[]
    def invalid():
        attempts.append(True)
        raise sqlite3.OperationalError('no such table: missing')
    with pytest.raises(sqlite3.OperationalError,match='no such table'):
        retry_busy(invalid,stage='test')
    assert len(attempts)==1

def short_native_wait(monkeypatch):
    original=sqlite3.connect
    busy=Event()
    class Connection(sqlite3.Connection):
        def execute(self,*args,**kwargs):
            try:return super().execute(*args,**kwargs)
            except sqlite3.OperationalError as error:
                if 'locked' in str(error):busy.set()
                raise
        def commit(self):
            try:return super().commit()
            except sqlite3.OperationalError as error:
                if 'locked' in str(error):busy.set()
                raise
    def connect(*args,**kwargs):
        kwargs.update(timeout=.01,factory=Connection)
        return original(*args,**kwargs)
    monkeypatch.setattr(sqlite3,'connect',connect)
    return original,busy

@pytest.mark.parametrize('phase',['reserve','settle','failed'])
def test_credit_recovers_real_lock_without_repeating_http_or_charge(account,monkeypatch,phase):
    _,path=account
    connect,busy=short_native_wait(monkeypatch)
    blocker=connect(path,isolation_level=None,check_same_thread=False)
    sent=[];raw=json.dumps(response()).encode()
    if phase=='reserve':blocker.execute('BEGIN IMMEDIATE')
    def send():
        sent.append(True)
        if phase=='settle':
            blocker.execute('BEGIN');blocker.execute('SELECT * FROM paper_lint_credit_accounts').fetchall()
        if phase=='failed':
            blocker.execute('BEGIN IMMEDIATE');raise HTTPError('https://example.test',429,'busy',{},None)
        return raw
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(bill_model_request,PAYLOAD,send,rule_id=RULE)
            assert busy.wait(3),'The native busy timeout was not exercised'
            if phase=='reserve':assert not sent
            blocker.rollback()
            if phase=='failed':
                with pytest.raises(HTTPError):future.result(timeout=5)
            else:assert future.result(timeout=5)==raw
        assert len(sent)==1
        value=row(path,"SELECT * FROM paper_lint_credit_accounts WHERE user_id='alice'")
        assert value['reserved_nano']==0 and value['spent_nano']==(0 if phase=='failed' else 180_000)
        assert row(path,'SELECT count(*) AS n FROM paper_lint_credit_calls')['n']==1
    finally:blocker.close()

@pytest.mark.parametrize('phase',['initialize','cleanup'])
def test_campus_maintenance_recovers_real_lock_without_repeating_transport(tmp_path,monkeypatch,phase):
    path=tmp_path/'quota.sqlite'
    gate=CampusRequestCoordinator(path)
    connect,busy=short_native_wait(monkeypatch)
    blocker=connect(path,isolation_level=None,check_same_thread=False)
    sent=[]
    if phase=='initialize':blocker.execute('BEGIN IMMEDIATE')
    def run():
        if phase=='initialize':return CampusRequestCoordinator(path)
        with gate.slot('account',timeout=2,token_budget={'estimated':5}):
            sent.append(True);blocker.execute('BEGIN IMMEDIATE')
        return 'valid-response'
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(run)
            assert busy.wait(3)
            blocker.rollback()
            result=future.result(timeout=5)
        if phase=='cleanup':
            assert result=='valid-response' and len(sent)==1
            with connect(path) as db:
                assert db.execute('SELECT count(*) FROM leases').fetchone()[0]==0
                assert db.execute('SELECT count(*) FROM request_completions').fetchone()[0]==1
    finally:blocker.close()
