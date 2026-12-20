from typing import Protocol

import anthropic
import httpx
import openai

from app.config import Settings


class LLMError(Exception):
    """The model could not produce a usable answer (network, refusal, bad output)."""


class LLMClient(Protocol):
    name: str

    def complete(self, system: str, user: str, schema: dict[str, object]) -> str: ...


# Claude models that accept the server-side refusal fallback (`fallbacks="default"`).
FALLBACK_CAPABLE = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}


class AnthropicClient:
    def __init__(self, api_key: str, model: str, timeout: float):
        self.name = f"anthropic:{model}"
        self.model = model
        self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout)

    def complete(self, system: str, user: str, schema: dict[str, object]) -> str:
        extra: dict[str, object] = {}
        if self.model in FALLBACK_CAPABLE:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"format": {"type": "json_schema", "schema": schema}},
                **extra,
            )
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"cannot reach Anthropic API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}") from exc
        if response.stop_reason == "refusal":
            raise LLMError("model declined to score this lead")
        return "".join(block.text for block in response.content if block.type == "text")


class OpenAIClient:
    def __init__(self, api_key: str, model: str, timeout: float):
        self.name = f"openai:{model}"
        self.model = model
        self.client = openai.OpenAI(api_key=api_key, timeout=timeout)

    def complete(self, system: str, user: str, schema: dict[str, object]) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        except openai.APIConnectionError as exc:
            raise LLMError(f"cannot reach OpenAI API: {exc}") from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"OpenAI API error {exc.status_code}") from exc
        return response.choices[0].message.content or ""


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout: float):
        self.name = f"ollama:{model}"
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def complete(self, system: str, user: str, schema: dict[str, object]) -> str:
        try:
            response = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "format": schema,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama request failed: {exc}") from exc
        return response.json().get("message", {}).get("content", "")


def build_llm(settings: Settings) -> LLMClient | None:
    timeout = settings.llm_timeout_seconds
    match settings.llm_provider:
        case "rules":
            return None
        case "ollama":
            return OllamaClient(settings.ollama_base_url, settings.ollama_model, timeout)
        case "anthropic":
            assert settings.anthropic_api_key is not None
            key = settings.anthropic_api_key.get_secret_value()
            return AnthropicClient(key, settings.anthropic_model, timeout)
        case "openai":
            assert settings.openai_api_key is not None
            key = settings.openai_api_key.get_secret_value()
            return OpenAIClient(key, settings.openai_model, timeout)
