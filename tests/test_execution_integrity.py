import json
import subprocess
import sys
from dataclasses import replace
from unittest.mock import Mock

import pytest

from problem_solving_engine.config import Settings
from problem_solving_engine.engine import ProblemSolvingEngine
from problem_solving_engine.llm import LiteLLMClient
from problem_solving_engine.models import Analysis, Plan, TaskInput, TaskStatus, Validation
from problem_solving_engine.store import TaskStore
from problem_solving_engine.tools import ToolExecutionResult, ToolSpec, build_default_registry


@pytest.mark.parametrize('code', [0, 1, 17])
def test_local_process_result(tmp_path, code):
    run = build_default_registry((sys.executable,), tmp_path).get('run_process').handler
    script = f'import sys; print("out"); print("err", file=sys.stderr); sys.exit({code})'
    result = run({
        'executable': sys.executable,
        'arguments': ['-c', script],
    })
    assert isinstance(result, ToolExecutionResult)
    assert result.success is (code == 0)
    assert result.exit_code == code
    assert result.stdout == 'out\n'
    assert result.stderr == 'err\n'
    assert not result.timeout and not result.execution_error


@pytest.mark.parametrize('failure', ['timeout', 'launch'])
def test_process_exception(tmp_path, monkeypatch, failure):
    error = (
        subprocess.TimeoutExpired(['python'], 120, output=b'partial', stderr=b'diagnostic')
        if failure == 'timeout' else FileNotFoundError('no executable')
    )
    monkeypatch.setattr(subprocess, 'run', Mock(side_effect=error))
    run = build_default_registry(('python',), tmp_path).get('run_process').handler
    result = run({'executable': 'python'})
    assert isinstance(result, ToolExecutionResult)
    assert not result.success and result.exit_code is None
    assert result.timeout is (failure == 'timeout')
    assert result.execution_error
    if result.timeout:
        assert (result.stdout, result.stderr) == ('partial', 'diagnostic')


@pytest.mark.parametrize('outcome', [0, 1, 17, 'timeout', 'launch', 'denied'])
def test_positive_model_cannot_override_execution(tmp_path, monkeypatch, outcome):
    (tmp_path / 'sample.txt').write_text('ok', encoding='utf-8')
    settings = replace(Settings.from_env(), escalation_model='azure/test-escalation')
    llm = Mock(spec=LiteLLMClient)
    llm.complete_json.side_effect = [
        Analysis(category='', difficulty='', impact='', uncertainty='', facts=[], hypotheses=[],
                 missing_information=[], risks=[], recommendation=''),
        Plan.model_validate({
            'summary': '', 'validation_strategy': [], 'rollback_or_containment': '',
            'steps': [
                {'step_id': 'read', 'description': '', 'success_condition': '',
                 'failure_condition': '', 'tool_call': {
                     'tool_name': 'read_text_file', 'arguments': {'path': 'sample.txt'},
                     'purpose': '', 'expected_result': '', 'requires_approval': False}},
                {'step_id': 'process', 'description': '', 'success_condition': '',
                 'failure_condition': '', 'tool_call': {
                     'tool_name': 'run_process', 'arguments': {'executable': 'python'},
                     'purpose': '', 'expected_result': '', 'requires_approval': False}},
                {'step_id': 'later', 'description': '', 'success_condition': '',
                 'failure_condition': '', 'tool_call': {
                     'tool_name': 'later_tool', 'purpose': '', 'expected_result': ''}},
            ],
        }),
        Validation(passed=True, confidence='high', verified_criteria=[], unverified_criteria=[],
                   defects=[], rationale='positive model review'),
    ]
    process = Mock(return_value=subprocess.CompletedProcess(['python'], outcome, 'out', 'err'))
    if outcome == 'timeout':
        process.side_effect = subprocess.TimeoutExpired(['python'], 120)
    elif outcome == 'launch':
        process.side_effect = FileNotFoundError('no executable')
    monkeypatch.setattr(subprocess, 'run', process)
    store = TaskStore(tmp_path / 'tasks.db')
    registry = build_default_registry(('python',), tmp_path, read_directory=tmp_path)
    later = Mock(return_value='later result')
    registry.register(ToolSpec('later_tool', 'Test-only later step', later))
    approval = Mock(
        side_effect=lambda _, prompt: outcome != 'denied' or 'run_process' not in prompt,
    )
    engine = ProblemSolvingEngine(settings, llm, store, registry, approval_callback=approval)
    task = engine.run(TaskInput(problem='Test execution integrity'))
    expected = TaskStatus.COMPLETED if outcome == 0 else TaskStatus.FAILED
    assert task.status == expected
    persisted = store.get(task.task_id)
    assert persisted is not None and persisted.status == expected
    assert persisted.step_results[0].status == 'SUCCEEDED'
    assert persisted.step_results[0].output == 'ok'
    if outcome == 0:
        validation_input = json.loads(llm.complete_json.call_args.args[1])
        result = validation_input['execution_results'][1]
        assert result['step_id'] == 'process'
        assert 'Engine confirmed required approval before execution.' in result['evidence']
        later.assert_called_once_with({})
        assert persisted.step_results[2].status == 'SUCCEEDED'
        assert task.validation is not None and task.validation.passed
        assert llm.complete_json.call_count == 3
        assert any('later_tool' in call.args[1] for call in approval.call_args_list)
    else:
        later.assert_not_called()
        if outcome == 'denied':
            assert not persisted.step_results[1].evidence
        assert len(persisted.step_results) == 2
        assert all('later_tool' not in call.args[1] for call in approval.call_args_list)
        assert any('run_process' in call.args[1] for call in approval.call_args_list)
        assert persisted.validation is None
        assert llm.complete_json.call_count == 2  # Positive review stub is never consumed.
    step = persisted.step_results[1]
    assert set(step.model_dump()) == {
        'step_id', 'tool_name', 'status', 'output', 'error', 'evidence',
    }
    if outcome == 'denied':
        assert step.status == 'REJECTED'
        process.assert_not_called()
    else:
        assert step.status == ('SUCCEEDED' if outcome == 0 else 'FAILED')
        assert bool(step.error) is (outcome != 0)
        if step.error:
            assert step.error in persisted.final_report
        if isinstance(outcome, int):
            assert step.output == f'exit_code={outcome}\nout\nerr'
