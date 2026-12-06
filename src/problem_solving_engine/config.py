from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    azure_openai_endpoint: str
    azure_openai_api_key: str
    azure_openai_api_version: str
    azure_ai_endpoint: str
    azure_ai_api_key: str
    llm_auth_mode: str
    model: str
    escalation_model: str
    timeout_seconds: float
    database_path: Path
    max_iterations: int
    require_approval: bool
    allowed_executables: tuple[str, ...]
    working_directory: Path
    agent_api_token: str
    approval_timeout_seconds: int
    api_host: str
    api_port: int
    read_directory: Path | None = None
    approver_api_token: str = ""
    tool_profile: str = "legacy"
    systemd_test_db_path: Path | None = None

    def __post_init__(self) -> None:
        if self.tool_profile not in {"legacy", "controlled-fixture", "user-systemd-test"}:
            raise ValueError("Invalid PSE_TOOL_PROFILE.")

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()
        read_directory = os.getenv("PSE_READ_DIR", "").strip()
        test_db = os.getenv("PSE_SYSTEMD_TEST_DB_PATH", "")
        azure_deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
        legacy_model = os.getenv("LLM_MODEL", "")
        model = os.getenv("PSE_LLM_MODEL", "") or (
            f"azure/{azure_deployment}" if azure_deployment else legacy_model
        )
        if model and "/" not in model:
            model = f"azure/{model}"  # legacy unqualified deployment setting
        escalation_deployment = os.getenv("AZURE_OPENAI_ESCALATION_DEPLOYMENT", "")
        legacy_escalation = os.getenv("LLM_ESCALATION_MODEL", "")
        escalation_model = os.getenv("PSE_LLM_ESCALATION_MODEL", "") or (
            f"azure/{escalation_deployment}" if escalation_deployment else legacy_escalation
        )
        if escalation_model and "/" not in escalation_model:
            escalation_model = f"azure/{escalation_model}"
        return cls(
            azure_openai_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "").rstrip("/"),
            azure_openai_api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            azure_openai_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2025-04-01-preview"),
            azure_ai_endpoint=os.getenv("AZURE_AI_ENDPOINT", "").rstrip("/"),
            azure_ai_api_key=os.getenv("AZURE_AI_API_KEY", ""),
            llm_auth_mode=os.getenv("PSE_LLM_AUTH_MODE", "api_key").lower(),
            model=model,
            escalation_model=escalation_model,
            timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
            database_path=Path(os.getenv("PSE_DB_PATH", "./data/engine.db")),
            max_iterations=max(1, int(os.getenv("PSE_MAX_ITERATIONS", "3"))),
            require_approval=os.getenv("PSE_REQUIRE_APPROVAL", "true").lower() == "true",
            allowed_executables=tuple(
                x.strip() for x in os.getenv(
                    "PSE_ALLOWED_EXECUTABLES", "pwsh,python,python3"
                ).split(",") if x.strip()
            ),
            working_directory=Path(os.getenv("PSE_WORKDIR", ".")).resolve(),
            agent_api_token=os.getenv("PSE_AGENT_API_TOKEN", ""),
            approval_timeout_seconds=max(30, int(os.getenv("PSE_APPROVAL_TIMEOUT_SECONDS", "900"))),
            api_host=os.getenv("PSE_API_HOST", "127.0.0.1"),
            api_port=int(os.getenv("PSE_API_PORT", "8765")),
            read_directory=Path(read_directory).absolute() if read_directory else None,
            approver_api_token=os.getenv("PSE_APPROVER_API_TOKEN", ""),
            tool_profile=os.getenv("PSE_TOOL_PROFILE", "legacy"),
            systemd_test_db_path=Path(test_db) if test_db else None,
        )
