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

## Current bounded work item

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

## Next steps

1. Install project dependencies, including LiteLLM, in the WSL environment and run the complete test/lint/type-check suite.
2. Populate both Azure provider profiles and choose `PSE_LLM_MODEL`; select an optional escalation route independently.
3. Run one live smoke test against each configured provider only after owner approval.
4. Reconcile this generated archive with the actual Project workspace and Git status.
5. Implement robust recovery/resume as the next bounded runtime feature after this provider abstraction is accepted.
