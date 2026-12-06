# PLAN.md — Current project state

## Current objective

Develop a reliable, Azure-backed Problem Solving Engine using LiteLLM as the provider abstraction, with a controlled
operational interface for Hermes/OpenClaw. Keep project-maintenance instructions
separate from runtime behavior.

## Baseline and reconciliation notes

- The first delivered source package was v1.0.
- A v1.1 package with an agent REST API, approval broker, service facade, agent CLI,
  and `agent_skill/SKILL.md` was subsequently generated.
- It is not yet verified that the user's Project workspace contains the v1.1 package
  or that its files match this generated archive.
- Git initialization/status in the user's Project workspace is not verified. Do not
  assume a repository exists or initialize one.
- Earlier LLM adapter defaults targeted a generic OpenAI-compatible endpoint. The current
  target is restricted to the user's two Microsoft-hosted backends via explicit LiteLLM
  provider routes; public OpenAI is not configured.

## Decisions currently recorded

- Provider abstraction: LiteLLM SDK; do not implement custom provider HTTP clients.
- Supported backends: Azure OpenAI (`azure/<deployment>`) and Microsoft Foundry (`azure_ai/<deployment>`).
- Both provider configurations can coexist; primary and escalation calls may select either route.
- API-key authentication is supported for both; optional Microsoft Entra ID uses provider-specific scopes.
- Deployment names are configurable; do not assume a model family name is the deployment name.
- No live provider calls during normal automated tests.
- Hermes/OpenClaw is an upstream client, not a required part of the engine runtime.
- `AGENTS.md`, `BOUNDS.md`, and `PLAN.md` govern coding-agent work; they are not runtime modules.

## Previous bounded work item

**LiteLLM provider abstraction for Azure OpenAI and Microsoft Foundry.**

Acceptance criteria:

1. No public OpenAI endpoint or `OPENAI_API_KEY` is required.
2. One LiteLLM interface supports both `azure/` and `azure_ai/` routes.
3. Azure OpenAI and Foundry endpoints/keys are configured independently.
4. Primary and escalation model routes can select either provider.
5. Tests mock LiteLLM and make no live provider calls.
6. `AGENTS.md`, `BOUNDS.md`, and `PLAN.md` are internally consistent.
7. README and agent skill explain both provider configurations.

## Verified results for v1.2.0 candidate (2026-12-06)

- Replaced the custom Azure OpenAI HTTP adapter with the LiteLLM SDK boundary.
- Added explicit `azure/<deployment>` and `azure_ai/<deployment>` provider routes.
- Added separate Azure OpenAI and Microsoft Foundry endpoint/key settings.
- Added mocked tests for both provider routes; no live provider calls were made.
- `PYTHONPATH=src python -m pytest -q`: **12 passed**.
- `python -m compileall -q src`: **passed**.
- `ruff check .`: **not run**; Ruff is not installed.
- `pyright src tests`: **not run**; Pyright is not installed.
- LiteLLM is not installed in the build environment; tests replace its SDK entry point with a mock. Dependency installation and live provider compatibility remain unverified.
- The actual user's Project workspace and Git state remain unverified; this package is a generated archive.

## Execution Result Integrity — verified local slice

- Baseline: local `master` at `f500e6b` (v1.2.0 import). The archive's historical
  workspace/Git uncertainty above does not describe the current checkout.
- Changed `src/problem_solving_engine/tools.py`, `src/problem_solving_engine/engine.py`,
  `tests/test_execution_integrity.py`, and this plan. The process adapter now returns
  a typed result; the engine preserves the public `StepResult` shape and SQLite schema.
  Approval, executable allow-list, and the process time limit are unchanged.
- Before the fix, exit codes 1 and 17 with a positive model review incorrectly
  produced `COMPLETED`. After the fix, both produce `FAILED` for the step and task,
  including SQLite readback. Code 0 can complete; timeout and launch failure cannot.
- Python 3.14: 27 tests passed (11 new cases). Codes 0/1/17 used actual local Python
  subprocesses at the tool boundary; timeout, launch failure, and model review were
  simulated. No live Azure requests, external operations, or commits.
- `git diff --check` passed. Ruff passed for the tool adapter and new tests;
  the repository-wide check still reports 19 pre-existing violations.
- Remaining limits: a zero exit code does not prove the intended real-world effect;
  the current loop may continue with subsequent steps after a failure; the process
  output cap applies to the persisted text, not to memory used during capture.
  Full dependency installation, Pyright, and live provider acceptance are outside this slice.

## LiteLLM Dependency Verification — verified offline

- Clean Python 3.14.9 environment: installed `.[dev]` from a copy of the working tree.
  Resolved `litellm==1.112.2` and `openai==3.65.0`. The installed SDK and PSE import.
- Both routes (`azure/probe`, `azure_ai/probe`) reached the mocked HTTP boundary using
  the real `litellm.completion()`. Eight probes passed: valid JSON, invalid JSON,
  schema mismatch and HTTP 401 for each route. Checked endpoint, dummy credential,
  messages, JSON response format, 5-second timeout and Azure OpenAI API version.
  PSE does not currently pass temperature or token limits explicitly.
- Test suite: 27 passed using the installed project. Runtime checks used a network
  namespace without external connectivity and a clean environment with dummy credentials.
  Live deployments and optional Entra authentication were not verified.
- Ruff 0.17.6: 19 violations. Pyright 1.1.414: 6 errors (optional Azure Identity missing,
  two SDK return-type diagnostics, and three test typing errors). Neither is a passing gate.
- Evidence: `~/.hermes/artifacts/pse-litellm-verification/pse-litellm.NDD7kV/`
  (`resolved.txt`, `probe.py`, `probe-output.txt`). No runtime changes or commits.

## Fail-fast Execution Policy — verified local slice

- Changed `src/problem_solving_engine/engine.py`, `tests/test_execution_integrity.py`
  and this plan. After the first execution failure, the engine saves `FAILED`, the
  earlier results, the failed step and its report in SQLite, then returns before
  later tools, approval requests, model validation or escalation. Approval rules,
  the executable allow-list and public/SQLite schemas are unchanged.
- RED: 4 regressions reproduced the unwanted third tool invocation (exit codes 1
  and 17, timeout, launch failure). GREEN: all 27 tests passed on Python 3.14.9,
  including Execution Result Integrity and SQLite readback. Ruff passed for the
  updated test file; `git diff --check` passed. No live provider calls or commits.
- Limits: no rollback or restart/resume. A failure does not reverse side effects
  already produced by an earlier or partially completed operation. Unexecuted steps
  remain in the plan without result rows; a failed SQLite write cannot guarantee
  terminal-state persistence.

## SQLite Persistence Failure Analysis — reproduced locally

- A failed step snapshot or a one-time terminal commit failure rolls back the
  attempted write. The engine catches the exception and its follow-up write(s)
  persist `FAILED`; the direct caller receives no exception. Fresh readback contains
  the completed step, and also the execution error in the one-time terminal case.
- Repeated terminal commit failure and pre-commit connection closure leave memory
  at `FAILED` but SQLite at `EXECUTING`, with only the last committed successful step.
  The fallback write exception escapes (`DatabaseError` / `ProgrammingError`).
- Two-write SQLite control: a `NOT NULL` violation on the second statement rolled
  back the whole transaction. Production step snapshots use separate transactions.
- API: POST returned `202 RECEIVED`; after the worker ended with a stored Future
  exception, GET returned `200 EXECUTING` without the failed step or persistence error.
- Six verified records and reproducible script: `~/.hermes/artifacts/pse-sqlite-failure/diagnosis/`
  (`results.jsonl`, `probe.py`). Temporary databases only; no production code/schema,
  approval policy, fail-fast behavior, existing databases or Git history changed.

## Next bounded work item (proposed, not approved)

**Explicit persistence error propagation and API visibility.** Distinguish a tool
failure from an unconfirmed terminal write; preserve both causes, observe the worker
Future, and expose a task-scoped persistence error without marking SQLite as `FAILED`
unless readback confirms it. Start with a direct-engine and API acceptance test for
one-time and repeated commit failures. No replay, new schema, or changes to approval.

## Deferred provider and recovery work

1. Configure provider profiles and run live smoke tests only after owner approval.
2. Review restart recovery/resume separately after provider abstraction acceptance.
