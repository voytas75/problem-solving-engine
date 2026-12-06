# PLAN.md — Current project state

## Active checkpoint — v1.3 security handoff

- Audited `master` / `origin/master` at `93c5286e6a10e78c3b57c95be70f70ade5fd5e55`.
  GitHub Actions run `47706706391`: locked install, compileall, 66 pytest cases,
  Ruff and baseline Pyright passed on Python 3.13.18 and 3.14.9.
- Current references: [audit](docs/SECURITY_HARDENING_V1.3.md),
  [execution design](docs/CONTROLLED_TOOL_EXECUTION.md),
  [implementation order](docs/V1.3_IMPLEMENTATION_PLAN.md). These supersede
  older proposed ordering and CI status below, not the historical evidence.
- P0.1 implemented locally: `PSE_TOOL_PROFILE=controlled-fixture` selects the
  offline fixture-only registry for CLI and API workers; unset defaults to
  legacy. Invalid values are rejected. The fixture does not perform DNS queries.
- CLI integration proved one approved fixture invocation with SQLite readback,
  and refusal of `run_process` before approval, without legacy fallback. The
  Python 3.13.18/3.14.9 matrix passed 69 tests (14 warnings each), compileall,
  Ruff and baseline Pyright. No live calls; no production readiness claim.
- P0.2 local synthetic pilot: `service.status.local.v1` is available only via
  explicit registry construction with separate injected readers. A mismatch
  fails closed before model validation; matching observations are persisted
  with tool-specific evidence. Six cases cover agreement, disagreement, denial,
  missing capability, extra arguments and timeout. Both matrix versions passed
  75 tests (14 warnings each), compileall, Ruff and baseline Pyright.
- P0.3 local acceptance: explicitly injected user-systemd adapter read only
  `pse-test.service`; the engine with a stub model persisted `COMPLETED`,
  `inactive` and verifier evidence in 0.127 s. The unit was not started.
  The missing-unit engine test used a synthetic response and persisted `FAILED`
  with `UNIT_NOT_LOADED` without invoking verification. Both matrix versions
  passed 77 tests (14 warnings each), compileall, Ruff and baseline Pyright.
- P1.1 persistence implemented locally: additive `approval_bindings`, atomic
  creation and one-time consumption with expiry and exact snapshot checks.
  Historical copies made by the previous code preserved original rows; legacy
  approvals do not authorize bound operations. Concurrent claim and rollback
  tests passed. Both Python versions passed 80 tests, compileall, Ruff and
  baseline Pyright. The user database was not opened or migrated.
- P1.2: typed service dispatch requires broker approval and committed snapshot
  consumption. SQLite-backed tests reject a changed snapshot and a missing
  broker without adapter calls or legacy fallback. Both interpreters passed
  82 tests, compileall, Ruff and baseline Pyright. No runtime profile exposes
  the real adapter; no user database or live service was touched in this slice.
- P1.3: tested actual broker polling through the engine, with a separate SQLite
  connection writing operator decisions. A consumed approval enabled one read
  and verification; expiry and an injected consumption write failure produced
  zero adapter calls. Both interpreters passed 85 tests (14 warnings each),
  compileall, Ruff and baseline Pyright. No live service or user database used.
- P1.4: in-process REST test with split tokens and a synthetic registry: agent
  decision returned 403 without changing the pending record; operator decision
  returned 200, producing one verified read and a committed consumption record.
  Repeated decision returned 409. Both interpreters passed 86 tests, compileall,
  Ruff and baseline Pyright. No runtime or deployment settings changed.
- P1.5: opt-in in-process REST acceptance (`PSE_TEST_USER_SYSTEMD=1`) ran the
  real read-only adapter against the dedicated inactive user unit with a stub
  model and temporary SQLite. Agent 403, operator 200, one verified read,
  committed consumption and repeat 409 passed on both interpreters. Each
  matrix run passed 87 tests, compileall, Ruff and baseline Pyright. The unit
  remained inactive/static. The flag affects tests only, not runtime profiles.
- P1.6: a real sleeping direct child substituted for the fixed systemctl query
  timed out under a test-shortened deadline; its PID no longer existed after
  return. SQLite contained FAILED/TIMEOUT without evidence or output; no verifier
  or model validation ran. Both interpreters passed 87 tests with the live
  systemd test skipped, plus compileall, Ruff and baseline Pyright.
- P1.7: local opt-in `PSE_TOOL_PROFILE=user-systemd-test` exposes only the
  dedicated read-only service via REST with separate tokens; CLI run refuses it.
  Real REST acceptance used the runtime registry selector with temporary SQLite
  and no provider calls. Both interpreters passed 89 tests including systemd,
  compileall, Ruff and baseline Pyright. No deployment settings changed.
- Pre-publication review (code inspection): hold publication of the pilot as a
  safe runtime profile. `ps-api` accepts a non-loopback bind for the test
  profile, and enabling it does not require an isolated database. Recovery
  automatically enqueues existing RECEIVED tasks under the active profile.
  Next: approve a startup guard for the local test profile and document a
  dedicated database workflow; verify refusal before opening SQLite. No commit
  or push. This review did not change runtime or rerun tests.

- Startup guard qualified locally: the test profile requires loopback and a
  fresh explicitly declared database, reserved exclusively before SQLite opens.
  Six negative startup cases and real REST/systemd acceptance passed; both
  interpreters passed 95 tests, compileall, Ruff and baseline Pyright.
- Next: publication decision; no commit, push or deployment activation yet.

## Historical checkpoint — LiteLLM response typing and CI candidate

- Isolated `uv` baseline on Python 3.13.18 and 3.14.9: 62 tests passed per
  interpreter, Ruff reported 19 findings, and baseline Pyright reported 5 errors.
- Narrowed the synchronous non-streaming SDK response type without changing the
  provider request. Four tests exercise real SDK response objects with stubbed
  completion for both routes, covering JSON text and missing text.
- Both interpreters: 11 focused tests and 66 full-suite tests passed (14 warnings
  per full run); compileall and adapter Ruff/Pyright passed. Global baseline
  Pyright is down to 3 errors, all in test fixtures; this is not a strict-mode gate.
- Follow-up: resolved the remaining three diagnostics in the approval and LiteLLM
  test fixtures. Pyright now reports zero errors on both interpreters under the
  existing non-strict profile. Both runs: 12 focused tests, 66 full-suite tests
  (14 warnings), and compileall passed. Global Ruff remains at 19 findings.
- Targeted lint follow-up: Ruff 19 → 0; no broad formatting or rule changes.
  Both interpreters passed Ruff, baseline Pyright, compileall, and all 66 tests
  (14 warnings per run). No live provider calls, CI, or lockfile changes.
- Separate CI candidate: `.github/workflows/ci.yml` and the unchanged local
  `uv.lock`. Locked install, compileall, 66 tests, Ruff and baseline Pyright
  passed on both matrix versions with the pending quality changes. On committed
  `master` alone, Ruff still reports 19 findings and Pyright 5 errors.
- Next delivery order, pending publication approval: quality changes first,
  then the separate CI/lockfile commit and exact-SHA GitHub Actions verification.

## User documentation — uv quick start

- `README.md` now uses `uv sync` and `uv run` by default; `pip` remains a fallback.
- In an isolated checkout with Python 3.13.18 and uv 0.8.23, verified base and dev sync,
  CLI help, empty task listing, and `doctor` with placeholder settings. `compileall`
  passed; pytest reported 62 passed, 14 warnings. Ruff reported 19 findings on
  unchanged source/tests. No live model task or credential validation was run.
- Next verification, if approved: run the example task with a configured deployment
  and a non-sensitive input file.

## Current checkpoint — v1.3 assessment

- Audited `master` at `0749584`, confirmed equal to `origin/master`. The previous
  SQLite/API recovery work is already committed and pushed; earlier checkpoints
  below describe historical states.
- Fresh offline checks on Python 3.13.18 and 3.14.9: 40 pytest cases per interpreter,
  compileall and both mocked HTTP transport routes passed. Ruff reports 18 source/test
  violations and Pyright 5 diagnostics. Two service instances admitted the same
  `RECEIVED` record in a probe with fake workers.
- [Security assessment](docs/SECURITY_ASSESSMENT.md) owns findings and evidence;
  [v1.3 roadmap](docs/V1.3_ROADMAP.md) owns proposed priorities and acceptance criteria.
  The order below supersedes the initial roadmap sequence. Separate approval is
  required for each implementation slice; this checkpoint changes no runtime or CI.

### Proposed implementation order and acceptance

1. [Single-writer execution coordination](docs/V1.3_EXECUTION_COORDINATION.md)
   (implemented locally for Linux local storage; native Windows not supported):
   one OS lock per local SQLite database and atomic `RECEIVED → ANALYZING` claim.
   Independent-process tests must prove one startup owner, one claim, no worker
   invocation after an unconfirmed claim, and no replay of interrupted execution.
2. **`ps-engine doctor` (local diagnostics and Linux lock-state probe implemented):**
   Offline, read-only readiness
   diagnostics for `--mode cli` and `--mode api`. Distinguish `OK`, `WARN`, `FAIL`
   and `SKIP`; show the cause and next action without revealing configuration values.
   Check Python, LiteLLM import, provider route and required settings, `.env`
   permissions, existing SQLite schema via read-only connection, and executor lock
   state. Report Azure connectivity as `SKIP`; do not run tasks or change `/health`.
   Acceptance: no network, no task/lock/database creation, no configuration writes,
   and no secret disclosure in successful or failed checks. Tests cover a missing
   first-run database, bad schema, and missing API token (API only). Exit nonzero
   for `FAIL`. The Linux probe reports held locks as `WARN`; it does not reserve
   ownership for a subsequent start. Other platforms report `SKIP`.
3. [Typed Tool Registry](docs/V1.3_TYPED_TOOLS.md) (offline pilot implemented):
   one read-only DNS fixture pilot
   with injected transport, server-side validation and independent result checks.
   Denials and invalid arguments must not reach transport; missing evidence must
   prevent success. Preserve the default profile, `run_process`, API and SQLite schema.
   The fixture is available only by explicit registry injection. On Linux, two
   spawned processes shared a SQLite database: one was blocked and the other
   completed the task with one approval and one transport call. The matrix passed
   58 tests each on Python 3.13 and 3.14, offline.

### P0-C — optional split-token approval authorization (implemented locally)

- Today `PSE_AGENT_API_TOKEN` authorizes both task submission and approval
  decisions. A caller-supplied `decided_by` is not authenticated identity.
- Proposed additive configuration: `PSE_APPROVER_API_TOKEN`. In split mode,
  the agent token can submit and read tasks; the distinct operator token can
  list approvals and decide them. Wrong role returns 403; absent or invalid
  credentials return 401. Reject identical tokens before API startup. Preserve
  routes, request/response bodies and SQLite schema. Do not claim per-task
  authorization, verified human identity, or durable approval-to-argument binding.
- Migration: keep the current single-token mode initially for compatibility,
  with an explicit warning that it does not provide independent approval.
  Opt into split mode by configuring a separate operator secret and switching
  approval clients to it. Do not pass secrets on the command line; do not log
  token values. No production configuration change is part of this proposal.
- Acceptance: agent cannot list or decide approvals in split mode, operator
  cannot submit tasks, denied decisions leave the approval unchanged, a valid
  operator decision succeeds, and concurrent decisions still have one winner.
  Also cover legacy mode, equal-token startup rejection, and unchanged `/health`.
- Alternative: require split mode immediately. Prefer it if an untrusted agent
  already holds the shared token and independent approval is required now;
  this is a breaking configuration migration and needs explicit approval.

## Current objective

Manual split-role acceptance: agent decision returned 403 without changing PENDING;
operator returned APPROVED; `read_text_file` returned the expected marker. The task
was ESCALATED because validation did not receive evidence of approval. Local fix:
the engine adds per-step evidence after passing the approval gate and invoking
the tool. No schema or approval-policy change. Operator-reported live retest
`dd5b91a8-0008-4ed9-8141-f824ff748976`: COMPLETED, validation passed, expected
marker returned and engine approval evidence present. The step result does not
independently record the executed path or attest to audit-log completeness.

P0-B (local): file reads require `PSE_READ_DIR` and reject links and hidden paths.
Child processes receive only the platform default `PATH` from PSE. This is not OS isolation.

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

## Explicit persistence error propagation and API visibility — verified locally

- Changed `engine.py`, `service.py`, `api.py`, `tests/test_persistence_failure.py`,
  and developer documentation. One fallback write persists the report and both
  error details on recovery; repeated failure raises `TaskPersistenceError`.
- The worker callback observes the exception; task detail returns HTTP 503 with
  `TASK_PERSISTENCE_UNCONFIRMED` and the execution failure flag. Fresh SQLite
  readback still shows `EXECUTING` when both attempts were denied.
- 31 tests passed offline, including 4 direct-engine/API cases using SQLite COMMIT
  denial. No replay, schema or approval changes; no provider calls or commits.
- The API marker lives in process memory and is not shared with other workers or
  retained on restart. Task listings show SQLite snapshots. The marker map is
  not bounded and this slice does not cover initial submission failures.

## Restart after an unconfirmed terminal write — characterized locally

- Extended the API regression to recreate the service against the same temporary
  SQLite file after two denied terminal commits. Before recreation: HTTP 503 and
  stored `EXECUTING`. Once writes are available, startup recovery persists `FAILED`;
  the detail API returns HTTP 200 with the generic restart diagnostic.
- A fresh connection confirmed the new `FAILED` snapshot. The earlier committed
  step remains; the original tool error and write diagnostic are absent from task
  detail. No tool or model call was replayed. This was service recreation in a test,
  not a multi-process or still-unwritable startup test. No runtime change in this slice.
- Full offline suite: 31 passed after one initial worker-wait timeout in the
  transient-failure API case. Targeted Ruff and `git diff --check` passed.

## Startup recovery with SQLite write failures — characterized locally

- Two isolated regressions denied the approval update or the terminal task COMMIT.
  Both propagated `sqlite3.DatabaseError` from `create_app`; no API was created and
  no task was queued. Fresh SQLite connections read `EXECUTING` in both cases.
- Approval stayed `PENDING` when its update failed, but was `REJECTED` when its
  separate transaction committed before the task write failed. Recovery is therefore
  not atomic across those two writes.
- Offline suite: 33 passed; targeted Ruff and `git diff --check` passed. No runtime
  changes in this diagnostic slice.

## Atomic recovery of an interrupted task — verified locally

- `TaskStore.save_interrupted_task()` writes the terminal snapshot and rejects that
  task's pending approvals in one transaction. API startup still fails closed on
  recovery errors; no interrupted task is replayed. No schema or policy changes.
- Fresh SQLite readback: approval-update denial and terminal COMMIT denial both
  preserve `EXECUTING` / `PENDING`; success persists `FAILED` / `REJECTED`.
  The COMMIT regression failed before the fix. After the fix: 34 offline tests passed,
  plus targeted Ruff and `git diff --check`.
- Atomicity applies per task, not across startup. The in-memory persistence error
  signal is still lost across restart.

## Mixed startup recovery — characterized locally

- With `RECEIVED` scanned first, a fake worker on a real executor began before
  a later recovery COMMIT failed and prevented API creation. In reverse order
  no worker started. Fresh readback retained `RECEIVED`, `EXECUTING`, and `PENDING`.
- 36 offline tests passed; targeted Ruff and `git diff --check` passed. No runtime
  changes or live provider/tool calls in this diagnostic slice.

## Queue recovered tasks only after recovery writes — verified locally

Startup now collects `RECEIVED` tasks and submits them only after the recovery scan
and its writes succeed. Both scan orders passed under denied COMMIT (no worker)
and on success (worker reads committed `FAILED` for the interrupted task).
38 offline tests passed. Per-task atomicity and replay rules are unchanged.

## Recovery scan limit — characterized locally

- With 499 newer completed rows, startup recovered the old `EXECUTING` task to
  `FAILED` and rejected its pending approval. With 500 newer rows it missed the
  task: API returned HTTP 200 `EXECUTING` and fresh SQLite readback confirmed
  `EXECUTING` / `PENDING`. No worker was submitted in either case.
- 40 offline tests passed; targeted Ruff and `git diff --check` passed.
  No runtime changes in this diagnostic slice.

## Unbounded nonterminal recovery scan — verified locally

- Startup uses `TaskStore.list_recoverable_tasks()` independently of the API list.
  Both boundary fixtures recover `EXECUTING` to `FAILED`, reject its approval,
  and submit the older `RECEIVED` task once. The API still caps lists at 200.
- 40 offline tests passed, including the queue-after-writes and rollback regressions;
  targeted Ruff and `git diff --check` passed. No schema or replay-policy change.
- The scan materializes all nonterminal records in memory and does not establish
  coordination between concurrent service instances.

## SQLite/API recovery delivery review

- Reviewed the runtime diff, developer documentation and regression scope.
  Offline pytest: 40 passed. Targeted Ruff and `git diff --check` passed;
  repository-wide Ruff still reported 18 violations. `.env` remains ignored and untracked.
- Ready for a local checkpoint commit, not a production or multi-instance acceptance.
  The task-detail HTTP 503 is process-local; listings still show persisted snapshots.
  Recovery is atomic per task, not across startup, and loads all active records in memory.

## Previous local delivery decision (completed)

SQLite/API changes, regression tests and documentation were committed and pushed
as `0749584`. The current implementation order is defined in the checkpoint above.

## Deferred provider and recovery work

1. Configure provider profiles and run live smoke tests only after owner approval.
2. Review restart recovery/resume separately after provider abstraction acceptance.
