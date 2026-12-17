from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.services.cycle_dates import CycleDatesInfo

StatusType = Literal["Not started", "In progress", "Blocked", "Done", "Dropped", "N/A", "Closed for this cycle"]
CycleGroupType = Literal["passed", "current", "next_cycle"]
CategoryType = Literal["Reach", "Target-Reach", "Target", "Likely"]
DeadlineType = Literal["Official", "Internal target", "Event", "Opening"]
SubmissionStatusType = Literal["Not yet", "Submitted", "Confirmed", "N/A"]
GradeValue = Literal["", "A*", "A", "B", "C", "D", "E", "U"]


# --- Milestones ---
class MilestoneCreate(BaseModel):
    college_id: str | None = None
    cycle: str = Field(default="target", max_length=32)
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=255)
    phase: str = Field(default="", max_length=128)
    is_gate: bool = False
    target_date: date | None = None
    pass_criteria: str = ""
    owner_code: str = Field(default="S", max_length=16)
    status: StatusType = "Not started"
    actual_date: date | None = None
    notes: str = ""
    sort_order: int = 0


class MilestoneUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phase: str | None = Field(default=None, max_length=128)
    is_gate: bool | None = None
    target_date: date | None = None
    pass_criteria: str | None = None
    owner_code: str | None = Field(default=None, max_length=16)
    status: StatusType | None = None
    actual_date: date | None = None
    notes: str | None = None
    sort_order: int | None = None


class MilestoneResponse(BaseModel):
    id: str
    student_id: str
    college_id: str | None = None
    cycle: str = "target"
    code: str
    name: str
    phase: str
    is_gate: bool
    target_date: date | None
    pass_criteria: str
    owner_code: str
    status: str
    actual_date: date | None
    notes: str
    sort_order: int
    days_left: int | None = None
    cycle_dates: CycleDatesInfo | None = None

    model_config = {"from_attributes": True}


# --- Tasks ---
class TaskCreate(BaseModel):
    college_id: str | None = None
    milestone_id: str | None = None
    cycle: str = Field(default="target", max_length=32)
    is_archived: bool = False
    number: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=255)
    sub_tasks: list[str] = Field(default_factory=list)
    owner_code: str = Field(default="S", max_length=16)
    start_date: date | None = None
    due_date: date | None = None
    official_deadline: date | None = None
    target_label: str = Field(default="Internal target", max_length=64)
    dependencies: str = ""
    effort_hours: float | None = Field(default=None, ge=0)
    status: StatusType = "Not started"
    percent_complete: int = Field(default=0, ge=0, le=100)
    notes: str = ""
    sort_order: int = 0


class TaskUpdate(BaseModel):
    college_id: str | None = None
    milestone_id: str | None = None
    cycle: str | None = Field(default=None, max_length=32)
    is_archived: bool | None = None
    number: str | None = Field(default=None, min_length=1, max_length=32)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    sub_tasks: list[str] | None = None
    owner_code: str | None = Field(default=None, max_length=16)
    start_date: date | None = None
    due_date: date | None = None
    official_deadline: date | None = None
    target_label: str | None = Field(default=None, max_length=64)
    dependencies: str | None = None
    effort_hours: float | None = Field(default=None, ge=0)
    status: StatusType | None = None
    percent_complete: int | None = Field(default=None, ge=0, le=100)
    notes: str | None = None
    sort_order: int | None = None


class TaskResponse(BaseModel):
    id: str
    student_id: str
    college_id: str | None = None
    milestone_id: str | None = None
    cycle: str = "target"
    is_archived: bool = False
    number: str
    title: str
    sub_tasks: list[str]
    owner_code: str
    start_date: date | None
    due_date: date | None
    official_deadline: date | None = None
    target_label: str = "Internal target"
    dependencies: str
    effort_hours: float | None
    status: str
    percent_complete: int
    notes: str
    sort_order: int
    days_left: int | None = None
    cycle_dates: CycleDatesInfo | None = None

    model_config = {"from_attributes": True}


# --- Deadlines ---
class DeadlineCreate(BaseModel):
    college_id: str | None = None
    school_name: str = Field(min_length=1, max_length=255)
    item: str = Field(min_length=1, max_length=255)
    due_date: date
    official_date: date | None = None
    expected_date: date | None = None
    source_tag: str = "Official"
    due_time: str | None = Field(default=None, max_length=16)
    source_timezone: str | None = Field(default=None, max_length=64)
    deadline_type: DeadlineType = "Official"
    is_verified: bool = False
    is_estimated: bool = False
    estimate_basis: str = ""
    cycle_group: CycleGroupType = "current"
    cycle: Literal["previous", "target"] = "target"
    source_url: str = ""
    source_title: str = ""
    confidence: float | None = None
    submission_status: SubmissionStatusType = "Not yet"
    confirmation_notes: str = ""
    reminders_enabled: bool = True


class DeadlineUpdate(BaseModel):
    college_id: str | None = None
    school_name: str | None = Field(default=None, min_length=1, max_length=255)
    item: str | None = Field(default=None, min_length=1, max_length=255)
    due_date: date | None = None
    official_date: date | None = None
    expected_date: date | None = None
    source_tag: str | None = None
    due_time: str | None = Field(default=None, max_length=16)
    source_timezone: str | None = Field(default=None, max_length=64)
    deadline_type: DeadlineType | None = None
    is_verified: bool | None = None
    is_estimated: bool | None = None
    estimate_basis: str | None = None
    cycle_group: CycleGroupType | None = None
    source_url: str | None = None
    submission_status: SubmissionStatusType | None = None
    confirmation_notes: str | None = None
    reminders_enabled: bool | None = None


class DeadlineResponse(BaseModel):
    id: str
    student_id: str
    college_id: str | None
    school_name: str
    item: str
    due_date: date
    official_date: date | None = None
    expected_date: date | None = None
    source_tag: str = "Official"
    due_time: str | None
    source_timezone: str | None
    deadline_type: str
    is_verified: bool
    is_estimated: bool = False
    estimate_basis: str = ""
    cycle_group: str = "current"
    cycle: str = "target"
    source_url: str = ""
    source_title: str = ""
    confidence: float | None = None
    submission_status: str
    confirmation_notes: str
    reminders_enabled: bool
    ist_datetime: str | None = None
    days_left: int = 0
    is_overdue: bool = False
    active_reminder_days: list[int] = Field(default_factory=list)
    cycle_dates: CycleDatesInfo | None = None

    model_config = {"from_attributes": True}


# --- Colleges ---
class CollegeCreate(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=255)
    short_name: str = Field(default="", max_length=64)
    country: str = Field(default="USA", max_length=128)
    official_domain: str = Field(default="", max_length=255)
    program: str = Field(default="", max_length=255)
    category: CategoryType = "Target"
    round: str = Field(default="RD", max_length=64)
    deadline_date: date | None = None
    application_status: str = Field(default="Not started", max_length=64)
    portfolio_status: str = Field(default="Not started", max_length=64)
    recommendations_status: str = Field(default="Not started", max_length=64)
    school_report_status: str = Field(default="Not started", max_length=64)
    test_scores_status: str = Field(default="Not started", max_length=64)
    requires_fafsa: bool = False
    requires_css: bool = False
    fafsa_status: str = Field(default="N/A", max_length=64)
    css_status: str = Field(default="N/A", max_length=64)
    portal_last_checked: date | None = None
    decision: str = Field(default="Pending", max_length=64)
    cost: float | None = Field(default=None, ge=0)
    merit: float | None = Field(default=None, ge=0)
    need_grant: float | None = Field(default=None, ge=0)
    credit_policy: str = ""
    credential_evaluation: str = ""
    notes: str = ""
    sort_order: int = 0


class CollegeUpdate(BaseModel):
    canonical_name: str | None = Field(default=None, min_length=1, max_length=255)
    short_name: str | None = Field(default=None, max_length=64)
    country: str | None = Field(default=None, max_length=128)
    official_domain: str | None = Field(default=None, max_length=255)
    program: str | None = Field(default=None, max_length=255)
    category: CategoryType | None = None
    round: str | None = Field(default=None, max_length=64)
    deadline_date: date | None = None
    application_status: str | None = Field(default=None, max_length=64)
    portfolio_status: str | None = Field(default=None, max_length=64)
    recommendations_status: str | None = Field(default=None, max_length=64)
    school_report_status: str | None = Field(default=None, max_length=64)
    test_scores_status: str | None = Field(default=None, max_length=64)
    requires_fafsa: bool | None = None
    requires_css: bool | None = None
    fafsa_status: str | None = Field(default=None, max_length=64)
    css_status: str | None = Field(default=None, max_length=64)
    portal_last_checked: date | None = None
    decision: str | None = Field(default=None, max_length=64)
    cost: float | None = Field(default=None, ge=0)
    merit: float | None = Field(default=None, ge=0)
    need_grant: float | None = Field(default=None, ge=0)
    credit_policy: str | None = None
    credential_evaluation: str | None = None
    notes: str | None = None
    sort_order: int | None = None


class CollegeResponse(BaseModel):
    id: str
    student_id: str
    canonical_name: str
    short_name: str
    country: str
    official_domain: str
    program: str
    category: str
    round: str
    deadline_date: date | None
    application_status: str
    portfolio_status: str
    recommendations_status: str
    school_report_status: str
    test_scores_status: str
    requires_fafsa: bool
    requires_css: bool
    fafsa_status: str
    css_status: str
    portal_last_checked: date | None
    decision: str
    cost: float | None
    cost_currency: str = "USD"
    cost_inr: float | None = None
    merit: float | None
    need_grant: float | None
    credit_policy: str
    credential_evaluation: str
    notes: str
    sort_order: int
    net_price: float | None = None
    net_price_display: str = "Awaiting offer"
    within_target: bool | None = None
    show_fafsa: bool = False
    show_css: bool = False
    cycle_dates: CycleDatesInfo | None = None

    model_config = {"from_attributes": True}


# --- Grades ---
class GradeCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    board: str = Field(default="", max_length=128)
    level: str = Field(default="A-Level", max_length=64)
    earlier_result: GradeValue = ""
    predicted: GradeValue = ""
    mock: GradeValue = ""
    final: GradeValue = ""
    notes: str = ""
    sort_order: int = 0


class GradeUpdate(BaseModel):
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    board: str | None = Field(default=None, max_length=128)
    level: str | None = Field(default=None, max_length=64)
    earlier_result: GradeValue | None = None
    predicted: GradeValue | None = None
    mock: GradeValue | None = None
    final: GradeValue | None = None
    notes: str | None = None
    sort_order: int | None = None


class GradeResponse(BaseModel):
    id: str
    student_id: str
    subject: str
    board: str
    level: str
    earlier_result: str
    predicted: str
    mock: str
    final: str
    notes: str
    sort_order: int
    change_vs_predicted: int | None = None

    model_config = {"from_attributes": True}


# --- Weekly Reviews ---
class WeeklyReviewCreate(BaseModel):
    college_id: str | None = None
    week_label: str = Field(min_length=1, max_length=64)
    week_start_date: date
    deadlines_checked: str = ""
    portfolio_vs_gate: str = ""
    essays: str = ""
    school_report_recs: str = ""
    aid_documents: str = ""
    portals: str = ""
    studies_wellbeing: str = ""
    decision: str = ""
    next_action_owner: str = Field(default="S", max_length=64)


class WeeklyReviewUpdate(BaseModel):
    college_id: str | None = None
    week_label: str | None = Field(default=None, min_length=1, max_length=64)
    week_start_date: date | None = None
    deadlines_checked: str | None = None
    portfolio_vs_gate: str | None = None
    essays: str | None = None
    school_report_recs: str | None = None
    aid_documents: str | None = None
    portals: str | None = None
    studies_wellbeing: str | None = None
    decision: str | None = None
    next_action_owner: str | None = Field(default=None, max_length=64)


class WeeklyReviewResponse(BaseModel):
    id: str
    student_id: str
    college_id: str | None = None
    week_label: str
    week_start_date: date
    deadlines_checked: str
    portfolio_vs_gate: str
    essays: str
    school_report_recs: str
    aid_documents: str
    portals: str
    studies_wellbeing: str
    decision: str
    next_action_owner: str
    cycle_dates: CycleDatesInfo | None = None

    model_config = {"from_attributes": True}


# --- Dashboard ---
class TrackerStats(BaseModel):
    tracker: str
    total: int
    done: int
    in_progress: int
    not_started: int
    blocked: int
    overdue: int
    due_in_14_days: int
    percent_done: float


class CollegeOutcomeSummary(BaseModel):
    total: int
    accepted: int
    rejected: int
    waitlisted: int
    deferred: int
    pending: int
    within_target_count: int
    awaiting_offer_count: int


class DashboardResponse(BaseModel):
    trackers: list[TrackerStats]
    college_outcomes: CollegeOutcomeSummary
