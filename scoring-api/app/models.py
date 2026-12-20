from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Tier = Literal["hot", "warm", "cold"]
BudgetRange = Literal["unknown", "<5k", "5k-20k", "20k-50k", ">50k"]


class Lead(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    company: str = Field(default="", max_length=120)
    role: str = Field(default="", max_length=120)
    budget: BudgetRange = "unknown"
    message: str = Field(min_length=1, max_length=4000)


class ScoreAssessment(BaseModel):
    score: int = Field(ge=0, le=100)
    reasons: list[str] = Field(min_length=1, max_length=5)
    reply_subject: str = Field(min_length=1, max_length=200)
    reply_body: str = Field(min_length=1, max_length=4000)


class ScoreResult(ScoreAssessment):
    lead: Lead
    tier: Tier
    provider: str


def tier_for(score: int) -> Tier:
    if score >= 70:
        return "hot"
    if score >= 40:
        return "warm"
    return "cold"
