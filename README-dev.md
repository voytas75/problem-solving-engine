# Problem Solving Engine — Developer Guide

For installation and first use, see [README.md](README.md). Before modifying the project, read [AGENTS.md](AGENTS.md), [BOUNDS.md](BOUNDS.md), and [PLAN.md](PLAN.md). PLAN.md records current work and verification evidence.

## Development setup and checks

Use Python 3.13+ and an active virtual environment:

```bash
python -m pip install -e '.[dev]'
python -m pytest
ruff check .
pyright src tests
```

Routine tests use fake providers: no Azure keys or live calls are needed. Run `python -m pytest tests/test_execution_integrity.py` for fail-fast and process result regressions. See PLAN.md for known lint and type-check findings.

## Code map

Set `PSE_READ_DIR` to a dedicated, trusted input directory with no secrets or runtime
files. Unset disables `read_text_file`; hidden paths and links are rejected. `PSE_WORKDIR`
still sets the process working directory. Children receive only the platform default
`PATH`; interpreters outside it require an explicitly allow-listed absolute path.
This does not isolate the child from files or network access available to its OS account.

Local readiness: `ps-engine doctor --mode cli` or `ps-engine doctor --mode api`.
The command reports `OK`, `WARN`, `FAIL`, or `SKIP` and exits with code 1 on any
`FAIL`. It does not create a database, run tasks, or verify Azure credentials.
SQLite inspection does not verify write access and is skipped if sidecars exist.
Execution coordination uses a persistent `.executor.lock` file next to the local
SQLite database on Linux (including WSL on its Linux filesystem). Stop old
executors before upgrading. Do not remove the lock file. Network filesystems,
Windows mounts, and native Windows execution are not supported by this guard.
`doctor` checks the existing lock without creating it. A held lock is normal for
an active executor but blocks another start. An idle result is only a snapshot.

- `cli.py`, `api.py`, `agent_cli.py`: local CLI, agent REST API, and API client.
- `engine.py`, `models.py`: planning, execution, validation, and result contracts.
- `tools.py`, `approval.py`: registered tools and operation approval. Keep tools narrow and validate inputs; do not bypass approval or executable restrictions.
- `store.py`, `service.py`: SQLite persistence, background task execution, and restart handling.
- `config.py`, `llm.py`: environment settings and LiteLLM adapter.

A failed tool stops the plan before later tools or approval requests. The model does not review failed executions. Process exit code zero does not by itself prove the intended effect. There is no automatic rollback.

## Provider configuration

Use [`.env.example`](.env.example) as the template. Both profiles can coexist. `PSE_LLM_MODEL` chooses the primary route; `PSE_LLM_ESCALATION_MODEL` optionally chooses a reviewer for outcomes eligible for escalation.

- `azure/<deployment>`: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`.
- `azure_ai/<deployment>`: `AZURE_AI_ENDPOINT`, `AZURE_AI_API_KEY`. Use the API base URL supplied for the deployment.

The deployment name is assigned in Azure and may differ from the model family. `PSE_LLM_AUTH_MODE=api_key` is the default. For optional Entra ID authentication, install `python -m pip install -e '.[azure-entra]'` and select `PSE_LLM_AUTH_MODE=entra`; PSE uses `DefaultAzureCredential` with provider-specific scopes. Live Entra authentication is not verified. Keep real credentials out of Git.

## Agent API and operations

Set a dedicated high-entropy `PSE_AGENT_API_TOKEN` before running `ps-api`. The default bind is `127.0.0.1:8765`. Keep it on loopback for local clients; for remote clients, use a private network, TLS and access controls. The token authenticates a service, not an individual user. Do not expose the API directly to the public internet.

- `GET /health` — health check; no bearer token required.
- `POST /v1/tasks` — submit a background task (`202` confirms receipt, not success).
- `GET /v1/tasks` and `GET /v1/tasks/{task_id}` — list tasks or inspect a result.
- `GET /v1/tasks/{task_id}` can return `503` with `detail.code=TASK_PERSISTENCE_UNCONFIRMED`,
  `task_id`, and `execution_failed`. This means the worker could not confirm the terminal
  write, not that the task is still running or safe to resubmit. The signal is process-local;
  the task list still reflects the last persisted SQLite snapshot.
- `GET /v1/approvals` and `POST /v1/approvals/{approval_id}/decision` — inspect or decide approvals; `decided_by` records the approver.

For request examples and agent integration, see [agent_skill/SKILL.md](agent_skill/SKILL.md). On restart, the service can replay `RECEIVED` tasks; it marks interrupted tasks `FAILED` instead of repeating operations whose effects are unknown.
