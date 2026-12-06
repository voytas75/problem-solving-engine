import multiprocessing
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import Mock

import pytest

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
from problem_solving_engine.store import TaskStore
from problem_solving_engine.typed_tools import ID, build_fixture_registry


def fixture_model(arguments):
    llm = Mock()
    llm.complete_json.side_effect = [
        Analysis(category='', difficulty='', impact='', uncertainty='', facts=[], hypotheses=[],
                 missing_information=[], risks=[], recommendation=''),
        Plan.model_validate({'summary': '', 'validation_strategy': [],
                             'rollback_or_containment': '', 'steps': [{
                                 'step_id': 'fixture', 'description': '', 'success_condition': '',
                                 'failure_condition': '', 'tool_call': {
                                     'tool_name': ID, 'arguments': arguments, 'purpose': '',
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
