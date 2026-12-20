import pytest
from pydantic import ValidationError

from app.models import Lead, tier_for
from app.scoring import score_with_rules

COMPANY = "Acme Analytics"


def make_lead(**overrides) -> Lead:
    data = {
        "name": "Jane Doe",
        "email": "jane@bigcorp.com",
        "company": "BigCorp",
        "role": "Head of Data",
        "budget": "20k-50k",
        "message": "We need a demo and pricing for 40 analysts. Our timeline is this quarter.",
    }
    return Lead(**(data | overrides))


def test_qualified_lead_is_hot_with_reasons():
    result = score_with_rules(make_lead(), COMPANY)
    assert result.tier == "hot"
    assert result.score >= 70
    assert any("Budget" in r for r in result.reasons)
    assert result.reply_body.startswith("Hi Jane,")
    assert "call" in result.reply_body


def test_free_mail_and_vague_message_is_cold():
    lead = make_lead(email="joe@gmail.com", company="", role="", budget="unknown", message="hi")
    result = score_with_rules(lead, COMPANY)
    assert result.tier == "cold"
    assert result.reasons == ["Little qualifying information"]


def test_spam_is_pushed_to_the_bottom():
    lead = make_lead(message="We offer SEO services and backlinks http://a.x http://b.x http://c.x")
    result = score_with_rules(lead, COMPANY)
    assert result.score < 40
    assert "spam" in result.reasons[-1].lower()


def test_score_is_clamped():
    lead = make_lead(
        email="x@gmail.com",
        budget="unknown",
        role="",
        company="",
        message="crypto casino loan offer",
    )
    assert score_with_rules(lead, COMPANY).score == 0


@pytest.mark.parametrize(
    ("score", "tier"),
    [(0, "cold"), (39, "cold"), (40, "warm"), (69, "warm"), (70, "hot"), (100, "hot")],
)
def test_tier_boundaries(score, tier):
    assert tier_for(score) == tier


def test_lead_validation_rejects_bad_input():
    with pytest.raises(ValidationError):
        make_lead(email="not-an-email")
    with pytest.raises(ValidationError):
        make_lead(budget="a lot")
    with pytest.raises(ValidationError):
        Lead(name="A", email="a@b.com", message="x", unexpected="field")
