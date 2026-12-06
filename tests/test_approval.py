from pathlib import Path

from problem_solving_engine.store import TaskStore


def test_approval_decision_is_one_time(tmp_path: Path) -> None:
    store = TaskStore(tmp_path / "engine.db")
    store.create_approval("approval-1", "task-1", "Run diagnostic command")
    pending = store.get_approval("approval-1")
    assert pending is not None
    assert pending["status"] == "PENDING"
    assert store.decide_approval("approval-1", True, "operator", "Approved for test")
    approved = store.get_approval("approval-1")
    assert approved is not None
    assert approved["status"] == "APPROVED"
    assert not store.decide_approval("approval-1", False, "other")
