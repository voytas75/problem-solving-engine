import os
import select
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from problem_solving_engine.execution_guard import execution_guard
from problem_solving_engine.models import TaskInput, TaskRecord, TaskStatus
from problem_solving_engine.store import TaskStore


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux execution lock')
def test_api_owner_blocks_cli_and_second_api_until_process_dies(tmp_path):
    db = tmp_path / 'state.db'
    env = dict(os.environ, PSE_DB_PATH=str(db), PSE_AGENT_API_TOKEN='fixture',
               PYTHON_DOTENV_DISABLED='1')
    api = 'from problem_solving_engine.api import create_app; app = create_app()'
    with subprocess.Popen(
        [sys.executable, '-c', api + '; print("ready", flush=True); input()'],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as owner:
        try:
            assert owner.stdout is not None and select.select([owner.stdout], [], [], 15)[0]
            assert owner.stdout.readline().strip() == 'ready'
            for args in (['-c', api], ['-m', 'problem_solving_engine.cli', 'run', 'fixture']):
                result = subprocess.run([sys.executable, *args], env=env,
                                        capture_output=True, text=True, timeout=15)
                assert result.returncode != 0
                assert 'Another PSE executor owns this database.' in result.stderr
        finally:
            owner.kill()
            owner.wait(timeout=15)
    with execution_guard(db):
        assert db.is_file()


def test_only_one_claim_and_payload_matches(tmp_path):
    path = tmp_path / 'state.db'
    store = TaskStore(path)
    store.receive(TaskRecord(task_id='fixture', task_input=TaskInput(problem='fixture')))
    barrier = Barrier(2)

    def claim():
        barrier.wait(timeout=5)
        return store.claim('fixture')

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(claim), pool.submit(claim)
        assert sum(item.result() is not None for item in (first, second)) == 1
    saved = TaskStore(path).get('fixture')
    assert saved is not None and saved.status == TaskStatus.ANALYZING


def test_failed_claim_preserves_received(tmp_path):
    path = tmp_path / 'state.db'
    store = TaskStore(path)
    store.receive(TaskRecord(task_id='fixture', task_input=TaskInput(problem='fixture')))
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('''CREATE TRIGGER deny_claim BEFORE UPDATE ON tasks
            BEGIN SELECT RAISE(ABORT, 'fixture denial'); END''')
    with pytest.raises(sqlite3.DatabaseError, match='fixture denial'):
        store.claim('fixture')
    saved = TaskStore(path).get('fixture')
    assert saved is not None and saved.status == TaskStatus.RECEIVED
