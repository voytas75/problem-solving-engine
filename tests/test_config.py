from problem_solving_engine.config import Settings


def test_from_env_supports_both_provider_routes(monkeypatch) -> None:
    for key in (
        "AZURE_OPENAI_DEPLOYMENT", "LLM_MODEL", "AZURE_OPENAI_ESCALATION_DEPLOYMENT",
        "LLM_ESCALATION_MODEL", "PSE_LLM_ESCALATION_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PSE_LLM_MODEL", "azure_ai/foundry-primary")
    monkeypatch.setenv("PSE_LLM_ESCALATION_MODEL", "azure/reviewer")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://aoai.example/")
    monkeypatch.setenv("AZURE_AI_ENDPOINT", "https://foundry.example/models/")

    settings = Settings.from_env()

    assert settings.model == "azure_ai/foundry-primary"
    assert settings.escalation_model == "azure/reviewer"
    assert settings.azure_openai_endpoint == "https://aoai.example"
    assert settings.azure_ai_endpoint == "https://foundry.example/models"


def test_legacy_azure_deployment_is_mapped_to_litellm_route(monkeypatch) -> None:
    monkeypatch.delenv("PSE_LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "legacy-deployment")

    settings = Settings.from_env()

    assert settings.model == "azure/legacy-deployment"
