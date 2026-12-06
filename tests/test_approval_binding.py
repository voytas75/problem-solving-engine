import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import time

import pytest

from problem_solving_engine.store import TaskStore

SNAPSHOT = b'{"alias":"test-service","tool":"service.status.local.v1"}'


def test_binding_transaction_and_single_consumer(tmp_path):
    path = tmp_path / 'approval.db'
    store = TaskStore(path)
    store.create_bound_approval('a', 't', 'read', attempt_id='i', snapshot=SNAPSHOT,
                                expires_at=time() + 60)
    with pytest.raises(sqlite3.IntegrityError):
        store.create_bound_approval('orphan', 't', 'read', attempt_id='i', snapshot=SNAPSHOT,
                                    expires_at=time() + 60)
    assert store.get_approval('orphan') is None
    assert not store.consume_bound_approval('a', 't', attempt_id='i', snapshot=SNAPSHOT)
    assert store.decide_approval('a', True, 'operator')
    for task, attempt, snapshot in [('x', 'i', SNAPSHOT), ('t', 'x', SNAPSHOT),
                                    ('t', 'i', SNAPSHOT + b' ')]:
        assert not store.consume_bound_approval('a', task, attempt_id=attempt, snapshot=snapshot)

    barrier = Barrier(2)

    def consume():
        barrier.wait(timeout=5)
        return store.consume_bound_approval('a', 't', attempt_id='i', snapshot=SNAPSHOT)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(consume) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in futures) == [False, True]
    with sqlite3.connect(path) as con:
        assert con.execute('SELECT consumed_at FROM approval_bindings').fetchone()[0] > 0
    assert not TaskStore(path).consume_bound_approval('a', 't', attempt_id='i', snapshot=SNAPSHOT)


def test_expiry_and_legacy(tmp_path, monkeypatch):
    store = TaskStore(tmp_path / 'approval.db')
    clock = 'problem_solving_engine.store.time'
    monkeypatch.setattr(clock, lambda: 5.0)
    for key in ('late', 'approved'):
        store.create_bound_approval(key, 't', key, attempt_id=key, snapshot=SNAPSHOT,
                                    expires_at=10.0)
    assert store.decide_approval('approved', True, 'operator')
    monkeypatch.setattr(clock, lambda: 10.0)
    assert not store.decide_approval('late', True, 'operator')
    assert not store.consume_bound_approval(
        'approved', 't', attempt_id='approved', snapshot=SNAPSHOT,
    )
    store.create_approval('legacy', 't', 'old')
    assert store.decide_approval('legacy', True, 'operator')
    assert not store.consume_bound_approval('legacy', 't', attempt_id='legacy', snapshot=SNAPSHOT)


def test_failed_consumption_write_does_not_claim(tmp_path):
    path = tmp_path / 'approval.db'
    store = TaskStore(path)
    store.create_bound_approval('a', 't', 'read', attempt_id='i', snapshot=SNAPSHOT,
                                expires_at=time() + 60)
    assert store.decide_approval('a', True, 'operator')
    with sqlite3.connect(path) as con:
        con.execute("CREATE TRIGGER fail_claim BEFORE UPDATE ON approval_bindings "
                    "BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        store.consume_bound_approval('a', 't', attempt_id='i', snapshot=SNAPSHOT)
    with sqlite3.connect(path) as con:
        assert con.execute('SELECT consumed_at FROM approval_bindings').fetchone() == (None,)
