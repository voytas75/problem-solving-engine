from __future__ import annotations

import json
import uuid
from collections.abc import Callable

from pydantic import BaseModel, Field

from .approval import ApprovalBroker
from .config import Settings
from .llm import LiteLLMClient
from .models import Analysis, Plan, StepResult, TaskInput, TaskRecord, TaskStatus, Validation
from .prompts import ANALYSIS_SYSTEM, ESCALATION_SYSTEM, PLAN_SYSTEM, VALIDATION_SYSTEM
from .store import TaskStore
from .tools import ToolExecutionResult, ToolRegistry


class TaskClaimUnavailable(RuntimeError):
    """The task no longer has a claimable state."""


class TaskPersistenceError(RuntimeError):
    def __init__(self, task: TaskRecord, initial_error: Exception, write_error: Exception):
        super().__init__("Could not persist terminal task state")
        self.task_id = task.task_id
        self.execution_errors = tuple(step.error for step in task.step_results if step.error)
        self.initial_error = initial_error
        self.write_error = write_error


class ProblemSolvingEngine:
    def __init__(
        self,
        settings: Settings,
        llm: LiteLLMClient,
        store: TaskStore,
        tools: ToolRegistry,
        approval_callback: Callable[[str, str], bool] | None = None,
        *, approval_broker: ApprovalBroker | None = None,
    ):
        self.settings = settings
        self.llm = llm
        self.store = store
        self.tools = tools
        self.approval_callback = approval_callback or (lambda _task_id, _prompt: False)
        self.approval_broker = approval_broker

    def _save(self, task: TaskRecord, status: TaskStatus | None = None) -> None:
        if status:
            task.status = status
        self.store.save(task)

    def run(
        self, task_input: TaskInput, task_id: str | None = None,
        source_agent: str = "unspecified", *, queued: bool = False,
    ) -> TaskRecord:
        task = TaskRecord(
            task_id=task_id or str(uuid.uuid4()), task_input=task_input,
            source_agent=source_agent,
        )
        if not queued:
            self.store.receive(task)
        claimed = self.store.claim(task.task_id)
        if claimed is None:
            raise TaskClaimUnavailable(task.task_id)
        task = claimed

        try:
            task.analysis = self.llm.complete_json(
                ANALYSIS_SYSTEM,
                json.dumps(task_input.model_dump(), ensure_ascii=False),
                Analysis,
            )
            if task.analysis.missing_information:
                self._save(task, TaskStatus.NEEDS_INPUT)
                task.final_report = (
                    "Information required for analysis is missing:\n- "
                    + "\n- ".join(task.analysis.missing_information)
                )
                self.store.save(task)
                return task

            self._save(task, TaskStatus.PLANNING)
            planning_input = {
                "task": task_input.model_dump(),
                "analysis": task.analysis.model_dump(),
                "available_tools": self.tools.descriptions(),
            }
            task.plan = self.llm.complete_json(
                PLAN_SYSTEM,
                json.dumps(planning_input, ensure_ascii=False),
                Plan,
            )
            if not task.plan.steps:
                self._save(task, TaskStatus.FAILED)
                task.final_report = "The plan has no steps; the task cannot be marked complete."
                self.store.save(task)
                return task

            if task.plan.requires_human_input:
                self._save(task, TaskStatus.NEEDS_INPUT)
                task.final_report = "Human input or a decision is required:\n- " + "\n- ".join(
                    task.plan.questions
                )
                self.store.save(task)
                return task

            self._save(task, TaskStatus.EXECUTING)
            for step in task.plan.steps:
                if step.tool_call is None:
                    task.step_results.append(StepResult(
                        step_id=step.step_id, status="NEEDS_HUMAN",
                        output="The step has no tool call and requires manual action."
                    ))
                    self._save(task, TaskStatus.NEEDS_INPUT)
                    task.final_report = (
                        "Manual action required: "
                        + step.description
                        + "\\nSuccess condition: "
                        + step.success_condition
                    )
                    self.store.save(task)
                    return task

                call = step.tool_call
                try:
                    spec = self.tools.get(call.tool_name)
                    prepared = spec.prepare(call.arguments) if spec.prepare else None
                    bound = prepared is not None and prepared.bound_parameters is not None
                    approval_needed = (
                        bound or self.settings.require_approval or spec.requires_approval
                        or call.requires_approval or step.risk.lower() in {"high", "critical"}
                    )
                    if approval_needed:
                        self._save(task, TaskStatus.AWAITING_APPROVAL)
                        if prepared is not None and prepared.bound_parameters is not None:
                            attempt_id = str(uuid.uuid4())
                            snapshot = json.dumps({
                                "version": 1, "policy": "service-status-read:v1",
                                "task_id": task.task_id, "step_id": step.step_id,
                                "attempt_id": attempt_id, "tool": spec.name,
                                "parameters": dict(prepared.bound_parameters),
                            }, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
                            approved = self.approval_broker is not None and (
                                self.approval_broker.request_bound(
                                    task.task_id, snapshot.decode("ascii"), attempt_id, snapshot,
                                )
                            )
                        else:
                            approved = self.approval_callback(
                                task.task_id,
                                (f"Step: {step.step_id}\nTool: {spec.name}\n"
                                 f"Args: {prepared.approval_arguments}" if prepared else
                                 f"{step.description}\nTool: {spec.name}\nArgs: {call.arguments}")
                            )
                        if not approved:
                            task.step_results.append(StepResult(
                                step_id=step.step_id, tool_name=spec.name,
                                status="REJECTED", error="Approval denied or not provided."
                            ))
                            self._save(task, TaskStatus.FAILED)
                            task.final_report = "Stopped: the operation was not approved."
                            self.store.save(task)
                            return task
                    self._save(task, TaskStatus.EXECUTING)
                    result = prepared.execute() if prepared else spec.handler(call.arguments)
                    if isinstance(result, ToolExecutionResult):
                        succeeded = result.success
                        output = result.legacy_output()
                        error = "" if succeeded else (
                            result.execution_error or f"Process exit code: {result.exit_code}"
                        )
                    else:
                        succeeded, output, error = True, result, ""
                    evidence = [prepared.verified_evidence if prepared else
                                f"Tool output captured for {step.step_id}"]
                    if approval_needed:
                        evidence.append("Engine confirmed required approval before execution.")
                    task.step_results.append(StepResult(
                        step_id=step.step_id, tool_name=spec.name,
                        status="SUCCEEDED" if succeeded else "FAILED",
                        output=output, error=error, evidence=evidence,
                    ))
                except Exception as exc:  # tool boundary: record failure before stopping
                    task.step_results.append(StepResult(
                        step_id=step.step_id,
                        tool_name=call.tool_name,
                        status="FAILED",
                        error=f"{type(exc).__name__}: {exc}",
                    ))
                if task.step_results[-1].status == "FAILED":
                    task.status = TaskStatus.FAILED
                    task.final_report = self._build_report(task)
                    self.store.save(task)
                    return task
                self.store.save(task)

            self._save(task, TaskStatus.VALIDATING)
            validation_input = {
                "original_task": task_input.model_dump(),
                "analysis": task.analysis.model_dump(),
                "plan": task.plan.model_dump(),
                "execution_results": [r.model_dump() for r in task.step_results],
            }
            task.validation = self.llm.complete_json(
                VALIDATION_SYSTEM,
                json.dumps(validation_input, ensure_ascii=False),
                Validation,
            )
            execution_passed = len(task.step_results) == len(task.plan.steps) and all(
                r.status == "SUCCEEDED" for r in task.step_results
            )
            if not execution_passed:
                task.status = TaskStatus.FAILED
                task.final_report = self._build_report(task)
            elif task.validation.passed:
                self._save(task, TaskStatus.COMPLETED)
                task.final_report = self._build_report(task)
            else:
                self._handle_failed_validation(task)
            self.store.save(task)
            return task
        except Exception as exc:
            task.error = f"{type(exc).__name__}: {exc}"
            task.final_report = f"The task ended with a technical error: {task.error}"
            try:
                self._save(task, TaskStatus.FAILED)
            except Exception as write_error:
                raise TaskPersistenceError(task, exc, write_error) from write_error
            return task

    def _handle_failed_validation(self, task: TaskRecord) -> None:
        if self.settings.escalation_model:
            try:
                review = self.llm.complete_json(
                    ESCALATION_SYSTEM,
                    json.dumps({
                        "original_task": task.task_input.model_dump(),
                        "analysis": task.analysis.model_dump() if task.analysis else {},
                        "plan": task.plan.model_dump() if task.plan else {},
                        "execution_results": [r.model_dump() for r in task.step_results],
                        "validation": task.validation.model_dump() if task.validation else {},
                    }, ensure_ascii=False),
                    _Review,
                    model=self.settings.escalation_model,
                )
                task.final_report = "Escalation / independent review:\n" + review.review
                self._save(task, TaskStatus.ESCALATED)
                return
            except Exception as exc:
                task.error = f"Escalation failed: {exc}"
        self._save(task, TaskStatus.FAILED)
        task.final_report = self._build_report(task)

    @staticmethod
    def _build_report(task: TaskRecord) -> str:
        validation = task.validation
        lines = [
            f"Status: {task.status.value}",
            f"Task: {task.task_input.problem}",
            f"Iteration: {task.iteration}",
            "",
            "Step results:",
        ]
        lines.extend(
            f"- {r.step_id}: {r.status} — {r.error or r.output}"
            for r in task.step_results
        )
        if validation:
            lines += [
                "",
                f"Validation: {'PASS' if validation.passed else 'FAIL'}",
                f"Rationale: {validation.rationale}",
                "Verified: " + "; ".join(validation.verified_criteria),
                "Unverified: " + "; ".join(validation.unverified_criteria),
            ]
        return "\n".join(lines)


class _Review(BaseModel):
    review: str
    critical_issues: list[str] = Field(default_factory=list)
    recommended_next_step: str = ""
