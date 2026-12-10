from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Registration allows Student, Parent, Counselor; Admin is privileged/assigned only
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="Student")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    # Approval lifecycle: pending -> approved -> revoked (existing rows default to approved)
    approval_status: Mapped[str] = mapped_column(String(16), nullable=False, default="approved")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    owned_students: Mapped[list[StudentProfile]] = relationship(
        back_populates="owner_user", cascade="all, delete-orphan"
    )
    access_grants: Mapped[list[StudentAccess]] = relationship(
        back_populates="user", foreign_keys="StudentAccess.user_id"
    )


class StudentProfile(Base):
    __tablename__ = "student_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    target_country: Mapped[str] = mapped_column(String(128), nullable=False, default="USA")
    target_course: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    degree_level: Mapped[str] = mapped_column(String(64), nullable=False, default="Undergraduate")
    intake: Mapped[str] = mapped_column(String(64), nullable=False, default="Fall 2027")
    curriculum: Mapped[str] = mapped_column(String(128), nullable=False, default="A-Levels")
    grades_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    test_scores: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    english_score: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    citizenship: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    budget_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    budget_currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD")
    # Separate year-one net price affordability target (never reuse budget_amount)
    year_one_net_price_target: Mapped[float | None] = mapped_column(Float, nullable=True)
    aid_needed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    custom_owner_codes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    owner_user: Mapped[User] = relationship(back_populates="owned_students")
    access_list: Mapped[list[StudentAccess]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    milestones: Mapped[list[Milestone]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    tasks: Mapped[list[Task]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    colleges: Mapped[list[College]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    deadlines: Mapped[list[Deadline]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    grades: Mapped[list[Grade]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    weekly_reviews: Mapped[list[WeeklyReview]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )


class StudentAccess(Base):
    __tablename__ = "student_access"
    __table_args__ = (
        UniqueConstraint("student_id", "invited_email", name="uq_student_access_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invited_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_code: Mapped[str] = mapped_column(String(16), nullable=False, default="S")
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    student: Mapped[StudentProfile] = relationship(back_populates="access_list")
    user: Mapped[User | None] = relationship(back_populates="access_grants", foreign_keys=[user_id])


class Milestone(Base):
    __tablename__ = "milestones"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cycle: Mapped[str] = mapped_column(String(32), nullable=False, default="target")
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phase: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    is_gate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    pass_criteria: Mapped[str] = mapped_column(Text, nullable=False, default="")
    owner_code: Mapped[str] = mapped_column(String(16), nullable=False, default="S")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Not started")
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    student: Mapped[StudentProfile] = relationship(back_populates="milestones")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    milestone_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cycle: Mapped[str] = mapped_column(String(32), nullable=False, default="target")
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    number: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    sub_tasks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    owner_code: Mapped[str] = mapped_column(String(16), nullable=False, default="S")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    official_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_label: Mapped[str] = mapped_column(String(64), nullable=False, default="Internal target")
    dependencies: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    effort_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Not started")
    percent_complete: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    student: Mapped[StudentProfile] = relationship(back_populates="tasks")


class College(Base):
    __tablename__ = "colleges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    country: Mapped[str] = mapped_column(String(128), nullable=False, default="USA")
    official_domain: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    program: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="Target")
    round: Mapped[str] = mapped_column(String(64), nullable=False, default="RD")
    deadline_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    application_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Not started")
    portfolio_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Not started")
    recommendations_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Not started")
    school_report_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Not started")
    test_scores_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Not started")
    requires_fafsa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_css: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fafsa_status: Mapped[str] = mapped_column(String(64), nullable=False, default="N/A")
    css_status: Mapped[str] = mapped_column(String(64), nullable=False, default="N/A")
    portal_last_checked: Mapped[date | None] = mapped_column(Date, nullable=True)
    decision: Mapped[str] = mapped_column(String(64), nullable=False, default="Pending")
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    merit: Mapped[float | None] = mapped_column(Float, nullable=True)
    need_grant: Mapped[float | None] = mapped_column(Float, nullable=True)
    credit_policy: Mapped[str] = mapped_column(Text, nullable=False, default="")
    credential_evaluation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    student: Mapped[StudentProfile] = relationship(back_populates="colleges")
    deadlines: Mapped[list[Deadline]] = relationship(back_populates="college")


class Deadline(Base):
    __tablename__ = "deadlines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    school_name: Mapped[str] = mapped_column(String(255), nullable=False)
    item: Mapped[str] = mapped_column(String(255), nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    official_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_tag: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Official"
    )
    # Optional time (HH:MM) and optional IANA timezone (e.g. America/Los_Angeles)
    due_time: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deadline_type: Mapped[str] = mapped_column(String(32), nullable=False, default="Official")
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estimate_basis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cycle_group: Mapped[str] = mapped_column(String(32), nullable=False, default="current")
    cycle: Mapped[str] = mapped_column(String(32), nullable=False, default="target")
    source_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    submission_status: Mapped[str] = mapped_column(String(32), nullable=False, default="Not yet")
    confirmation_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    student: Mapped[StudentProfile] = relationship(back_populates="deadlines")
    college: Mapped[College | None] = relationship(back_populates="deadlines")


class Grade(Base):
    __tablename__ = "grades"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    board: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    level: Mapped[str] = mapped_column(String(64), nullable=False, default="A-Level")
    earlier_result: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    predicted: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    mock: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    final: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    student: Mapped[StudentProfile] = relationship(back_populates="grades")


class WeeklyReview(Base):
    __tablename__ = "weekly_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    week_label: Mapped[str] = mapped_column(String(64), nullable=False)
    week_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    deadlines_checked: Mapped[str] = mapped_column(Text, nullable=False, default="")
    portfolio_vs_gate: Mapped[str] = mapped_column(Text, nullable=False, default="")
    essays: Mapped[str] = mapped_column(Text, nullable=False, default="")
    school_report_recs: Mapped[str] = mapped_column(Text, nullable=False, default="")
    aid_documents: Mapped[str] = mapped_column(Text, nullable=False, default="")
    portals: Mapped[str] = mapped_column(Text, nullable=False, default="")
    studies_wellbeing: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decision: Mapped[str] = mapped_column(Text, nullable=False, default="")
    next_action_owner: Mapped[str] = mapped_column(String(64), nullable=False, default="S")

    student: Mapped[StudentProfile] = relationship(back_populates="weekly_reviews")


class AIResearchRun(Base):
    __tablename__ = "ai_research_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    query_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    raw_response: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PendingApproval")
    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    facts: Mapped[list[AIResearchFact]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class AIResearchFact(Base):
    __tablename__ = "ai_research_facts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ai_research_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    college_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("colleges.id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    field_key: Mapped[str] = mapped_column(String(128), nullable=False)
    proposed_value: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="Not verified")
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False, default="Pending")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped[AIResearchRun] = relationship(back_populates="facts")


class AICache(Base):
    __tablename__ = "ai_cache"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    cache_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    response_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("deadline_id", "threshold_days", name="uq_notification_deadline_threshold"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deadline_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deadlines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    threshold_days: Mapped[int] = mapped_column(Integer, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class StudentFile(Base):
    __tablename__ = "student_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uploaded_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    storage_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="local")
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="document")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    actor_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class EmailLog(Base):
    __tablename__ = "email_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    email_type: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    target_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="failed")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
