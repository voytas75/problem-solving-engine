from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TaskStatus(StrEnum):
    RECEIVED = "RECEIVED"
    ANALYZING = "ANALYZING"
    NEEDS_INPUT = "NEEDS_INPUT"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    problem: str = Field(min_length=5, max_length=12000)
    objective: str = Field(default="", max_length=4000)
    environment: str = Field(default="unspecified", max_length=500)
    constraints: list[str] = Field(default_factory=list)
    available_data: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)


class Analysis(BaseModel):
    category: str
    difficulty: str
    impact: str
    uncertainty: str
    facts: list[str]
    hypotheses: list[str]
    missing_information: list[str]
    risks: list[str]
    recommendation: str


class ToolCall(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    purpose: str
    expected_result: str
    requires_approval: bool = True


class PlanStep(BaseModel):
    step_id: str
    description: str
    tool_call: ToolCall | None = None
    success_condition: str
    failure_condition: str
    risk: str = "low"


class Plan(BaseModel):
    summary: str
    steps: list[PlanStep]
    validation_strategy: list[str]
    rollback_or_containment: str
    requires_human_input: bool = False
    questions: list[str] = Field(default_factory=list)


class StepResult(BaseModel):
    step_id: str
    tool_name: str | None = None
    status: str
    output: str = ""
    error: str = ""
    evidence: list[str] = Field(default_factory=list)


class Validation(BaseModel):
    passed: bool
    confidence: str
    verified_criteria: list[str]
    unverified_criteria: list[str]
    defects: list[str]
    rationale: str


class TaskRecord(BaseModel):
    task_id: str
    source_agent: str = "unspecified"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    status: TaskStatus = TaskStatus.RECEIVED
    iteration: int = 0
    task_input: TaskInput
    analysis: Analysis | None = None
    plan: Plan | None = None
    step_results: list[StepResult] = Field(default_factory=list)
    validation: Validation | None = None
    final_report: str = ""
    error: str = ""


class AgentTaskRequest(BaseModel):
    task: TaskInput
    source_agent: str = Field(default="unspecified", max_length=128)


class ApprovalDecision(BaseModel):
    approved: bool
    decided_by: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="", max_length=2000)
