import uuid

import httpx
import pytest

from tests.conftest import API_KEY

LEAD = {
    "name": "Jane Doe",
    "email": "jane@bigcorp.com",
    "company": "BigCorp",
    "role": "CTO",
    "budget": ">50k",
    "message": "Please send pricing and book a demo.",
}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "provider": "rules"}


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_score_requires_api_key(client, headers):
    assert client.post("/score", json=LEAD, headers=headers).status_code == 401


def test_score_returns_lead_and_assessment(client):
    response = client.post("/score", json=LEAD, headers={"X-API-Key": API_KEY})
    assert response.status_code == 200
    body = response.json()
    assert body["lead"] == LEAD
    assert body["tier"] == "hot"
    assert body["provider"] == "rules"
    assert set(body) >= {"score", "reasons", "reply_subject", "reply_body"}


def test_score_validates_payload(client):
    response = client.post("/score", json=LEAD | {"email": "nope"}, headers={"X-API-Key": API_KEY})
    assert response.status_code == 422


def test_form_page_escapes_company_name(client, settings):
    settings.company_name = "<script>x</script>"
    html = client.get("/").text
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


def test_submit_forwards_valid_lead_with_secret(client, monkeypatch):
    sent = {}

    def fake_post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.main.httpx.post", fake_post)
    response = client.post("/submit", data=LEAD)
    assert response.status_code == 200
    assert "Thanks!" in response.text
    assert sent["url"] == "http://n8n.test/webhook/lead"
    assert sent["json"]["email"] == LEAD["email"]
    assert sent["headers"] == {"X-Webhook-Secret": "webhook-secret-for-tests"}


def test_submit_rejects_invalid_form_without_forwarding(client, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("must not forward invalid leads")

    monkeypatch.setattr("app.main.httpx.post", fail)
    response = client.post("/submit", data=LEAD | {"email": "bad"})
    assert response.status_code == 422
    assert "email" in response.text


def test_submit_reports_n8n_outage(client, monkeypatch):
    def down(url, **kwargs):
        raise httpx.ConnectError("refused", request=httpx.Request("POST", url))

    monkeypatch.setattr("app.main.httpx.post", down)
    response = client.post("/submit", data=LEAD)
    assert response.status_code == 502
    assert "try again later" in response.text


RESUME = "http://localhost:5678/webhook-waiting/7?signature=abc"
TOKEN = str(uuid.uuid4())


def test_approval_link_only_renders_a_confirmation_form(client):
    response = client.get(
        "/approve", params={"decision": "approve", "token": TOKEN, "resume": RESUME}
    )
    assert response.status_code == 200
    html = response.text
    assert 'method="post"' in html
    assert 'action="http://localhost:5678/webhook-waiting/7?signature=abc"' in html
    assert f'name="token" value="{TOKEN}"' in html
    assert 'name="decision" value="approve"' in html
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "resume",
    [
        "https://evil.example/webhook-waiting/7",
        "http://localhost:5678/webhook/lead",
        "javascript:alert(1)",
        'http://localhost:5678/webhook-waiting/7"><script>x</script>',
    ],
)
def test_approval_page_rejects_or_escapes_untrusted_resume_urls(client, resume):
    response = client.get(
        "/approve", params={"decision": "approve", "token": TOKEN, "resume": resume}
    )
    assert "<script>x</script>" not in response.text
    if "webhook-waiting" not in resume or "evil" in resume:
        assert response.status_code == 400


@pytest.mark.parametrize(
    "params",
    [
        {"decision": "send-anyway", "token": TOKEN, "resume": RESUME},
        {"decision": "approve", "token": "not-a-uuid", "resume": RESUME},
        {"decision": "approve", "token": TOKEN},
    ],
)
def test_approval_page_validates_parameters(client, params):
    assert client.get("/approve", params=params).status_code == 422
