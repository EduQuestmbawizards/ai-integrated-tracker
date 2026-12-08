from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FactCategory = Literal[
    "deadline",
    "eligibility",
    "tests",
    "essays",
    "portfolio",
    "recommendations",
    "fees",
    "scholarships",
    "credit_policy",
]


class UniversityCandidate(BaseModel):
    canonical_name: str
    short_name: str
    country: str
    official_domain: str


class ResolveUniversityRequest(BaseModel):
    query: str = Field(min_length=1, max_length=255)
    country_hint: str = Field(default="", max_length=128)


class ResolveUniversityResponse(BaseModel):
    query: str
    requires_confirmation: bool = True
    exact_match: bool = False
    candidates: list[UniversityCandidate]


class AIExtractedFact(BaseModel):
    category: FactCategory
    field_key: str = Field(min_length=1, max_length=128)
    proposed_value: str = Field(min_length=1)
    source_url: str = Field(default="")


class AIResearchStructuredOutput(BaseModel):
    facts: list[AIExtractedFact] = Field(default_factory=list)


class ResearchRequest(BaseModel):
    college_id: str
    program: str = Field(default="", max_length=255)
    degree_level: str = Field(default="Undergraduate", max_length=64)
    intake: str = Field(default="Fall 2027", max_length=64)
    applicant_type: str = Field(default="International", max_length=64)
    refresh: bool = False


class AIResearchFactResponse(BaseModel):
    id: str
    run_id: str
    college_id: str | None
    category: str
    field_key: str
    proposed_value: str
    source_url: str
    last_checked_at: datetime
    verification_status: str
    approval_status: str
    applied_at: datetime | None

    model_config = {"from_attributes": True}


class AIResearchRunResponse(BaseModel):
    id: str
    student_id: str
    college_id: str | None
    provider: str
    model: str
    status: str
    created_at: datetime
    cached: bool = False
    facts: list[AIResearchFactResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ApproveFactsRequest(BaseModel):
    approved_fact_ids: list[str] = Field(default_factory=list)
    rejected_fact_ids: list[str] = Field(default_factory=list)
