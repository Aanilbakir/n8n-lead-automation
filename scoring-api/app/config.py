from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    scoring_api_key: SecretStr = Field(min_length=16)

    # rules: deterministic and free. ollama: free local model. anthropic/openai: paid APIs.
    llm_provider: Literal["rules", "ollama", "anthropic", "openai"] = "rules"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    llm_timeout_seconds: float = 60.0

    # Where the demo form forwards submissions (the n8n webhook).
    n8n_webhook_url: str = "http://localhost:5678/webhook/lead"
    n8n_webhook_secret: SecretStr | None = None
    # Browser-facing n8n address; approval pages only post to resume URLs under it.
    n8n_public_url: str = "http://localhost:5678"

    company_name: str = "Acme Analytics"

    @model_validator(mode="after")
    def _require_provider_keys(self) -> "Settings":
        if self.llm_provider == "anthropic" and not self.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
        if self.llm_provider == "openai" and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
