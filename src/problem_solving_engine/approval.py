from __future__ import annotations

import time
import uuid

from .store import TaskStore


class ApprovalBroker:
    """Durable approval inbox; execution workers wait for an external decision."""

    def __init__(self, store: TaskStore, timeout_seconds: int = 900, poll_seconds: float = 1.0):
        self.store = store
        self.timeout_seconds = timeout_seconds
        self.poll_seconds = poll_seconds

    def request(self, task_id: str, prompt: str) -> bool:
        approval_id = str(uuid.uuid4())
        self.store.create_approval(approval_id, task_id, prompt)
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            record = self.store.get_approval(approval_id)
            if record is None:
                return False
            if record["status"] == "APPROVED":
                return True
            if record["status"] == "REJECTED":
                return False
            time.sleep(self.poll_seconds)
        self.store.decide_approval(
            approval_id, False, "system:timeout", "Approval timed out; fail closed."
        )
        return False
