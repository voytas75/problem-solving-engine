from __future__ import annotations

import hmac
import os
import uuid
import warnings
from contextlib import ExitStack, asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel

from .config import Settings
from .execution_guard import execution_guard
from .models import AgentTaskRequest, ApprovalDecision, TaskStatus
from .service import AgentTaskService
from .store import TaskStore


class TaskAccepted(BaseModel):
    task_id: str
    status: str
    status_url: str


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    if not cfg.agent_api_token:
        raise RuntimeError("PSE_AGENT_API_TOKEN must be configured before starting the agent API.")
    if cfg.approver_api_token and cfg.approver_api_token == cfg.agent_api_token:
        raise RuntimeError("Agent and approver tokens must differ.")
    systemd_test = cfg.tool_profile == "user-systemd-test"
    if systemd_test:
        if not cfg.approver_api_token:
            raise RuntimeError("The user-systemd-test profile requires a separate approver token.")
        if cfg.api_host not in {"127.0.0.1", "::1"}:
            raise RuntimeError("The user-systemd-test profile requires a loopback API host.")
        test_db = cfg.systemd_test_db_path
        if (test_db is None or not test_db.is_absolute() or test_db != cfg.database_path
                or test_db != test_db.resolve() or not test_db.parent.is_dir()
                or any(os.path.lexists(f"{test_db}{suffix}")
                       for suffix in ("", "-wal", "-shm", "-journal"))):
            raise RuntimeError("Specify a new absolute test database matching PSE_DB_PATH.")
    if not cfg.approver_api_token:
        warnings.warn("Shared API token mode: approvals are not independent.", stacklevel=2)
    with ExitStack() as startup:
        path = startup.enter_context(execution_guard(cfg.database_path))
        if systemd_test:
            # Reserve the new file atomically under the executor lock before opening SQLite.
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        store = TaskStore(path)
        service = AgentTaskService(cfg, store)
        ownership = startup.pop_all()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal started
        if started:
            raise RuntimeError("Create a new PSE API application for each startup.")
        started = True
        with ownership:
            try:
                yield
            finally:
                service.shutdown()

    started = False
    app = FastAPI(
        title="Problem Solving Engine Agent API",
        version="1.2.0",
        description="Authenticated operational interface for upstream agents.",
        lifespan=lifespan,
    )
    app.state.service = service

    def authenticate(authorization: Annotated[str | None, Header()] = None) -> str:
        presented = (authorization or "").encode()
        agent = hmac.compare_digest(presented, f"Bearer {cfg.agent_api_token}".encode())
        operator = hmac.compare_digest(presented, f"Bearer {cfg.approver_api_token}".encode())
        if not agent and not (cfg.approver_api_token and operator):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing bearer token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        return "agent" if agent else "operator"

    def task_role(role: str = Depends(authenticate)) -> None:
        if role != "agent":
            raise HTTPException(status_code=403, detail="Agent token required.")

    def approval_role(role: str = Depends(authenticate)) -> None:
        if cfg.approver_api_token and role != "operator":
            raise HTTPException(status_code=403, detail="Approver token required.")

    auth = [Depends(task_role)]
    approval_auth = [Depends(approval_role)]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "problem-solving-engine"}

    @app.post("/v1/tasks", response_model=TaskAccepted, status_code=202, dependencies=auth)
    def submit_task(request: AgentTaskRequest) -> TaskAccepted:
        task_id = str(uuid.uuid4())
        # A task record is created by the engine before the first model call. The API
        # returns the assigned ID immediately; execution is submitted to a worker.
        service.submit(request.task, task_id, request.source_agent)
        return TaskAccepted(
            task_id=task_id,
            status=TaskStatus.RECEIVED.value,
            status_url=f"/v1/tasks/{task_id}",
        )

    @app.get("/v1/tasks", dependencies=auth)
    def list_tasks(limit: int = 50) -> list[dict]:
        return store.list(max(1, min(limit, 200)))

    @app.get("/v1/tasks/{task_id}", dependencies=auth, responses={
        503: {"description": "The terminal SQLite write could not be confirmed."},
    })
    def get_task(task_id: str) -> dict:
        execution_failed = service.persistence_failure(task_id)
        if execution_failed is not None:
            raise HTTPException(status_code=503, detail={
                "code": "TASK_PERSISTENCE_UNCONFIRMED",
                "task_id": task_id,
                "execution_failed": execution_failed,
            })
        task = service.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        return task.model_dump(mode="json")

    @app.get("/v1/approvals", dependencies=approval_auth)
    def list_approvals(state: str = "PENDING", limit: int = 100) -> list[dict]:
        if state.upper() not in {"PENDING", "APPROVED", "REJECTED"}:
            raise HTTPException(status_code=400, detail="Unsupported approval state.")
        return store.list_approvals(state, max(1, min(limit, 200)))

    @app.post("/v1/approvals/{approval_id}/decision", dependencies=approval_auth)
    def decide_approval(approval_id: str, decision: ApprovalDecision) -> dict[str, str]:
        existing = store.get_approval(approval_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        updated = store.decide_approval(
            approval_id, decision.approved, decision.decided_by, decision.reason
        )
        if not updated:
            raise HTTPException(status_code=409, detail="Approval has already been decided.")
        return {
            "approval_id": approval_id,
            "status": "APPROVED" if decision.approved else "REJECTED",
        }

    return app



def main() -> None:
    import uvicorn

    cfg = Settings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.api_host, port=cfg.api_port)


if __name__ == "__main__":
    main()
