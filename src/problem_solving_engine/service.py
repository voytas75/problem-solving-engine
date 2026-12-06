from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

from .approval import ApprovalBroker
from .config import Settings
from .engine import ProblemSolvingEngine, TaskPersistenceError
from .llm import LiteLLMClient
from .models import TaskInput, TaskRecord, TaskStatus
from .store import TaskStore
from .tools import build_default_registry

logger = logging.getLogger(__name__)


class AgentTaskService:
    """Operational facade used by REST API and agent-facing adapters."""

    def __init__(self, settings: Settings, store: TaskStore):
        self.settings = settings
        self.store = store
        self.approvals = ApprovalBroker(store, settings.approval_timeout_seconds)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pse-task")
        self._persistence_failures: dict[str, bool] = {}
        self._failure_lock = Lock()
        try:
            self._recover_after_restart()
        except BaseException:
            self.shutdown()
            raise

    def _recover_after_restart(self) -> None:
        # Only RECEIVED tasks are safe to replay automatically. Other states may
        # have performed side effects; fail closed and require operator inspection.
        received: list[TaskRecord] = []
        for task in self.store.list_recoverable_tasks():
            if task.status == TaskStatus.RECEIVED:
                received.append(task)
            elif task.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.ESCALATED}:
                task.status = TaskStatus.FAILED
                task.error = (
                    "Service restarted during execution. Automatic replay was blocked "
                    "because prior side effects cannot be ruled out. Inspect before resubmitting."
                )
                task.final_report = task.error
                self.store.save_interrupted_task(
                    task, "Approval invalidated because the service restarted."
                )
        for task in received:
            self._enqueue(task.task_input, task.task_id, task.source_agent)

    def submit(
        self, task_input: TaskInput, task_id: str, source_agent: str = "unspecified"
    ) -> None:
        self.store.receive(TaskRecord(
            task_id=task_id, task_input=task_input, source_agent=source_agent,
            status=TaskStatus.RECEIVED,
        ))
        self._enqueue(task_input, task_id, source_agent)

    def _enqueue(self, task_input: TaskInput, task_id: str, source_agent: str) -> None:
        future = self.executor.submit(self._run, task_input, task_id, source_agent)
        future.add_done_callback(lambda done: self._observe(task_id, done))

    def _observe(self, task_id: str, future: Future[None]) -> None:
        if future.cancelled():
            return
        error = future.exception()
        if isinstance(error, TaskPersistenceError):
            with self._failure_lock:
                self._persistence_failures[task_id] = bool(error.execution_errors)
            logger.error("Terminal write unconfirmed for task %s", task_id)
        elif error is not None:
            logger.error("Task worker failed for %s (%s)", task_id, type(error).__name__)

    def persistence_failure(self, task_id: str) -> bool | None:
        with self._failure_lock:
            return self._persistence_failures.get(task_id)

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
                    read_directory=self.settings.read_directory,
                ),
                approval_callback=self.approvals.request,
            )
            engine.run(task_input, task_id=task_id, source_agent=source_agent, queued=True)
        finally:
            llm.close()

    def get_task(self, task_id: str) -> TaskRecord | None:
        return self.store.get(task_id)

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=False)
