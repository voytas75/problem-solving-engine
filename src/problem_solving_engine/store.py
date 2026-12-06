from __future__ import annotations

import sqlite3
from datetime import UTC
from hashlib import sha256
from pathlib import Path
from time import time
from typing import Any

from .models import TaskRecord, TaskStatus, utc_now


class TaskStore:
    def __init__(self, path: Path, *, read_only: bool = False):
        self.path = path
        self.read_only = read_only
        if read_only:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    status TEXT NOT NULL,
                    decision_by TEXT,
                    decision_reason TEXT,
                    created_at TEXT NOT NULL,
                    decided_at TEXT
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS approval_bindings (
                    approval_id TEXT PRIMARY KEY REFERENCES approvals(approval_id),
                    attempt_id TEXT NOT NULL UNIQUE,
                    format_version INTEGER NOT NULL CHECK (format_version = 1),
                    snapshot BLOB NOT NULL,
                    digest TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    consumed_at REAL
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        con = (sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
               if self.read_only else sqlite3.connect(self.path))
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def save(self, task: TaskRecord) -> None:
        with self._connect() as con:
            self._write_task(con, task)

    def receive(self, task: TaskRecord) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO tasks(task_id,status,created_at,updated_at,payload) VALUES(?,?,?,?,?)",
                (task.task_id, task.status.value, task.created_at.isoformat(),
                 task.updated_at.isoformat(), task.model_dump_json()),
            )

    def claim(self, task_id: str) -> TaskRecord | None:
        task = self.get(task_id)
        if task is None or task.status != TaskStatus.RECEIVED:
            return None
        task.status = TaskStatus.ANALYZING
        task.iteration = 1
        task.updated_at = utc_now()
        with self._connect() as con:
            changed = con.execute(
                "UPDATE tasks SET status=?, updated_at=?, payload=? WHERE task_id=? AND status=?",
                (task.status.value, task.updated_at.isoformat(), task.model_dump_json(),
                 task_id, TaskStatus.RECEIVED.value),
            ).rowcount
        return task if changed == 1 else None

    def save_interrupted_task(self, task: TaskRecord, reason: str) -> None:
        with self._connect() as con:
            self._reject_pending_approvals(con, task.task_id, reason)
            self._write_task(con, task)

    @staticmethod
    def _write_task(con: sqlite3.Connection, task: TaskRecord) -> None:
        task.updated_at = utc_now()
        payload = task.model_dump_json()
        con.execute("""
            INSERT INTO tasks(task_id,status,created_at,updated_at,payload)
            VALUES(?,?,?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET
                status=excluded.status,
                updated_at=excluded.updated_at,
                payload=excluded.payload
        """, (
            task.task_id, task.status.value, task.created_at.isoformat(),
            task.updated_at.isoformat(), payload
        ))

    def get(self, task_id: str) -> TaskRecord | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT payload FROM tasks WHERE task_id=?", (task_id,)
            ).fetchone()
        return TaskRecord.model_validate_json(row["payload"]) if row else None

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT task_id,status,created_at,updated_at FROM tasks "
                "ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_recoverable_tasks(self) -> list[TaskRecord]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT payload FROM tasks WHERE status NOT IN (?, ?, ?) "
                "ORDER BY created_at DESC, task_id",
                ("COMPLETED", "FAILED", "ESCALATED"),
            ).fetchall()
        return [TaskRecord.model_validate_json(row["payload"]) for row in rows]

    def create_approval(self, approval_id: str, task_id: str, prompt: str) -> None:
        from datetime import datetime
        now = datetime.now(UTC).isoformat()
        with self._connect() as con:
            con.execute(
                "INSERT INTO approvals(approval_id,task_id,prompt,status,created_at)"
                " VALUES(?,?,?,?,?)",
                (approval_id, task_id, prompt, "PENDING", now),
            )

    def decide_approval(
        self, approval_id: str, approved: bool, decided_by: str, reason: str = ""
    ) -> bool:
        from datetime import datetime
        with self._connect() as con:
            con.execute("BEGIN IMMEDIATE")
            cur = con.execute(
                "UPDATE approvals SET status=?, decision_by=?, decision_reason=?, decided_at=? "
                "WHERE approval_id=? AND status='PENDING' AND (? = 0 OR NOT EXISTS ("
                "SELECT 1 FROM approval_bindings b WHERE b.approval_id=approvals.approval_id "
                "AND b.expires_at <= ?))",
                ("APPROVED" if approved else "REJECTED", decided_by, reason,
                 datetime.now(UTC).isoformat(), approval_id, approved, time()),
            )
            return cur.rowcount == 1

    def create_bound_approval(
        self, approval_id: str, task_id: str, prompt: str, *,
        attempt_id: str, snapshot: bytes, expires_at: float,
    ) -> None:
        """Persist the approval and caller-canonicalized snapshot atomically."""
        digest = sha256(snapshot).hexdigest()
        with self._connect() as con:
            con.execute(
                "INSERT INTO approvals(approval_id,task_id,prompt,status,created_at) "
                "VALUES(?,?,?,'PENDING',?)",
                (approval_id, task_id, prompt, utc_now().isoformat()),
            )
            con.execute(
                "INSERT INTO approval_bindings "
                "(approval_id,attempt_id,format_version,snapshot,digest,expires_at) "
                "VALUES(?,?,1,?,?,?)",
                (approval_id, attempt_id, snapshot, digest, expires_at),
            )

    def consume_bound_approval(
        self, approval_id: str, task_id: str, *, attempt_id: str, snapshot: bytes,
    ) -> bool:
        """Return true only after committing a matching, fresh, one-time claim."""
        digest = sha256(snapshot).hexdigest()
        with self._connect() as con:
            con.execute("BEGIN IMMEDIATE")
            now = time()
            changed = con.execute(
                "UPDATE approval_bindings SET consumed_at=? "
                "WHERE approval_id=? AND attempt_id=? AND snapshot=? AND digest=? "
                "AND format_version=1 AND consumed_at IS NULL AND expires_at>? "
                "AND EXISTS (SELECT 1 FROM approvals a WHERE a.approval_id=? "
                "AND a.task_id=? AND a.status='APPROVED')",
                (now, approval_id, attempt_id, snapshot, digest, now, approval_id, task_id),
            ).rowcount
        return changed == 1

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_approvals(self, status: str = "PENDING", limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM approvals WHERE status=? ORDER BY created_at ASC LIMIT ?",
                (status.upper(), limit),
            ).fetchall()
        return [dict(row) for row in rows]


    def reject_pending_approvals_for_task(self, task_id: str, reason: str) -> int:
        with self._connect() as con:
            return self._reject_pending_approvals(con, task_id, reason)

    @staticmethod
    def _reject_pending_approvals(con: sqlite3.Connection, task_id: str, reason: str) -> int:
        cur = con.execute(
            "UPDATE approvals SET status='REJECTED', decision_by='system:recovery', "
            "decision_reason=?, decided_at=? WHERE task_id=? AND status='PENDING'",
            (reason, utc_now().isoformat(), task_id),
        )
        return cur.rowcount
