import sqlite3
import subprocess
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from problem_solving_engine import api, service
from problem_solving_engine.config import Settings
from problem_solving_engine.engine import ProblemSolvingEngine, TaskPersistenceError
from problem_solving_engine.models import Analysis, Plan, TaskInput, TaskRecord, TaskStatus
from problem_solving_engine.store import TaskStore
from problem_solving_engine.tools import build_default_registry


@pytest.mark.parametrize('persistent', [False, True])
@pytest.mark.parametrize('via_api', [False, True])
def test_terminal_commit_failure(tmp_path, monkeypatch, persistent, via_api):
    path = tmp_path / 'isolated.db'
    settings = replace(Settings.from_env(), database_path=path, working_directory=tmp_path,
                       read_directory=tmp_path,
                       agent_api_token='test-token', allowed_executables=('test-command',))
    (tmp_path / 'sample').write_text('prior result', encoding='utf-8')
    attempts = []

    class Store(TaskStore):
        def save(self, task):
            self.reject_commit = task.status == 'FAILED' and (persistent or not attempts)
            try:
                super().save(task)
            finally:
                self.reject_commit = False

        def _connect(self):
            connection = super()._connect()
            if getattr(self, 'reject_commit', False):
                def authorize(action, arg, *_):
                    if action == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT':
                        attempts.append(arg)
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK
                connection.set_authorizer(authorize)
            return connection

    store = Store(path)
    model = Mock()
    model.complete_json.side_effect = [
        Analysis(category='', difficulty='', impact='', uncertainty='', facts=[], hypotheses=[],
                 missing_information=[], risks=[], recommendation=''),
        Plan.model_validate(dict(summary='', validation_strategy=[], rollback_or_containment='',
            steps=[dict(step_id=name, description=name, success_condition='', failure_condition='',
                        tool_call=dict(tool_name=name, arguments=args, purpose='',
                                       expected_result='', requires_approval=False))
                   for name, args in [('read_text_file', {'path': 'sample'}),
                                      ('run_process', {'executable': 'test-command'})]])),
    ]
    process = Mock(return_value=subprocess.CompletedProcess(['test-command'], 1, '', 'failed'))
    monkeypatch.setattr(subprocess, 'run', process)
    task = TaskInput(problem='Test persistence')
    headers = {'Authorization': 'Bearer test-token'}
    if via_api:
        monkeypatch.setattr(api, 'TaskStore', lambda _: store)
        monkeypatch.setattr(service, 'LiteLLMClient', lambda _: model)
        monkeypatch.setattr(service.ApprovalBroker, 'request', lambda *_: True)
        app = api.create_app(settings)
        worker = app.state.service
        done = Event()
        observe = worker._observe

        def notify(*args):
            observe(*args)
            done.set()

        monkeypatch.setattr(worker, '_observe', notify)
        with TestClient(app) as client:
            reply = client.post('/v1/tasks', json={'task': task.model_dump()}, headers=headers)
            assert reply.status_code == 202
            task_id = reply.json()['task_id']
            assert done.wait(15)
            response = client.get(reply.json()['status_url'], headers=headers)
            if persistent:
                assert response.status_code == 503
                assert response.json()['detail'] == dict(code='TASK_PERSISTENCE_UNCONFIRMED',
                    task_id=task_id, execution_failed=True)
            else:
                assert response.status_code == 200 and response.json()['status'] == 'FAILED'
    else:
        task_id = 'direct'
        engine = ProblemSolvingEngine(settings, model, store,
            build_default_registry(settings.allowed_executables, tmp_path, read_directory=tmp_path),
            approval_callback=lambda *_: True)
        if persistent:
            with pytest.raises(TaskPersistenceError) as raised:
                engine.run(task, task_id=task_id)
            error = raised.value
            assert error.task_id == task_id
            assert error.execution_errors == ('Process exit code: 1',)
            assert isinstance(error.initial_error, sqlite3.DatabaseError)
            assert isinstance(error.write_error, sqlite3.DatabaseError)
        else:
            assert engine.run(task, task_id=task_id).status == 'FAILED'

    with closing(sqlite3.connect(path)) as connection:
        status = connection.execute(
            'SELECT status FROM tasks WHERE task_id=?', (task_id,),
        ).fetchone()
    assert status == ('EXECUTING' if persistent else 'FAILED',)
    saved = TaskStore(path).get(task_id)
    assert saved is not None and saved.step_results[0].output == 'prior result'
    assert len(saved.step_results) == (1 if persistent else 2)
    if not persistent:
        assert saved.step_results[1].error == 'Process exit code: 1'
        assert 'DatabaseError' in saved.error
    assert len(attempts) == (2 if persistent else 1)
    process.assert_called_once()

    if via_api and persistent:
        # Recover with a new service and an unfaulted connection to the same file.
        monkeypatch.setattr(api, 'TaskStore', TaskStore)
        restarted = api.create_app(settings)
        with TestClient(restarted) as client:
            recovered = client.get(f'/v1/tasks/{task_id}', headers=headers)
        assert recovered.status_code == 200
        payload = recovered.json()
        assert payload['status'] == 'FAILED'
        assert 'Service restarted during execution' in payload['error']
        assert payload['final_report'] == payload['error']
        assert [step['output'] for step in payload['step_results']] == ['prior result']
        assert 'Process exit code: 1' not in recovered.text
        with closing(sqlite3.connect(path)) as connection:
            row = connection.execute(
                'SELECT status FROM tasks WHERE task_id=?', (task_id,),
            ).fetchone()
        assert row == ('FAILED',)
        process.assert_called_once()
        assert model.complete_json.call_count == 2


@pytest.mark.parametrize('deny_at', ['approval_update', 'task_commit', None])
def test_recovery_startup_with_write_failure(tmp_path, monkeypatch, deny_at):
    path = tmp_path / 'recovery.db'
    store = TaskStore(path)
    task = TaskRecord(task_id='interrupted', task_input=TaskInput(problem='Recovery probe'),
                      status=TaskStatus.EXECUTING)
    store.save(task)
    store.create_approval('pending', task.task_id, 'Recovery probe')
    attempts = []

    class FaultStore(TaskStore):
        def _connect(self):
            con = super()._connect()
            writing_task = False

            def authorize(action, arg, *_):
                nonlocal writing_task
                if action == sqlite3.SQLITE_INSERT and arg == 'tasks':
                    writing_task = True
                if ((deny_at == 'approval_update' and action == sqlite3.SQLITE_UPDATE
                     and arg == 'approvals') or
                    (deny_at == 'task_commit' and writing_task
                     and action == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT')):
                    attempts.append(arg)
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            con.set_authorizer(authorize)
            return con

    model = Mock()
    submit = Mock()
    monkeypatch.setattr(api, 'TaskStore', FaultStore)
    monkeypatch.setattr(service, 'LiteLLMClient', model)
    monkeypatch.setattr(service.ThreadPoolExecutor, 'submit', submit)
    settings = replace(Settings.from_env(), database_path=path, agent_api_token='test-token')
    if deny_at is None:
        with TestClient(api.create_app(settings)) as client:
            result = client.get('/v1/tasks/interrupted', headers={
                'Authorization': 'Bearer test-token',
            })
        assert result.status_code == 200 and result.json()['status'] == 'FAILED'
        assert not attempts
    else:
        with pytest.raises(sqlite3.DatabaseError, match='not authorized'):
            api.create_app(settings)
        assert attempts == ['approvals' if deny_at == 'approval_update' else 'COMMIT']
    with closing(sqlite3.connect(path)) as fresh:
        expected_task = 'FAILED' if deny_at is None else 'EXECUTING'
        assert fresh.execute('SELECT status FROM tasks').fetchone() == (expected_task,)
        expected = 'REJECTED' if deny_at is None else 'PENDING'
        assert fresh.execute('SELECT status FROM approvals').fetchone() == (expected,)
    saved = TaskStore(path).get(task.task_id)
    assert saved is not None and saved.status == expected_task
    submit.assert_not_called()
    model.assert_not_called()


@pytest.mark.parametrize('received_first', [True, False])
@pytest.mark.parametrize('deny_commit', [True, False])
def test_mixed_recovery_queues_after_writes(tmp_path, monkeypatch, received_first, deny_commit):
    path = tmp_path / 'mixed.db'
    store = TaskStore(path)
    task_input = TaskInput(problem='Mixed startup recovery')
    for task_id, status, second in (
        ('received', TaskStatus.RECEIVED, int(received_first)),
        ('interrupted', TaskStatus.EXECUTING, int(not received_first)),
    ):
        store.save(TaskRecord(task_id=task_id, task_input=task_input, status=status,
                              created_at=datetime(2026, 1, 1, 0, 0, second, tzinfo=UTC)))
    store.create_approval('pending', 'interrupted', 'Recovery probe')
    observed = []

    def fake_worker(_service, _input, task_id, _source):
        with closing(sqlite3.connect(path)) as fresh:
            status = fresh.execute(
                "SELECT status FROM tasks WHERE task_id='interrupted'",
            ).fetchone()
        observed.append((task_id, status))

    class FaultStore(TaskStore):
        def _connect(self):
            con = super()._connect()

            def authorize(action, arg, *_):
                if deny_commit and action == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT':
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            con.set_authorizer(authorize)
            return con

    executor = service.ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(service, 'ThreadPoolExecutor', lambda **_: executor)
    monkeypatch.setattr(service.AgentTaskService, '_run', fake_worker)
    monkeypatch.setattr(api, 'TaskStore', FaultStore)
    settings = replace(Settings.from_env(), database_path=path, agent_api_token='test-token')
    with executor:
        if deny_commit:
            with pytest.raises(sqlite3.DatabaseError, match='not authorized'):
                api.create_app(settings)
        else:
            with TestClient(api.create_app(settings)) as client:
                assert client.get('/health').status_code == 200

    assert observed == ([] if deny_commit else [('received', ('FAILED',))])
    with closing(sqlite3.connect(path)) as fresh:
        assert dict(fresh.execute('SELECT task_id,status FROM tasks')) == {
            'received': 'RECEIVED', 'interrupted': 'EXECUTING' if deny_commit else 'FAILED',
        }
        assert fresh.execute('SELECT status FROM approvals').fetchone() == (
            'PENDING' if deny_commit else 'REJECTED',
        )


@pytest.mark.parametrize('newer_count', [499, 500])
def test_recovery_scan_limit(tmp_path, monkeypatch, newer_count):
    path = tmp_path / 'limit.db'
    store = TaskStore(path)
    task_input = TaskInput(problem='Startup scan limit')
    store.save(TaskRecord(task_id='old', task_input=task_input, status=TaskStatus.EXECUTING,
                          created_at=datetime(2026, 1, 1, tzinfo=UTC)))
    store.create_approval('old-approval', 'old', 'Recovery probe')
    store.save(TaskRecord(task_id='queued', task_input=task_input, status=TaskStatus.RECEIVED,
                          created_at=datetime(2025, 12, 31, tzinfo=UTC)))
    for index in range(newer_count):
        store.save(TaskRecord(task_id=f'new-{index}', task_input=task_input,
                              status=TaskStatus.COMPLETED,
                              created_at=datetime(2026, 1, 2, tzinfo=UTC)))

    submit = Mock()
    monkeypatch.setattr(service.ThreadPoolExecutor, 'submit', submit)
    settings = replace(Settings.from_env(), database_path=path, agent_api_token='test-token')
    with TestClient(api.create_app(settings)) as client:
        headers = {'Authorization': 'Bearer test-token'}
        reply = client.get('/v1/tasks/old', headers=headers)
        listing = client.get('/v1/tasks?limit=500', headers=headers)
    assert reply.status_code == 200 and reply.json()['status'] == 'FAILED'
    assert listing.status_code == 200 and len(listing.json()) == 200
    with closing(sqlite3.connect(path)) as con:
        assert con.execute('SELECT COUNT(*) FROM tasks').fetchone() == (newer_count + 2,)
        assert con.execute("SELECT status FROM tasks WHERE task_id='old'").fetchone() == (
            'FAILED',
        )
        assert con.execute('SELECT status FROM approvals').fetchone() == ('REJECTED',)
        assert con.execute("SELECT status FROM tasks WHERE task_id='queued'").fetchone() == (
            'RECEIVED',
        )
    assert submit.call_count == 1 and submit.call_args.args[2] == 'queued'
