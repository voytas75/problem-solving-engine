import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import BaseModel

from problem_solving_engine.config import Settings
from problem_solving_engine.llm import LiteLLMClient, LLMError


class SampleOutput(BaseModel):
    result: str


def make_settings(model: str = "azure/sol-deployment") -> Settings:
    return Settings(
        azure_openai_endpoint="https://resource.openai.azure.com",
        azure_openai_api_key="aoai-key",
        azure_openai_api_version="2025-04-01-preview",
        azure_ai_endpoint="https://resource.services.ai.azure.com/models",
        azure_ai_api_key="foundry-key",
        llm_auth_mode="api_key",
        model=model,
        escalation_model="",
        timeout_seconds=5,
        database_path=Path("./data/test.db"),
        max_iterations=2,
        require_approval=True,
        allowed_executables=("python",),
        working_directory=Path("."),
        agent_api_token="test-token",
        approval_timeout_seconds=60,
        api_host="127.0.0.1",
        api_port=8765,
    )


def install_fake_litellm(monkeypatch, response_content: str = '{"result":"ok"}'):
    captured = {}

    def completion(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=response_content))]
        )

    module = ModuleType("litellm")
    module.__dict__["completion"] = completion
    monkeypatch.setitem(sys.modules, "litellm", module)
    return captured


def test_azure_openai_uses_litellm_provider_route(monkeypatch) -> None:
    captured = install_fake_litellm(monkeypatch)
    client = LiteLLMClient(make_settings())
    result = client.complete_json("system", "user", SampleOutput)

    assert result.result == "ok"
    assert captured["model"] == "azure/sol-deployment"
    assert captured["api_base"] == "https://resource.openai.azure.com"
    assert captured["api_key"] == "aoai-key"
    assert captured["api_version"] == "2025-04-01-preview"
    assert captured["response_format"] == {"type": "json_object"}


def test_foundry_uses_same_litellm_completion_interface(monkeypatch) -> None:
    captured = install_fake_litellm(monkeypatch)
    client = LiteLLMClient(make_settings("azure_ai/foundry-deployment"))
    result = client.complete_json("system", "user", SampleOutput)

    assert result.result == "ok"
    assert captured["model"] == "azure_ai/foundry-deployment"
    assert captured["api_base"] == "https://resource.services.ai.azure.com/models"
    assert captured["api_key"] == "foundry-key"
    assert "api_version" not in captured


@pytest.mark.parametrize("model", ["azure/sol-deployment", "azure_ai/foundry-deployment"])
@pytest.mark.parametrize("content", ['{"result":"ok"}', None])
def test_non_streaming_sdk_response(
    monkeypatch: pytest.MonkeyPatch, model: str, content: str | None
) -> None:
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm
    from litellm.types.utils import ModelResponse

    def complete(**_: object) -> ModelResponse:
        return ModelResponse(
            choices=[{"index": 0, "message": {"role": "assistant", "content": content}}]
        )

    monkeypatch.setattr(litellm, "completion", complete)
    client = LiteLLMClient(make_settings(model))
    if content is None:
        with pytest.raises(LLMError, match="non-text message content"):
            client.complete_json("system", "user", SampleOutput)
    else:
        assert client.complete_json("system", "user", SampleOutput).result == "ok"


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(LLMError, match="Unsupported model route"):
        LiteLLMClient(make_settings("openai/gpt-6"))


def test_unqualified_model_is_rejected() -> None:
    with pytest.raises(LLMError, match="explicit LiteLLM provider route"):
        LiteLLMClient(make_settings("deployment-name"))


def test_invalid_json_is_reported_as_llm_error(monkeypatch) -> None:
    install_fake_litellm(monkeypatch, "not-json")
    client = LiteLLMClient(make_settings())
    with pytest.raises(LLMError, match="LiteLLM request or response parsing failed"):
        client.complete_json("system", "user", SampleOutput)


def test_primary_and_escalation_can_use_different_providers(monkeypatch) -> None:
    captured = install_fake_litellm(monkeypatch)
    settings = make_settings("azure/primary")
    client = LiteLLMClient(settings)
    client.complete_json("system", "user", SampleOutput, model="azure_ai/reviewer")
    assert captured["model"] == "azure_ai/reviewer"
    assert captured["api_key"] == "foundry-key"


def test_invalid_auth_mode_is_rejected() -> None:
    settings = make_settings()
    object.__setattr__(settings, "llm_auth_mode", "unknown")
    with pytest.raises(LLMError, match="PSE_LLM_AUTH_MODE"):
        LiteLLMClient(settings)
