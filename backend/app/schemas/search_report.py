from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.services.cycle_dates import CycleDatesInfo

SearchSectionName = Literal[
    "overview",
    "eligibility",
    "requirements",
    "deadlines",
    "cost",
    "scholarships",
    "financial_aid",
    "how_to_apply",
]

SectionStatus = Literal["DONE", "PARTIAL", "NOT_PUBLISHED", "ERROR"]
ProgramCheckStatus = Literal["offered", "not_offered", "could_not_verify"]
DateFactType = Literal[
    "application_deadline",
    "test_registration",
    "test_date",
    "scholarship_deadline",
    "aid_deadline",
    "term_start",
]

ALL_SECTIONS: list[SearchSectionName] = [
    "overview",
    "eligibility",
    "requirements",
    "deadlines",
    "cost",
    "scholarships",
    "financial_aid",
    "how_to_apply",
]


class SearchSectionRequest(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=255)
    short_name: str = Field(default="", max_length=64)
    country: str = Field(default="USA", max_length=128)
    official_domain: str = Field(default="", max_length=255)
    course: str = Field(min_length=1, max_length=255)
    degree_level: str = Field(default="Undergraduate", max_length=64)
    intake: str = Field(default="Fall 2027", max_length=64)
    citizenship: str = Field(default="", max_length=128)
    curriculum: str = Field(default="A-Levels", max_length=128)
    grades_summary: str = Field(default="")
    section: SearchSectionName
    refresh: bool = False


class SearchReportItem(BaseModel):
    label: str
    value: str
    status: Literal["Official", "Expected", "Unofficial", "Not found"] = "Unofficial"
    source_url: str = ""
    source_title: str = ""
    official_page_to_check: str = ""
    academic_year: str = ""
    last_checked_at: datetime
    verification_status: Literal["Verified", "Not verified"] = "Not verified"
    evidence: str = ""
    cycle: Literal["previous", "target"] = "target"
    confidence: float | None = None
    # Optional structured fields for deadlines / cost / scholarships / test sittings
    date_type: DateFactType | None = None
    due_date: str | None = None
    official_date: str | None = None
    expected_date: str | None = None
    sitting_start: str | None = None
    sitting_end: str | None = None
    registration_deadline: str | None = None
    registration_time: str | None = None
    registration_timezone: str | None = None
    registration_source_url: str | None = None
    registration_verified: bool | None = None
    registration_lookup_error: str | None = None
    results_date: str | None = None
    scores_auto_sent: bool | None = None
    scores_required_before_submission: bool | None = None
    region_scope: str = ""
    region_applicable: bool | None = None
    source_tag: str = "Unofficial / Unconfirmed"
    due_time: str | None = None
    source_timezone: str | None = None
    ist_datetime: str | None = None
    is_estimated: bool = False
    estimate_basis: str = ""
    cycle_group: Literal["passed", "current", "next_cycle"] = "current"
    currency: str | None = None
    amount_original: float | None = None
    amount_inr: float | None = None
    exchange_rate_info: str | None = None
    international_allowed: str | None = None
    cycle_dates: CycleDatesInfo | None = None


class SearchSectionResponse(BaseModel):
    section: SearchSectionName
    provider: str
    model: str
    cached: bool = False
    section_status: SectionStatus = "DONE"
    error_reason: str = ""
    items: list[SearchReportItem] = Field(default_factory=list)
    summary_note: str = ""
    tokens_used: int | None = None
    sources: list[str] = Field(default_factory=list)


class ProgramCheckRequest(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=255)
    short_name: str = Field(default="", max_length=64)
    country: str = Field(default="USA", max_length=128)
    official_domain: str = Field(default="", max_length=255)
    course: str = Field(min_length=1, max_length=255)
    degree_level: str = Field(default="Undergraduate", max_length=64)
    intake: str = Field(default="Fall 2027", max_length=64)


class ProgramCheckResponse(BaseModel):
    status: ProgramCheckStatus
    canonical_program: str = ""
    closest_programs: list[str] = Field(default_factory=list)
    source_url: str = ""
    evidence: str = ""
    reason: str = ""
    provider: str = ""
    model: str = ""
    tokens_used: int | None = None


class SearchAllRequest(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=255)
    short_name: str = Field(default="", max_length=64)
    country: str = Field(default="USA", max_length=128)
    official_domain: str = Field(default="", max_length=255)
    course: str = Field(min_length=1, max_length=255)
    degree_level: str = Field(default="Undergraduate", max_length=64)
    intake: str = Field(default="Fall 2027", max_length=64)
    citizenship: str = Field(default="", max_length=128)
    curriculum: str = Field(default="A-Levels", max_length=128)
    grades_summary: str = Field(default="")
    refresh: bool = False


class SearchAllResponse(BaseModel):
    provider: str
    model: str
    sections: dict[SearchSectionName, SearchSectionResponse]
    tokens_used: int | None = None
    sources: list[str] = Field(default_factory=list)


class AddToTrackerPreviewItem(BaseModel):
    kind: Literal["college", "milestone", "deadline", "task", "reminder"]
    title: str
    detail: str
    is_duplicate: bool = False


class AddToTrackerRequest(BaseModel):
    canonical_name: str
    short_name: str = ""
    country: str = "USA"
    official_domain: str = ""
    program: str = ""
    cost_year_one: float | None = None
    cost_currency: str | None = None
    deadlines: list[dict] = Field(default_factory=list)
    tasks: list[dict] = Field(default_factory=list)
    milestones: list[dict] = Field(default_factory=list)
    requirements_items: list[dict] = Field(default_factory=list)
    how_to_apply_items: list[dict] = Field(default_factory=list)
    scholarships_items: list[dict] = Field(default_factory=list)
    financial_aid_items: list[dict] = Field(default_factory=list)
    section_statuses: dict[str, str] = Field(default_factory=dict)
    internal_lead_days: int = Field(default=14, ge=0, le=90)
    confirm_estimated: bool = False
    generate_full_milestones: bool = False
    owner_code: str = "S"
    preview_only: bool = True


class AddToTrackerResponse(BaseModel):
    preview_only: bool
    college_id: str | None = None
    items: list[AddToTrackerPreviewItem]
    created_college: bool = False
    created_milestones: int = 0
    created_deadlines: int = 0
    created_tasks: int = 0
    created_reminders: int = 0
    skipped_duplicates: int = 0
    needs_recheck_count: int = 0
