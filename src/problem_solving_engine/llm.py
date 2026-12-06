from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, TypeVar, cast

from pydantic import BaseModel

from .config import Settings

if TYPE_CHECKING:
    from litellm.types.utils import Choices, ModelResponse

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when a configured model provider cannot produce a valid response."""


class LiteLLMClient:
    """Provider-neutral structured-output client implemented with the LiteLLM SDK.

    Model identifiers are LiteLLM routes, for example ``azure/my-deployment``
    and ``azure_ai/my-foundry-deployment``. Provider-specific endpoint and
    credential parameters are selected from Settings; HTTP protocol handling,
    response normalization and provider routing belong to LiteLLM.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._credential: Any | None = None
        if settings.llm_auth_mode not in {"api_key", "entra"}:
            raise LLMError("PSE_LLM_AUTH_MODE must be 'api_key' or 'entra'.")
        self._validate_model(settings.model)
        if settings.escalation_model:
            self._validate_model(settings.escalation_model)

        if settings.llm_auth_mode == "entra":
            try:
                from azure.identity import DefaultAzureCredential
            except ImportError as exc:
                raise LLMError(
                    "Entra authentication requires the optional 'azure-identity' package."
                ) from exc
            self._credential = DefaultAzureCredential()

    @staticmethod
    def _validate_model(model: str) -> str:
        if not model or "/" not in model:
            raise LLMError(
                "Model must use an explicit LiteLLM provider route: "
                "azure/<deployment> or azure_ai/<deployment>."
            )
        provider, deployment = model.split("/", 1)
        if provider not in {"azure", "azure_ai"} or not deployment.strip():
            raise LLMError(
                f"Unsupported model route '{model}'. Allowed providers: azure, azure_ai."
            )
        return provider

    def _provider_params(self, model: str) -> dict[str, Any]:
        provider = self._validate_model(model)
        if provider == "azure":
            if not self.settings.azure_openai_endpoint:
                raise LLMError("AZURE_OPENAI_ENDPOINT is required for azure/<deployment>.")
            params: dict[str, Any] = {
                "api_base": self.settings.azure_openai_endpoint,
                "api_version": self.settings.azure_openai_api_version,
            }
            if self.settings.llm_auth_mode == "api_key":
                if not self.settings.azure_openai_api_key:
                    raise LLMError("AZURE_OPENAI_API_KEY is required for Azure OpenAI.")
                params["api_key"] = self.settings.azure_openai_api_key
            else:
                params["azure_ad_token"] = self._access_token(
                    "https://cognitiveservices.azure.com/.default"
                )
            return params

        if not self.settings.azure_ai_endpoint:
            raise LLMError("AZURE_AI_ENDPOINT is required for azure_ai/<deployment>.")
        if self.settings.llm_auth_mode == "api_key":
            if not self.settings.azure_ai_api_key:
                raise LLMError("AZURE_AI_API_KEY is required for Azure AI Foundry.")
            api_key = self.settings.azure_ai_api_key
        else:
            # LiteLLM's Azure AI provider accepts an Entra bearer token in api_key.
            api_key = self._access_token("https://ai.azure.com/.default")
        return {"api_base": self.settings.azure_ai_endpoint, "api_key": api_key}

    def _access_token(self, scope: str) -> str:
        if self._credential is None:
            raise LLMError("Entra credential is not initialized.")
        try:
            return self._credential.get_token(scope).token
        except Exception as exc:  # Azure Identity exposes several credential-specific errors.
            raise LLMError(f"Microsoft Entra token acquisition failed: {exc}") from exc

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        model: str | None = None,
    ) -> T:
        selected_model = model or self.settings.model
        provider_params = self._provider_params(selected_model)
        schema_text = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        try:
            from litellm import completion

            response = completion(
                model=selected_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": f"{user_prompt}\n\nExpected JSON schema:\n{schema_text}",
                    },
                ],
                response_format={"type": "json_object"},
                timeout=self.settings.timeout_seconds,
                **provider_params,
            )
            # The synchronous, non-streaming call returns message choices.
            choice = cast("Choices", cast("ModelResponse", response).choices[0])
            content = choice.message.content
            if not isinstance(content, str):
                raise LLMError("The configured model returned non-text message content.")
            return schema.model_validate(json.loads(content))
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"LiteLLM request or response parsing failed: {exc}") from exc

    def close(self) -> None:
        if self._credential is not None:
            self._credential.close()


