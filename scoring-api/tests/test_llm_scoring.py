import json

import pytest

from app.models import Lead
from app.providers import LLMError
from app.scoring import parse_assessment, score_lead

LEAD = Lead(name="Jane Doe", email="jane@bigcorp.com", budget=">50k", message="Need a demo")


class FakeLLM:
    name = "fake:model"

    def __init__(self, output: str | Exception):
        self.output = output
        self.calls: list[dict] = []

    def complete(self, system: str, user: str, schema: dict) -> str:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


def assessment(**overrides) -> str:
    data = {
        "score": 82,
        "reasons": ["Large budget"],
        "reply_subject": "Hi",
        "reply_body": "Let's talk.",
    }
    return json.dumps(data | overrides)


def test_uses_model_assessment_and_derives_tier():
    llm = FakeLLM(assessment())
    result = score_lead(LEAD, llm, "Acme")
    assert (result.score, result.tier, result.provider) == (82, "hot", "fake:model")
    assert "<lead>" in llm.calls[0]["user"]
    assert "untrusted" in llm.calls[0]["system"]


def test_parse_tolerates_code_fences_and_clamps_score():
    raw = "```json\n" + assessment(score=140.4, reasons=[str(i) for i in range(9)]) + "\n```"
    parsed = parse_assessment(raw)
    assert parsed.score == 100
    assert len(parsed.reasons) == 5


@pytest.mark.parametrize(
    "raw",
    [
        "no json",
        "{broken",
        assessment(reply_body=""),
        assessment(score="high"),
        "[1, 2]",
        '{"score": NaN, "reasons": ["x"], "reply_subject": "s", "reply_body": "b"}',
        '{"score": Infinity, "reasons": ["x"], "reply_subject": "s", "reply_body": "b"}',
    ],
)
def test_parse_rejects_unusable_output(raw):
    with pytest.raises(LLMError):
        parse_assessment(raw)


@pytest.mark.parametrize("output", ["not json", LLMError("timeout")])
def test_falls_back_to_rules_and_says_so(output):
    result = score_lead(LEAD, FakeLLM(output), "Acme")
    assert result.provider == "rules (fallback from fake:model)"
    assert 0 <= result.score <= 100
