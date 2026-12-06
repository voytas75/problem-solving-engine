# BOUNDS.md — Project boundaries and owner decisions

## Project purpose

Problem Solving Engine is a controlled orchestration component for structured problem
analysis, planning, tool execution, validation, and reporting. It is not intended to be
an unrestricted autonomous administrator.

## Architectural invariants

1. Keep reasoning, execution, approval, persistence, and validation separate.
2. The model may propose a plan and tool arguments; it must not directly execute arbitrary code.
3. All executable operations must pass through registered, validated tools.
4. Mutating or high-impact operations require explicit approval.
5. A model statement that a task succeeded is not proof. Preserve evidence-based validation.
6. Persist task state and execution outcomes; interrupted side-effecting work must not be blindly replayed.
7. The engine must remain usable independently of Hermes/OpenClaw. Agent integration is an adapter.
8. LiteLLM is the supported model-provider abstraction. Azure OpenAI and Microsoft Foundry are the configured provider backends. Do not add public OpenAI API assumptions.

## Protected contracts

Changes must preserve or explicitly version these contracts:

- Task lifecycle and status meanings.
- Pydantic request/response schemas used by the API and agent CLI.
- Approval decision semantics and fail-closed timeout behavior.
- Tool registry boundary and executable allow-list.
- SQLite persistence compatibility and restart safety.
- LiteLLM model-route configuration, Azure endpoint selection, and secret handling.
- `agent_skill/SKILL.md` API usage contract.

If a contract must change, document migration impact and obtain owner approval before implementation.

## Requires explicit owner approval

- Changing the project goal or supported provider strategy.
- Replacing LiteLLM or adding a second model-provider abstraction.
- Introducing another LLM provider or external data processor.
- Sending prompts, logs, task data, or files to a service outside the configured Azure environment.
- Weakening approval gates or enabling production write operations.
- Adding unrestricted shell, filesystem, network, or code-execution capabilities.
- Changing authentication, authorization, secret storage, or network exposure.
- Adding new persistent stores or changing data-retention behavior.
- Introducing breaking API/schema/database changes.
- Initializing Git, changing remotes, committing, pushing, tagging, releasing, or publishing.
- Adding paid services, cloud resources, or recurring costs.

## Secret and data handling

- Keep `.env` out of source control; commit only `.env.example` with placeholders.
- Never include credentials in prompts, test fixtures, logs, reports, or screenshots.
- Do not send sensitive operational data to any provider unless the owner has approved that data flow.
- Use least-privilege identities and private network exposure.
- Do not expose the agent API directly to the public internet.

## Safe defaults

- Local tests use fakes/mocks only.
- `PSE_REQUIRE_APPROVAL=true` remains the default.
- Agent API binds to loopback by default.
- No automatic replay of tasks whose side effects may have started.
- No automatic rollback claim unless a concrete rollback implementation and test exist.
