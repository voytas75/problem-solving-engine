import multiprocessing
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from time import monotonic, sleep
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from problem_solving_engine import cli, service, service_status_systemd, typed_tools
from problem_solving_engine.api import create_app
from problem_solving_engine.approval import ApprovalBroker
from problem_solving_engine.config import Settings
from problem_solving_engine.engine import ProblemSolvingEngine
from problem_solving_engine.execution_guard import execution_guard
from problem_solving_engine.models import (
    Analysis,
    Plan,
    TaskInput,
    TaskRecord,
    TaskStatus,
    Validation,
)
from problem_solving_engine.service_status_tool import (
    SERVICE_STATUS_CAPABILITY,
    SERVICE_STATUS_ID,
    ServiceObservation,
    build_service_status_registry,
)
from problem_solving_engine.store import TaskStore
from problem_solving_engine.typed_tools import ID, build_fixture_registry


def fixture_model(arguments, tool_name=ID):
    llm = Mock()
    llm.complete_json.side_effect = [
        Analysis(category='', difficulty='', impact='', uncertainty='', facts=[], hypotheses=[],
                 missing_information=[], risks=[], recommendation=''),
        Plan.model_validate({'summary': '', 'validation_strategy': [],
                             'rollback_or_containment': '', 'steps': [{
                                 'step_id': 'fixture', 'description': '', 'success_condition': '',
                                 'failure_condition': '', 'tool_call': {
                                     'tool_name': tool_name, 'arguments': arguments, 'purpose': '',
                                     'expected_result': '', 'requires_approval': False}}]}),
        Validation(passed=True, confidence='high', verified_criteria=[], unverified_criteria=[],
                   defects=[], rationale=''),
    ]
    return llm


@pytest.mark.parametrize('case', ['ok', 'extra', 'scope', 'denied', 'wrong', 'timeout', 'limit'])
def test_fixture_flow(tmp_path, case):
    arguments = {'name': 'HEALTH.example.test', 'record_type': 'A'}
    if case == 'extra':
        arguments['extra'] = 'not allowed'
    if case == 'scope':
        arguments['name'] = 'other.example.test'
    llm = fixture_model(arguments)
    transport = Mock(return_value={
        'wrong': ('192.0.2.2',), 'limit': ('192.0.2.1',) * 17,
    }.get(case, ('192.0.2.1',)))
    if case == 'timeout':
        transport.side_effect = TimeoutError('synthetic private detail')
    approval = Mock(return_value=case != 'denied')
    settings = replace(Settings.from_env(), require_approval=False)
    path = tmp_path / 'fixture.db'
    registry = build_fixture_registry(transport, capabilities=frozenset({'fixture.dns.read'}))
    engine = ProblemSolvingEngine(settings, llm, TaskStore(path), registry, approval)
    task = engine.run(TaskInput(problem='Read offline fixture'))
    saved = TaskStore(path).get(task.task_id)
    assert saved is not None
    assert saved.status == (TaskStatus.COMPLETED if case == 'ok' else TaskStatus.FAILED)
    assert approval.call_count == int(case not in {'extra', 'scope'})
    assert transport.call_count == int(case not in {'extra', 'scope', 'denied'})
    assert llm.complete_json.call_count == (3 if case == 'ok' else 2)
    assert 'synthetic private detail' not in saved.model_dump_json()
    if case == 'ok':
        assert transport.call_args.args[0].name == 'health.example.test'
        assert saved.step_results[0].evidence == [
            'Matched expected fixture',
            'Engine confirmed required approval before execution.',
        ]


@pytest.mark.parametrize('tool_name', [ID, 'run_process'])
def test_controlled_fixture_through_cli(tmp_path, monkeypatch, tool_name):
    path = tmp_path / 'cli.db'
    monkeypatch.setattr('problem_solving_engine.config.load_dotenv', lambda: None)
    monkeypatch.setenv('PSE_TOOL_PROFILE', 'controlled-fixture')
    monkeypatch.setenv('PSE_DB_PATH', str(path))
    monkeypatch.setenv('PSE_REQUIRE_APPROVAL', 'false')
    monkeypatch.setattr(sys, 'argv', ['ps-engine', 'run', 'Read offline fixture'])
    llm = fixture_model({'name': 'health.example.test', 'record_type': 'A'}, tool_name)
    monkeypatch.setattr(cli, 'LiteLLMClient', Mock(return_value=llm))
    approval = Mock(return_value='yes')
    transport = Mock(wraps=typed_tools._offline_fixture)
    legacy = Mock(side_effect=AssertionError('Legacy registry must not be created'))
    monkeypatch.setattr('builtins.input', approval)
    monkeypatch.setattr(typed_tools, '_offline_fixture', transport)
    monkeypatch.setattr(typed_tools, 'build_default_registry', legacy)

    if tool_name == ID:
        cli.main()
        approval.assert_called_once()
        transport.assert_called_once()
    else:
        with pytest.raises(SystemExit) as stopped:
            cli.main()
        assert stopped.value.code == 2
        approval.assert_not_called()
        transport.assert_not_called()
    legacy.assert_not_called()
    store = TaskStore(path, read_only=True)
    row, = store.list()
    saved = store.get(row['task_id'])
    assert saved is not None
    step, = saved.step_results
    if tool_name == ID:
        assert saved.status == TaskStatus.COMPLETED
        assert '192.0.2.1' in step.output
        assert 'Matched expected fixture' in step.evidence
    else:
        assert saved.status == TaskStatus.FAILED
        assert 'Tool is not registered' in step.error
        assert llm.complete_json.call_count == 2


def test_unknown_profile_does_not_fall_back(monkeypatch):
    monkeypatch.setenv('PSE_TOOL_PROFILE', 'invalid')
    with pytest.raises(ValueError, match='PSE_TOOL_PROFILE'):
        Settings.from_env()


def binding_broker(store, monkeypatch, approval, *, tamper=False):
    broker = ApprovalBroker(store)

    def decide(approval_id, _deadline):
        decision = approval()
        assert store.decide_approval(approval_id, decision, 'test operator')
        if tamper:
            with store._connect() as con:
                con.execute('UPDATE approval_bindings SET snapshot=?', (b'{}',))
        return decision

    monkeypatch.setattr(broker, '_wait', decide)
    return broker


@pytest.mark.parametrize('case', [
    'ok', 'mismatch', 'denied', 'scope', 'extra', 'timeout', 'tampered', 'no_broker',
])
def test_service_status_with_independent_observations(tmp_path, monkeypatch, case):
    arguments = {'alias': 'test-service'}
    if case == 'extra':
        arguments['unit'] = 'unapproved.service'
    llm = fixture_model(arguments, SERVICE_STATUS_ID)
    read = Mock(return_value=ServiceObservation(unit='pse-test.service', state='inactive'))
    verify = Mock(return_value=ServiceObservation(
        unit='pse-test.service', state='active' if case == 'mismatch' else 'inactive',
    ))
    if case == 'timeout':
        read.side_effect = TimeoutError('private diagnostic')
    approval = Mock(return_value=case != 'denied')
    capabilities = frozenset() if case == 'scope' else frozenset({SERVICE_STATUS_CAPABILITY})
    registry = build_service_status_registry(read, verify, capabilities=capabilities)
    path = tmp_path / 'service.db'
    settings = replace(Settings.from_env(), require_approval=False)
    store = TaskStore(path)
    broker = binding_broker(store, monkeypatch, approval, tamper=case == 'tampered')
    legacy = Mock(return_value=True)
    task = ProblemSolvingEngine(
        settings, llm, store, registry, legacy,
        approval_broker=None if case == 'no_broker' else broker,
    ).run(
        TaskInput(problem='Read fixture service status'),
    )
    saved = TaskStore(path, read_only=True).get(task.task_id)
    assert saved is not None
    step, = saved.step_results
    assert saved.status == (TaskStatus.COMPLETED if case == 'ok' else TaskStatus.FAILED)
    legacy.assert_not_called()
    assert approval.call_count == int(case not in {'scope', 'extra', 'no_broker'})
    assert read.call_count == int(case in {'ok', 'mismatch', 'timeout'})
    assert verify.call_count == int(case in {'ok', 'mismatch'})
    assert llm.complete_json.call_count == (3 if case == 'ok' else 2)
    if case == 'ok':
        assert read.call_args == verify.call_args
        with store._connect() as con:
            row = con.execute('SELECT * FROM approval_bindings').fetchone()
        assert row['consumed_at'] is not None
        assert not store.consume_bound_approval(
            row['approval_id'], task.task_id, attempt_id=row['attempt_id'],
            snapshot=row['snapshot'],
        )
        assert 'inactive' in step.output
        assert 'Separate verifier agreed on unit and state.' in step.evidence
    else:
        assert step.status != 'SUCCEEDED'
        assert not step.evidence
        assert 'private diagnostic' not in saved.model_dump_json()
    if case == 'mismatch':
        assert 'UNVERIFIED_RESULT' in step.error


@pytest.mark.parametrize('missing', [False, True])
def test_systemd_status_through_engine(tmp_path, monkeypatch, missing):
    show = Mock(return_value=subprocess.CompletedProcess(
        [], 0, 'Id=pse-test.service\nLoadState='
        + ('not-found' if missing else 'loaded') + '\nActiveState=inactive\n',
    ))
    verify = Mock(return_value=subprocess.CompletedProcess([], 3, 'inactive\n'))

    def query(_unit, _deadline, operation, *_options):
        return show() if operation == 'show' else verify()

    monkeypatch.setattr(service_status_systemd, '_query', query)
    registry = service_status_systemd.build_user_systemd_test_registry(
        capabilities=frozenset({SERVICE_STATUS_CAPABILITY}),
    )
    path = tmp_path / 'systemd.db'
    store = TaskStore(path)
    task = ProblemSolvingEngine(
        Settings.from_env(), fixture_model({'alias': 'test-service'}, SERVICE_STATUS_ID),
        store, registry,
        approval_broker=binding_broker(store, monkeypatch, Mock(return_value=True)),
    ).run(TaskInput(problem='Read test service state'))
    saved = TaskStore(path, read_only=True).get(task.task_id)
    assert saved is not None
    step, = saved.step_results
    show.assert_called_once()
    if missing:
        assert saved.status == TaskStatus.FAILED
        assert 'UNIT_NOT_LOADED' in step.error
        assert not step.output
        verify.assert_not_called()
    else:
        assert saved.status == TaskStatus.COMPLETED
        assert 'inactive' in step.output
        verify.assert_called_once()


@pytest.mark.parametrize('case', ['approved', 'expired', 'failed_write'])
def test_bound_approval_polling_through_engine(tmp_path, case):
    store = TaskStore(tmp_path / 'polling.db')
    operator = TaskStore(store.path)
    if case == 'failed_write':
        with operator._connect() as con:
            con.execute(
                "CREATE TRIGGER fail_consumption BEFORE UPDATE ON approval_bindings "
                "BEGIN SELECT RAISE(ABORT, 'synthetic write failure'); END"
            )
    observation = ServiceObservation(unit='pse-test.service', state='inactive')
    read, verify = Mock(return_value=observation), Mock(return_value=observation)
    registry = build_service_status_registry(
        read, verify, capabilities=frozenset({SERVICE_STATUS_CAPABILITY}),
    )
    broker = ApprovalBroker(store, timeout_seconds=1 if case == 'expired' else 10,
                            poll_seconds=0.01)
    engine = ProblemSolvingEngine(
        Settings.from_env(), fixture_model({'alias': 'test-service'}, SERVICE_STATUS_ID),
        store, registry, approval_broker=broker,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(engine.run, TaskInput(problem='Read fixture service status'))
        if case != 'expired':
            deadline = monotonic() + 5
            while not (pending := operator.list_approvals()):
                assert not future.done()
                assert monotonic() < deadline
                sleep(0.01)
            read.assert_not_called()
            assert operator.decide_approval(pending[0]['approval_id'], True, 'test operator')
        task = future.result(timeout=12)

    saved = TaskStore(store.path, read_only=True).get(task.task_id)
    assert saved is not None
    with operator._connect() as con:
        row = con.execute(
            'SELECT a.status, a.decision_by, b.consumed_at FROM approvals a '
            'JOIN approval_bindings b USING (approval_id)'
        ).fetchone()
    if case == 'approved':
        assert saved.status == TaskStatus.COMPLETED
        assert row['status'] == 'APPROVED' and row['consumed_at'] is not None
        read.assert_called_once()
        verify.assert_called_once()
    else:
        assert saved.status == TaskStatus.FAILED
        assert row['consumed_at'] is None
        read.assert_not_called()
        verify.assert_not_called()
        if case == 'expired':
            assert row['status'] == 'REJECTED' and row['decision_by'] == 'system:timeout'
        else:
            assert row['status'] == 'APPROVED'


@pytest.mark.parametrize('live', [False, pytest.param(True, marks=pytest.mark.skipif(
    os.getenv('PSE_TEST_USER_SYSTEMD') != '1', reason='Requires dedicated local user-systemd unit',
))])
def test_bound_approval_through_split_role_api(tmp_path, monkeypatch, live):
    path = tmp_path / 'api.db'
    cfg = replace(Settings.from_env(), database_path=path, agent_api_token='fixture-agent',
                  approver_api_token='fixture-operator', approval_timeout_seconds=8,
                  tool_profile='user-systemd-test' if live else 'controlled-fixture',
                  api_host='127.0.0.1', systemd_test_db_path=path if live else None)
    observation = ServiceObservation(unit='pse-test.service', state='inactive')
    read, verify = Mock(return_value=observation), Mock(return_value=observation)
    registry = build_service_status_registry(
        read, verify, capabilities=frozenset({SERVICE_STATUS_CAPABILITY}),
    )
    llm = fixture_model({'alias': 'test-service'}, SERVICE_STATUS_ID)
    if live:
        read = Mock(wraps=service_status_systemd._read)
        verify = Mock(wraps=service_status_systemd._verify)
        monkeypatch.setattr(service_status_systemd, '_read', read)
        monkeypatch.setattr(service_status_systemd, '_verify', verify)
    monkeypatch.setattr(service, 'LiteLLMClient', Mock(return_value=llm))
    if not live:
        monkeypatch.setattr(service, 'build_runtime_registry', Mock(return_value=registry))
    agent = {'Authorization': 'Bearer fixture-agent'}
    operator = {'Authorization': 'Bearer fixture-operator'}

    def wait_for(fetch, ready):
        deadline = monotonic() + 6
        while True:
            value = fetch()
            if ready(value):
                return value
            assert monotonic() < deadline, value
            sleep(0.02)

    with TestClient(create_app(cfg)) as client:
        response = client.post('/v1/tasks', headers=agent, json={
            'task': {'problem': 'Read test service state'},
        })
        assert response.status_code == 202
        task_id = response.json()['task_id']
        pending = wait_for(lambda: client.get('/v1/approvals', headers=operator).json(), bool)
        approval, = pending
        assert approval['task_id'] == task_id
        decision = f"/v1/approvals/{approval['approval_id']}/decision"
        payload = {'approved': True, 'decided_by': 'test operator'}
        assert client.post(decision, headers=agent, json=payload).status_code == 403
        assert client.get('/v1/approvals', headers=operator).json() == pending
        read.assert_not_called()
        verify.assert_not_called()
        assert client.post(decision, headers=operator, json=payload).status_code == 200
        result = wait_for(lambda: client.get(f'/v1/tasks/{task_id}', headers=agent).json(),
                          lambda row: row.get('status') in {'FAILED', 'COMPLETED'})
        assert result['status'] == 'COMPLETED'
        assert result['step_results'][0]['output'] == (
            '{"unit":"pse-test.service","state":"inactive"}'
        )
        assert client.post(decision, headers=operator, json=payload).status_code == 409
    read.assert_called_once()
    verify.assert_called_once()
    with TaskStore(path, read_only=True)._connect() as con:
        row, = con.execute('SELECT approval_id, consumed_at FROM approval_bindings').fetchall()
    assert row['approval_id'] == approval['approval_id'] and row['consumed_at'] is not None


def test_systemd_profile_requires_split_tokens_before_opening_database(tmp_path):
    path = tmp_path / 'must-not-exist.db'
    cfg = replace(Settings.from_env(), database_path=path, tool_profile='user-systemd-test',
                  agent_api_token='fixture-agent', approver_api_token='')
    with pytest.raises(RuntimeError, match='separate approver token'):
        create_app(cfg)
    assert not path.exists()
    assert [entry['name'] for entry in typed_tools.build_runtime_registry(cfg).descriptions()] == [
        SERVICE_STATUS_ID,
    ]


@pytest.mark.parametrize('case', ['host', 'missing', 'mismatch', 'existing', 'symlink', 'sidecar'])
def test_systemd_profile_refuses_unsafe_startup(tmp_path, monkeypatch, case):
    path = tmp_path / 'test.db'
    cfg = replace(
        Settings.from_env(), database_path=path, tool_profile='user-systemd-test',
        api_host='0.0.0.0' if case == 'host' else '127.0.0.1',
        agent_api_token='fixture-agent', approver_api_token='fixture-operator',
        systemd_test_db_path={
            'missing': None, 'mismatch': tmp_path / 'other.db',
        }.get(case, path),
    )
    if case == 'existing':
        path.write_bytes(b'existing data')
    elif case == 'symlink':
        path.symlink_to(tmp_path / 'absent.db')
    elif case == 'sidecar':
        path.with_suffix('.db-wal').touch()
    guard = Mock(side_effect=AssertionError('Must refuse before acquiring executor lock'))
    monkeypatch.setattr('problem_solving_engine.api.execution_guard', guard)
    with pytest.raises(RuntimeError, match='loopback|new absolute test database'):
        create_app(cfg)
    guard.assert_not_called()
    if case == 'existing':
        assert path.read_bytes() == b'existing data'
    else:
        assert not path.exists()


def test_systemd_timeout_reaps_direct_process(tmp_path, monkeypatch):
    pid_file = tmp_path / 'child.pid'
    run = subprocess.run

    def slow_query(_argv, **kwargs):
        return run([sys.executable, '-c',
                    'import os, pathlib, sys, time; '
                    'pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)',
                    str(pid_file)], **{**kwargs, 'timeout': 1.0})

    runner = Mock(side_effect=slow_query)
    monkeypatch.setattr(service_status_systemd.subprocess, 'run', runner)
    store = TaskStore(tmp_path / 'timeout.db')
    registry = service_status_systemd.build_user_systemd_test_registry(
        capabilities=frozenset({SERVICE_STATUS_CAPABILITY}),
    )
    model = fixture_model({'alias': 'test-service'}, SERVICE_STATUS_ID)
    task = ProblemSolvingEngine(
        Settings.from_env(), model, store, registry,
        approval_broker=binding_broker(store, monkeypatch, Mock(return_value=True)),
    ).run(TaskInput(problem='Read fixture service status'))
    saved = TaskStore(store.path, read_only=True).get(task.task_id)
    assert saved is not None and saved.status == TaskStatus.FAILED
    step, = saved.step_results
    assert step.status == 'FAILED' and step.error == 'TypedToolError: TIMEOUT'
    assert not step.output and not step.evidence
    runner.assert_called_once()
    assert 'show' in runner.call_args.args[0]
    assert 0 < runner.call_args.kwargs['timeout'] <= 5
    assert model.complete_json.call_count == 2
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_parallel_preparation_keeps_arguments_separate():
    barrier = Barrier(2)

    def transport(request, _deadline):
        barrier.wait(timeout=2)
        return ('192.0.2.1',) if request.record_type == 'A' else ('2001:db8::1',)

    registry = build_fixture_registry(transport, capabilities=frozenset({'fixture.dns.read'}))
    prepare = registry.get(ID).prepare
    assert prepare is not None
    first = prepare({'name': 'health.example.test', 'record_type': 'A'})
    second = prepare({'name': 'health.example.test', 'record_type': 'AAAA'})
    with ThreadPoolExecutor(2) as pool:
        a, aaaa = pool.submit(first.execute), pool.submit(second.execute)
        assert '192.0.2.1' in a.result()
        assert '2001:db8::1' in aaaa.result()


def _contender(path, ready, blocked, events):
    def approve(_task_id, _prompt):
        events.put('approval')
        return True

    def transport(_request, _deadline):
        events.put('transport')
        return ('192.0.2.1',)

    ready.wait(timeout=15)
    acquired = False
    try:
        with execution_guard(path):
            acquired = True
            # Keep the lock until the other process has attempted acquisition.
            assert blocked.wait(timeout=15)
            registry = build_fixture_registry(
                transport, capabilities=frozenset({'fixture.dns.read'}),
            )
            settings = replace(Settings.from_env(), require_approval=False)
            model = fixture_model({'name': 'health.example.test', 'record_type': 'A'})
            engine = ProblemSolvingEngine(settings, model, TaskStore(path), registry, approve)
            task = engine.run(TaskInput(problem='Fixture'), task_id='shared', queued=True)
            assert task.status == TaskStatus.COMPLETED
            events.put('completed')
    except RuntimeError as exc:
        if acquired or str(exc) != 'Another PSE executor owns this database.':
            raise
        events.put('blocked')
        blocked.set()


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux execution lock')
def test_two_processes_execute_shared_fixture_once(tmp_path, monkeypatch):
    monkeypatch.setenv('PYTHON_DOTENV_DISABLED', '1')
    path = tmp_path / 'shared.db'
    TaskStore(path).receive(TaskRecord(task_id='shared', task_input=TaskInput(problem='Fixture')))
    context = multiprocessing.get_context('spawn')
    ready, blocked, events = context.Barrier(2), context.Event(), context.Queue()
    workers = [context.Process(target=_contender, args=(path, ready, blocked, events))
               for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)
            assert worker.exitcode == 0
        # Both children have exited and flushed their queue writers.
        from queue import Empty

        assert sorted(events.get(timeout=2) for _ in range(4)) == [
            'approval', 'blocked', 'completed', 'transport',
        ]
        with pytest.raises(Empty):
            events.get_nowait()
        saved = TaskStore(path).get('shared')
        assert saved is not None and saved.status == TaskStatus.COMPLETED
        assert len(saved.step_results) == 1
        assert saved.step_results[0].evidence == [
            'Matched expected fixture',
            'Engine confirmed required approval before execution.',
        ]
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join(timeout=5)
        events.close()
