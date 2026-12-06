# Problem Solving Engine

Problem Solving Engine (PSE) runs bounded technical tasks from a natural-language request. A model proposes a plan, the engine runs registered tools subject to approval rules, and SQLite stores the task status and step results. For example, you can ask it to read a non-sensitive project file and summarize its findings.

**What it is not:** a general-purpose shell agent or a replacement for production change controls. PSE stops the plan on a tool failure, but does not undo previous actions. Do not supply sensitive data: task text and relevant tool results can be sent to the configured model provider.

## Quick start

You need Python 3.13+ and one deployed model in Azure OpenAI or Microsoft Foundry. From the project directory on Linux or WSL:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install .
[ -f .env ] || (umask 077; cp .env.example .env)
```

Edit `.env` using [`.env.example`](.env.example) as a reference. Configure one profile:

- **Azure OpenAI:** set `PSE_LLM_MODEL=azure/<deployment>`, `AZURE_OPENAI_ENDPOINT`, and `AZURE_OPENAI_API_KEY`.
- **Microsoft Foundry:** set `PSE_LLM_MODEL=azure_ai/<deployment>`, `AZURE_AI_ENDPOINT`, and `AZURE_AI_API_KEY`.

Use the deployment name, not necessarily the model family name. Then run:

```bash
ps-engine run "Read pyproject.toml and report the project name and Python requirement."
ps-engine list
```

Use `ps-engine show TASK_ID` to inspect the stored result, or `ps-engine --help` for other commands. For the REST API, provider details, tests, and development, see [README-dev.md](README-dev.md).
