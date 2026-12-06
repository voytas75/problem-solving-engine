# Problem Solving Engine v1.2

A small, model-agnostic orchestration engine for controlled problem solving.
It separates **reasoning** (LLM) from **execution** (registered tools) and
**verification** (deterministic checks plus a model review).

## Design principles

- The model proposes structured plans; it does not receive unrestricted shell access.
- Tool execution is allow-listed.
- Potentially mutating commands require explicit approval.
- Task state and stage results are persisted in SQLite.
- A task is not considered successful merely because the model says it is.
- Provider integration uses the LiteLLM SDK; provider routing and request normalization are delegated to this maintained abstraction.
- Escalation is optional and disabled unless an escalation model is configured.

## Requirements

- Python 3.13+
- At least one Azure OpenAI or Microsoft Foundry endpoint and a deployed model
- For Windows administration from WSL: PowerShell 7 (`pwsh`) installed and reachable

The engine supports two configured Microsoft model backends through one LiteLLM interface:

- **Azure OpenAI** — `PSE_LLM_MODEL=azure/<deployment>`; configure `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, and `AZURE_OPENAI_API_VERSION`.
- **Microsoft Foundry** — `PSE_LLM_MODEL=azure_ai/<deployment>`; configure `AZURE_AI_ENDPOINT` and `AZURE_AI_API_KEY`. Use the API base URL supplied for the deployed model or Foundry project.

Both profiles may be configured at the same time. The primary model and optional independent reviewer can use different providers, for example:

```dotenv
PSE_LLM_MODEL=azure/gpt-main
PSE_LLM_ESCALATION_MODEL=azure_ai/gpt-review
```

The deployment name is the name assigned in the Azure resource, not necessarily the underlying model family name. Do not set `OPENAI_API_KEY` or route requests to the public OpenAI API.

Authentication:

- `PSE_LLM_AUTH_MODE=api_key` (default): uses the dedicated key for the selected provider.
- `PSE_LLM_AUTH_MODE=entra`: uses `DefaultAzureCredential`; install `pip install -e ".[azure-entra]"`. Azure OpenAI and Foundry use their respective Microsoft resource scopes.

LiteLLM owns provider-specific protocol handling, headers, routing and response normalization. PSE owns only its structured-output contract and validation.
## Installation (WSL Ubuntu 24.04)

```bash
cd problem-solving-engine
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
cp .env.example .env
```

Edit `.env` and configure at least one provider profile plus `PSE_LLM_MODEL`. You may configure both profiles and select either route for the primary or escalation model.

## First run

```bash
ps-engine run "Sprawdź, czy PowerShell 7 jest dostępny i podaj wersję."
ps-engine list
ps-engine show <TASK_ID>
```

The built-in `run_process` tool only permits configured executable names.
It does not invoke a shell and does not interpret shell operators. Arguments
are passed as an array. This is intentionally restrictive.

## Task lifecycle

`RECEIVED -> ANALYZING -> PLANNING -> EXECUTING -> VALIDATING -> COMPLETED`

Other terminal/intermediate states:
`NEEDS_INPUT`, `AWAITING_APPROVAL`, `FAILED`, `ESCALATED`.

The initial implementation uses a single Sol model call for analysis, planning,
and validation. A separate configured escalation model can independently review
a failed or uncertain task.

## Approval model

`require_approval=true` means every tool call is approval-gated in v1.0.
The CLI asks for approval immediately before executing the tool. A future
version can support per-tool risk tiers and approval policies.

Do not use this engine to execute destructive production operations until
you have added organization-specific authorization, audit, backup, rollback,
and change-management controls.

## Extending tools

Register a Python callable in `tools.py`. Keep tools narrow, validate their
arguments, and set `requires_approval=True` for any operation that changes state.
Do not expose a generic unrestricted shell tool to the model.

## Tests

```bash
pytest
ruff check .
```

Tests do not require an API key.

## Known v1.2 limitations

- The current PSE adapter uses LiteLLM chat completions and JSON-object responses; provider-specific features not mapped by LiteLLM are outside this contract.
- No built-in Redis or ChromaDB integration; SQLite is the durable source of truth.
- No autonomous background worker or Telegram interface.
- The model's assessment of success is not authoritative; deterministic validation
  and human review remain necessary.
- No automatic rollback. Mutating tools must implement their own safe rollback plan.


## Agent operational API (v1.2)

Start the API after configuring a strong random `PSE_AGENT_API_TOKEN`:

```bash
export PSE_AGENT_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
ps-api
```

The API binds to `127.0.0.1:8765` by default. Keep it loopback-only when the
agent runs on the same host. For a remote agent, use a private network and a TLS
reverse proxy; configure `PSE_API_HOST=0.0.0.0` only when network controls are in place.

Endpoints (all except `/health` require bearer authentication):

- `POST /v1/tasks` — submit an asynchronous task (HTTP 202).
- `GET /v1/tasks/{task_id}` — inspect task state and full result.
- `GET /v1/tasks` — list recent tasks.
- `GET /v1/approvals` — list pending approval requests.
- `POST /v1/approvals/{approval_id}/decision` — approve/reject an operation.

The `agent_skill/SKILL.md` file contains the upstream-agent integration contract.
A small `ps-agent` CLI is also included.

### Restart behavior

Task receipts are persisted before work is queued. After service restart, only
`RECEIVED` tasks are replayed automatically. Tasks interrupted after execution
started are marked `FAILED` for operator inspection; they are not replayed because
side effects may already have occurred. Pending approval waits fail closed after
the configured timeout (`PSE_APPROVAL_TIMEOUT_SECONDS`).

### Operational security

- Use a unique, high-entropy API token and protect `.env`.
- Keep the service on loopback unless remote access is explicitly required.
- For remote access, use TLS, firewall restrictions and a private network.
- The API token is a service credential, not an end-user identity. Record the
  human approver in `decided_by`; production approval must be governed by the
  upstream agent's user-confirmation policy.
- v1.2 has no automatic rollback and no multi-user RBAC. Do not expose it directly
  to the public internet.


## Project maintenance for coding agents

`AGENTS.md`, `BOUNDS.md`, and `PLAN.md` are project-operating documents for Hermes
and other coding agents. Read them before changing code. They are not runtime modules.
`README.md` remains the user-facing application guide.
