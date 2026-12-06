from pathlib import Path

from problem_solving_engine.models import TaskInput, TaskRecord, TaskStatus
from problem_solving_engine.store import TaskStore


def test_task_round_trip(tmp_path: Path) -> None:
    store = TaskStore(tmp_path / "engine.db")
    task = TaskRecord(
        task_id="test-1",
        task_input=TaskInput(problem="Check service status"),
        status=TaskStatus.RECEIVED,
    )
    store.save(task)
    loaded = store.get("test-1")
    assert loaded is not None
    assert loaded.task_input.problem == "Check service status"
    assert loaded.status == TaskStatus.RECEIVED


def test_list_tasks(tmp_path: Path) -> None:
    store = TaskStore(tmp_path / "engine.db")
    store.save(TaskRecord(
        task_id="test-2",
        task_input=TaskInput(problem="Check DNS resolution"),
    ))
    assert store.list()[0]["task_id"] == "test-2"
