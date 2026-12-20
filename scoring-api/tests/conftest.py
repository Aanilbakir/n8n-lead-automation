import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app, get_llm

API_KEY = "test-key-0123456789abcdef"  # gitleaks:allow (fake key used only in tests)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        scoring_api_key=API_KEY,
        llm_provider="rules",
        n8n_webhook_url="http://n8n.test/webhook/lead",
        n8n_webhook_secret="webhook-secret-for-tests",
        company_name="Acme Analytics",
    )


@pytest.fixture
def client(settings: Settings):
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_llm] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()
