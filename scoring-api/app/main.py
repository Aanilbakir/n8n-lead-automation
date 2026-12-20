import hmac
import logging
import uuid
from html import escape
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, Form, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.models import Lead, ScoreResult
from app.providers import LLMClient, build_llm
from app.scoring import score_lead

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("scoring-api")

app = FastAPI(title="Lead Scoring API", version="0.1.0")

TEMPLATES = Path(__file__).parent
FORM_TEMPLATE = (TEMPLATES / "form.html").read_text(encoding="utf-8")
APPROVE_TEMPLATE = (TEMPLATES / "approve.html").read_text(encoding="utf-8")
# The token travels in the URL: keep it out of Referer headers and caches.
APPROVAL_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
}

SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_llm(settings: SettingsDep) -> LLMClient | None:
    return build_llm(settings)


def require_api_key(
    settings: SettingsDep,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    expected = settings.scoring_api_key.get_secret_value()
    if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing X-API-Key")


@app.get("/health")
def health(settings: SettingsDep) -> dict[str, str]:
    return {"status": "ok", "provider": settings.llm_provider}


@app.post("/score", dependencies=[Depends(require_api_key)])
def score(
    lead: Lead,
    settings: SettingsDep,
    llm: Annotated[LLMClient | None, Depends(get_llm)],
) -> ScoreResult:
    result = score_lead(lead, llm, settings.company_name)
    logger.info(
        "scored lead: score=%s tier=%s provider=%s", result.score, result.tier, result.provider
    )
    return result


def render_form(settings: Settings, notice: str = "", is_error: bool = False) -> str:
    notice_html = ""
    if notice:
        kind = "error" if is_error else "success"
        notice_html = f'<p class="notice {kind}" role="status">{escape(notice)}</p>'
    return FORM_TEMPLATE.replace("{{company}}", escape(settings.company_name)).replace(
        "{{notice}}", notice_html
    )


@app.get("/", response_class=HTMLResponse)
def form(settings: SettingsDep) -> str:
    return render_form(settings)


@app.post("/submit", response_class=HTMLResponse)
def submit(
    settings: SettingsDep,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    company: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
    budget: Annotated[str, Form()] = "unknown",
    message: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Validates the demo form and hands the lead to the n8n webhook."""
    try:
        lead = Lead(
            name=name, email=email, company=company, role=role, budget=budget, message=message
        )
    except ValidationError as exc:
        fields = sorted({str(err["loc"][0]) for err in exc.errors() if err["loc"]})
        notice = "Please check: " + ", ".join(fields)
        return HTMLResponse(render_form(settings, notice, is_error=True), status_code=422)

    headers = {}
    if settings.n8n_webhook_secret:
        headers["X-Webhook-Secret"] = settings.n8n_webhook_secret.get_secret_value()
    try:
        response = httpx.post(
            settings.n8n_webhook_url, json=lead.model_dump(), headers=headers, timeout=10
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("forwarding lead to n8n failed: %s", exc)
        notice = "We could not submit your request right now. Please try again later."
        return HTMLResponse(render_form(settings, notice, is_error=True), status_code=502)

    return HTMLResponse(render_form(settings, "Thanks! We'll get back to you shortly."))


def is_resume_url(url: str, public_url: str) -> bool:
    target, allowed = urlsplit(url), urlsplit(public_url)
    return (
        target.scheme == allowed.scheme
        and target.netloc == allowed.netloc
        and target.path.startswith("/webhook-waiting/")
    )


@app.get("/approve", response_class=HTMLResponse)
def approve_page(
    settings: SettingsDep,
    decision: Literal["approve", "reject"],
    token: uuid.UUID,
    resume: str,
) -> HTMLResponse:
    """Confirmation step for links in the operator approval email.

    Opening the link only shows this page, so mail scanners that prefetch links
    cannot approve anything. The button POSTs to n8n's signed resume URL.
    """
    if not is_resume_url(resume, settings.n8n_public_url):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown approval link")
    approve = decision == "approve"
    html = (
        APPROVE_TEMPLATE.replace("{{company}}", escape(settings.company_name))
        .replace("{{title}}", "Send this reply?" if approve else "Reject this lead?")
        .replace(
            "{{hint}}",
            "The drafted reply from the approval email will be sent to the lead."
            if approve
            else "No email will be sent and the lead will be marked as rejected.",
        )
        .replace("{{button}}", "Approve and send" if approve else "Reject")
        .replace("{{action}}", escape(resume, quote=True))
        .replace("{{decision}}", decision)
        .replace("{{token}}", str(token))
    )
    return HTMLResponse(html, headers=APPROVAL_HEADERS)
