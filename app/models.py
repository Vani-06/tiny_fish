"""Typed request / event models (stage 1: input and profile)."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

NOT_STATED = "not stated"

INTEREST_TAGS = [
    "AI/ML", "Web", "Mobile", "Web3", "Security", "Design", "Data", "Cloud/DevOps",
    "IoT/Hardware", "FinTech", "HealthTech", "EdTech", "Sustainability", "Gaming", "Open Source",
]


class Profile(BaseModel):
    institution: str = "VIT Vellore"
    year_of_study: int = Field(2, ge=1, le=6)
    team_size: int = Field(3, ge=1, le=10)
    gender: Optional[Literal["female", "male", "non-binary", "prefer not to say"]] = None
    country: str = "India"


class ScanRequest(BaseModel):
    interests: list[str] = Field(default_factory=lambda: ["AI/ML"])
    extra_keywords: str = ""
    window_start: date = Field(default_factory=date.today)
    window_end: date = Field(default_factory=lambda: date.today() + timedelta(days=60))
    mode: Literal["any", "online", "hybrid", "on-site"] = "any"
    region: str = ""
    profile: Profile = Field(default_factory=Profile)
    sources: list[str] = Field(default_factory=lambda: ["devfolio", "unstop", "luma", "mlh", "hack2skill", "colleges"])
    include_closed: bool = True

    @field_validator("interests")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        v = [i.strip() for i in v if i and i.strip()]
        if not v:
            raise ValueError("choose at least one interest")
        return v

    @field_validator("window_end")
    @classmethod
    def _order(cls, v: date, info):
        start = info.data.get("window_start")
        if start and v < start:
            raise ValueError("window_end must be after window_start")
        return v


class SourceRef(BaseModel):
    platform: str
    url: str


class RawEvent(BaseModel):
    """What a source adapter extracts. Strings are kept as written; normalisation happens later."""
    platform: str
    source_url: str
    name: str
    organiser: str = NOT_STATED
    type_hint: str = ""
    start: str = ""          # free text or ISO
    end: str = ""
    deadline: str = ""
    mode: str = ""
    venue: str = ""
    eligibility_text: str = ""
    team_size: str = ""
    fee: str = ""
    prize: str = ""
    themes: list[str] = Field(default_factory=list)
    event_url: str = ""
    registration_url: str = ""
    page_text: str = ""      # evidence text used for eligibility / status checks
    status_hint: str = ""    # e.g. "open", "upcoming", "ended" as shown on the listing
    retrieved_at: str = ""


class Event(BaseModel):
    """Bounty output schema."""
    id: str
    event_name: str
    organiser: str = NOT_STATED
    type: Literal["hackathon", "workshop", "conference", "competition", "other"] = "hackathon"
    start_date: str = NOT_STATED
    end_date: str = NOT_STATED
    registration_deadline: str = NOT_STATED
    mode: str = NOT_STATED
    venue: str = NOT_STATED
    region: str = NOT_STATED
    eligibility_text: str = NOT_STATED
    eligibility_label: Literal["eligible", "likely eligible", "not eligible", "unclear"] = "unclear"
    eligibility_reason: str = ""
    team_size: str = NOT_STATED
    fee: str = NOT_STATED
    prize_pool: str = NOT_STATED
    themes: list[str] = Field(default_factory=list)
    event_url: str = ""
    registration_url: str = ""
    sources: list[SourceRef] = Field(default_factory=list)
    retrieved_at: str = ""
    status: Literal["open", "closed", "cancelled", "unverified"] = "unverified"
    status_reason: str = ""
    verified_at: str = ""
    days_left: Optional[int] = None
    score: float = 0
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    rank_reason: str = ""
    page_text: str = Field(default="", exclude=True)
    status_hint: str = Field(default="", exclude=True)
