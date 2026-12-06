# Problem Solving Engine

Problem Solving Engine (PSE) runs bounded technical tasks from a natural-language request. A model proposes a plan, the engine runs registered tools subject to approval rules, and SQLite stores the task status and step results. For example, you can ask it to read a non-sensitive project file and summarize its findings.

**What it is not:** a general-purpose shell agent or a replacement for production change controls. PSE stops the plan on a tool failure, but does not undo previous actions. Do not supply sensitive data: task text and relevant tool results can be sent to the configured model provider.

## Quick start with uv

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and have one model deployed in Azure OpenAI or Microsoft Foundry. The project requires Python 3.13 or newer. From the project directory on the Linux filesystem (including WSL):

```bash
uv sync --python 3.13
[ -f .env ] || (umask 077; cp .env.example .env)
```

`uv` creates `.venv` and installs the project and its dependencies. You do not need to activate the environment to use `uv run`.

Edit `.env` using [`.env.example`](.env.example) as a reference. Configure one profile:

- **Azure OpenAI:** set `PSE_LLM_MODEL=azure/<deployment>`, `AZURE_OPENAI_ENDPOINT`, and `AZURE_OPENAI_API_KEY`.
- **Microsoft Foundry:** set `PSE_LLM_MODEL=azure_ai/<deployment>`, `AZURE_AI_ENDPOINT`, and `AZURE_AI_API_KEY`.

Use the deployment name, not necessarily the model family name. Check local readiness without calling Azure:

```bash
uv run ps-engine doctor --mode cli
```

To try a file-based task, put a non-sensitive copy of `pyproject.toml` in a dedicated input directory and set `PSE_READ_DIR` in `.env` to that directory's absolute path. File reading is disabled when `PSE_READ_DIR` is unset. The `run` command calls the configured model:

```bash
uv run ps-engine run "Read pyproject.toml and report the project name and Python requirement."
uv run ps-engine list
uv run ps-engine show TASK_ID
```

Replace `TASK_ID` with the ID printed by `run` or `list`. Use `uv run ps-engine --help` for command help.

### Fallback without uv

If you cannot use `uv`, create and activate a virtual environment with `python3.13 -m venv .venv` and `source .venv/bin/activate`, then install the project with `python -m pip install .`. Use the same `.env` setup and omit `uv run` from the examples above.

For the REST API, provider details, tests, and development, see [README-dev.md](README-dev.md).
