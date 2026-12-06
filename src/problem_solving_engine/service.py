from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .approval import ApprovalBroker
from .config import Settings
from .engine import ProblemSolvingEngine
from .llm import LiteLLMClient
from .models import TaskInput, TaskRecord, TaskStatus, utc_now
from .store import TaskStore
from .tools import build_default_registry


class AgentTaskService:
    """Operational facade used by REST API and agent-facing adapters."""

    def __init__(self, settings: Settings, store: TaskStore):
        self.settings = settings
        self.store = store
        self.approvals = ApprovalBroker(store, settings.approval_timeout_seconds)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pse-task")
        self._recover_after_restart()

    def _recover_after_restart(self) -> None:
        # Only RECEIVED tasks are safe to replay automatically. Other states may
        # have performed side effects; fail closed and require operator inspection.
        for item in self.store.list(limit=500):
            task = self.store.get(item["task_id"])
            if task is None:
                continue
            if task.status == TaskStatus.RECEIVED:
                self.executor.submit(self._run, task.task_input, task.task_id, task.source_agent)
            elif task.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.ESCALATED}:
                self.store.reject_pending_approvals_for_task(
                    task.task_id, "Approval invalidated because the service restarted."
                )
                task.status = TaskStatus.FAILED
                task.error = (
                    "Service restarted during execution. Automatic replay was blocked "
                    "because prior side effects cannot be ruled out. Inspect before resubmitting."
                )
                task.final_report = task.error
                self.store.save(task)

    def submit(self, task_input: TaskInput, task_id: str, source_agent: str = "unspecified") -> None:
        self.store.save(TaskRecord(
            task_id=task_id, task_input=task_input, source_agent=source_agent,
            status=TaskStatus.RECEIVED,
        ))
        self.executor.submit(self._run, task_input, task_id, source_agent)

    def _run(self, task_input: TaskInput, task_id: str, source_agent: str) -> None:
        llm = LiteLLMClient(self.settings)
        try:
            engine = ProblemSolvingEngine(
                settings=self.settings,
                llm=llm,
                store=self.store,
                tools=build_default_registry(
                    self.settings.allowed_executables,
                    self.settings.working_directory,
                ),
                approval_callback=self.approvals.request,
            )
            engine.run(task_input, task_id=task_id, source_agent=source_agent)
        finally:
            llm.close()

    def get_task(self, task_id: str) -> TaskRecord | None:
        return self.store.get(task_id)

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=False)
