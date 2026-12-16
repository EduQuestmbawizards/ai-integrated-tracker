import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Permission, require_student_permission
from app.db.session import get_db
from app.models.models import (
    College,
    Deadline,
    Grade,
    Milestone,
    StudentProfile,
    Task,
    User,
    WeeklyReview,
)
from app.schemas.tracker import (
    CollegeCreate,
    CollegeOutcomeSummary,
    CollegeResponse,
    CollegeUpdate,
    DashboardResponse,
    DeadlineCreate,
    DeadlineResponse,
    DeadlineUpdate,
    GradeCreate,
    GradeResponse,
    GradeUpdate,
    MilestoneCreate,
    MilestoneResponse,
    MilestoneUpdate,
    TaskCreate,
    TaskResponse,
    TaskUpdate,
    TrackerStats,
    WeeklyReviewCreate,
    WeeklyReviewResponse,
    WeeklyReviewUpdate,
)
from app.services.calculations import (
    IST_ZONE,
    compute_days_left,
    compute_deadline_timing,
    compute_grade_change,
    compute_net_price,
    compute_percent_done,
    compute_within_target,
    is_css_applicable,
    is_fafsa_applicable,
)
from app.services.cycle_dates import CycleDatesInfo, build_cycle_dates_pair

router = APIRouter(prefix="/api/students/{student_id}", tags=["tracker"])


STATUS_PERCENT_MAP: dict[str, int] = {
    "Not started": 0,
    "In progress": 50,
    "Blocked": 25,
    "Done": 100,
    "Dropped": 0,
    "Closed for this cycle": 0,
}


def natural_wbs_sort_key(number: str) -> tuple:
    parts = re.split(r"(\d+)", (number or "").strip())
    return tuple((0, int(p)) if p.isdigit() else (1, p.lower()) for p in parts if p)


def _validate_college_id(student_id: str, college_id: str | None, db: Session) -> str | None:
    if college_id is None or college_id.strip() == "":
        return None
    cid = college_id.strip()
    if cid == "general":
        return "general"
    col = db.get(College, cid)
    if not col or col.student_id != student_id:
        raise HTTPException(status_code=404, detail="College not found")
    return cid


def _apply_college_filter(stmt, col_attr, cid: str | None):
    if cid is None:
        return stmt
    if cid == "general":
        return stmt.where(col_attr.is_(None))
    return stmt.where(col_attr == cid)


def _college_cycle_dates_map(student: StudentProfile, db: Session) -> dict[str | None, CycleDatesInfo]:
    deadlines = db.scalars(
        select(Deadline).where(Deadline.student_id == student.id).order_by(Deadline.due_date)
    ).all()
    by_col: dict[str | None, list[Deadline]] = {}
    for d in deadlines:
        by_col.setdefault(d.college_id, []).append(d)

    out: dict[str | None, CycleDatesInfo] = {}
    for cid, d_list in by_col.items():
        prev_d: date | None = None
        up_off: date | None = None
        up_exp: date | None = None
        up_ver = False
        up_reason = ""
        up_time: str | None = None
        up_tz: str | None = None
        rem_en = True
        sub_st = "Not yet"
        up_src_url = ""
        up_src_tag = ""

        for d in d_list:
            if d.cycle == "previous" or d.cycle_group == "passed":
                if prev_d is None:
                    prev_d = d.official_date or d.due_date
                    if not up_src_url and d.source_url:
                        up_src_url = d.source_url
            else:
                if not d.is_estimated and up_off is None:
                    up_off = d.official_date or d.due_date
                    up_ver = d.is_verified
                    up_time = d.due_time
                    up_tz = d.source_timezone
                    rem_en = d.reminders_enabled
                    sub_st = d.submission_status
                    up_src_url = d.source_url
                    up_src_tag = d.source_tag
                elif d.is_estimated and up_exp is None:
                    up_exp = d.expected_date or d.due_date
                    up_reason = d.estimate_basis
                    if up_off is None:
                        up_time = d.due_time
                        up_tz = d.source_timezone
                        rem_en = d.reminders_enabled
                        sub_st = d.submission_status
                        up_src_url = d.source_url
                        up_src_tag = d.source_tag
        out[cid] = build_cycle_dates_pair(
            intake=student.intake,
            previous_date=prev_d,
            upcoming_official_date=up_off,
            upcoming_expected_date=up_exp,
            upcoming_is_verified=up_ver,
            upcoming_reason=up_reason,
            due_time=up_time,
            source_timezone=up_tz,
            reminders_enabled=rem_en,
            submission_status=sub_st,
            source_url=up_src_url,
            source_tag=up_src_tag,
        )
    return out


def _empty_cycle_dates(student: StudentProfile) -> CycleDatesInfo:
    return build_cycle_dates_pair(intake=student.intake)


def _serialize_milestone(
    m: Milestone,
    student: StudentProfile | None = None,
    cd_map: dict[str | None, CycleDatesInfo] | None = None,
) -> MilestoneResponse:
    r = MilestoneResponse.model_validate(m)
    r.days_left = compute_days_left(m.target_date)
    if cd_map is not None and m.college_id in cd_map:
        r.cycle_dates = cd_map[m.college_id]
    elif student is not None:
        r.cycle_dates = _empty_cycle_dates(student)
    return r


def _serialize_task(
    t: Task,
    student: StudentProfile | None = None,
    cd_map: dict[str | None, CycleDatesInfo] | None = None,
) -> TaskResponse:
    r = TaskResponse.model_validate(t)
    r.days_left = compute_days_left(t.due_date)
    if cd_map is not None and t.college_id in cd_map:
        r.cycle_dates = cd_map[t.college_id]
    elif student is not None:
        r.cycle_dates = _empty_cycle_dates(student)
    return r


def _serialize_deadline(
    d: Deadline,
    student: StudentProfile | None = None,
) -> DeadlineResponse:
    r = DeadlineResponse.model_validate(d)
    is_prev = d.cycle == "previous" or d.cycle_group == "passed"
    ist_str, is_overdue, days_left = compute_deadline_timing(d.due_date, d.due_time, d.source_timezone)
    r.ist_datetime = ist_str
    if is_prev:
        # Never show previous-cycle dates as Overdue or compute negative days left
        r.is_overdue = False
        r.days_left = 0
        r.active_reminder_days = []
    else:
        r.is_overdue = is_overdue
        r.days_left = days_left
        if d.reminders_enabled and d.submission_status == "Not yet":
            r.active_reminder_days = [t for t in (30, 14, 7, 2) if 0 <= days_left <= t]
        else:
            r.active_reminder_days = []
    if student is not None:
        r.cycle_dates = build_cycle_dates_pair(
            intake=student.intake,
            previous_date=(d.official_date or d.due_date) if is_prev else None,
            upcoming_official_date=(
                (d.official_date or d.due_date) if (not is_prev and not d.is_estimated) else None
            ),
            upcoming_expected_date=((d.expected_date or d.due_date) if (not is_prev and d.is_estimated) else None),
            upcoming_is_verified=d.is_verified,
            upcoming_reason=d.estimate_basis,
            due_time=d.due_time,
            source_timezone=d.source_timezone,
            reminders_enabled=d.reminders_enabled,
            submission_status=d.submission_status,
            source_url=d.source_url,
            source_tag=d.source_tag,
        )
    return r


_COUNTRY_DEFAULT_CURRENCY = {
    "china": "CNY",
    "uk": "GBP",
    "united kingdom": "GBP",
    "india": "INR",
    "germany": "EUR",
    "france": "EUR",
    "netherlands": "EUR",
    "italy": "EUR",
    "spain": "EUR",
    "ireland": "EUR",
    "australia": "AUD",
    "canada": "CAD",
    "singapore": "SGD",
    "japan": "JPY",
    "usa": "USD",
    "united states": "USD",
}
_FX_TO_INR = {
    "INR": 1.0,
    "USD": 85.0,
    "GBP": 108.0,
    "CNY": 11.7,
    "RMB": 11.7,
    "EUR": 90.0,
    "AUD": 54.0,
    "CAD": 60.0,
    "SGD": 63.0,
    "JPY": 0.56,
}


def _infer_college_currency(c: College) -> str:
    m = re.search(r"\[CURRENCY:([A-Z]{3})\]", c.notes or "")
    if m:
        return "CNY" if m.group(1) == "RMB" else m.group(1)
    return _COUNTRY_DEFAULT_CURRENCY.get((c.country or "").strip().lower(), "USD")


def _serialize_college(
    c: College,
    student: StudentProfile,
    cd_map: dict[str | None, CycleDatesInfo] | None = None,
) -> CollegeResponse:
    r = CollegeResponse.model_validate(c)
    cur = _infer_college_currency(c)
    r.cost_currency = cur
    if c.cost is not None and cur in _FX_TO_INR:
        r.cost_inr = round(c.cost * _FX_TO_INR[cur], 2)
    net_price = compute_net_price(c.cost, c.merit, c.need_grant)
    r.net_price = net_price
    r.net_price_display = f"{cur} {net_price:,.2f}" if net_price is not None else "Awaiting offer"
    r.within_target = compute_within_target(net_price, student.year_one_net_price_target)
    r.show_fafsa = is_fafsa_applicable(c.requires_fafsa, student.citizenship)
    r.show_css = is_css_applicable(c.requires_css, student.aid_needed)
    if cd_map is not None and c.id in cd_map:
        r.cycle_dates = cd_map[c.id]
    else:
        r.cycle_dates = build_cycle_dates_pair(
            intake=student.intake,
            upcoming_official_date=c.deadline_date,
        )
    return r


def _serialize_grade(g: Grade) -> GradeResponse:
    r = GradeResponse.model_validate(g)
    r.change_vs_predicted = compute_grade_change(g.predicted, g.final)
    return r


# --- Dashboard ---
@router.get("/dashboard", response_model=DashboardResponse)
def get_dashboard(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> DashboardResponse:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    today = datetime.now(IST_ZONE).date()

    milestones = db.scalars(
        _apply_college_filter(
            select(Milestone).where(Milestone.student_id == student.id), Milestone.college_id, cid
        )
    ).all()
    tasks = db.scalars(
        _apply_college_filter(select(Task).where(Task.student_id == student.id), Task.college_id, cid)
    ).all()
    deadlines = db.scalars(
        _apply_college_filter(select(Deadline).where(Deadline.student_id == student.id), Deadline.college_id, cid)
    ).all()
    colleges_stmt = select(College).where(College.student_id == student.id)
    if cid == "general":
        colleges_stmt = colleges_stmt.where(College.id == "__none__")
    elif cid is not None:
        colleges_stmt = colleges_stmt.where(College.id == cid)
    colleges = db.scalars(colleges_stmt).all()

    # Milestones stats (exclude Dropped)
    m_active = [m for m in milestones if m.status != "Dropped"]
    m_done = sum(1 for m in m_active if m.status == "Done")
    m_in_prog = sum(1 for m in m_active if m.status == "In progress")
    m_not_started = sum(1 for m in m_active if m.status == "Not started")
    m_blocked = sum(1 for m in m_active if m.status == "Blocked")
    m_overdue = sum(1 for m in m_active if m.status != "Done" and m.target_date and m.target_date < today)
    m_due_14 = sum(
        1 for m in m_active if m.status != "Done" and m.target_date and 0 <= (m.target_date - today).days <= 14
    )

    # Tasks stats (exclude Dropped, Closed for this cycle, and archived previous-cycle tasks)
    t_active = [
        t
        for t in tasks
        if not t.is_archived and t.cycle != "previous" and t.status not in ("Dropped", "Closed for this cycle")
    ]
    t_done = sum(1 for t in t_active if t.status == "Done")
    t_in_prog = sum(1 for t in t_active if t.status == "In progress")
    t_not_started = sum(1 for t in t_active if t.status == "Not started")
    t_blocked = sum(1 for t in t_active if t.status == "Blocked")
    t_overdue = sum(1 for t in t_active if t.status != "Done" and t.due_date and t.due_date < today)
    t_due_14 = sum(
        1 for t in t_active if t.status != "Done" and t.due_date and 0 <= (t.due_date - today).days <= 14
    )

    # Deadlines stats (exclude N/A and previous-cycle records from Overdue)
    now_utc = datetime.now(timezone.utc)
    d_active = [
        d
        for d in deadlines
        if d.submission_status != "N/A" and d.cycle != "previous" and d.cycle_group != "passed"
    ]
    d_done = sum(1 for d in d_active if d.submission_status in ("Submitted", "Confirmed"))
    d_not_started = sum(1 for d in d_active if d.submission_status == "Not yet")
    d_overdue = 0
    d_due_14 = 0
    for d in d_active:
        if d.submission_status in ("Submitted", "Confirmed"):
            continue
        _, is_ov, dl = compute_deadline_timing(d.due_date, d.due_time, d.source_timezone, now_utc)
        if is_ov:
            d_overdue += 1
        elif 0 <= dl <= 14:
            d_due_14 += 1

    # Colleges stats (exclude N/A / Dropped)
    c_active = [c for c in colleges if c.application_status not in ("Dropped", "N/A")]
    c_done = sum(1 for c in c_active if c.application_status in ("Submitted", "Confirmed", "Done"))
    c_in_prog = sum(1 for c in c_active if c.application_status == "In progress")
    c_not_started = sum(1 for c in c_active if c.application_status == "Not started")
    c_blocked = sum(1 for c in c_active if c.application_status == "Blocked")
    c_overdue = sum(
        1
        for c in c_active
        if c.application_status not in ("Submitted", "Confirmed", "Done")
        and c.deadline_date
        and c.deadline_date < today
    )
    c_due_14 = sum(
        1
        for c in c_active
        if c.application_status not in ("Submitted", "Confirmed", "Done")
        and c.deadline_date
        and 0 <= (c.deadline_date - today).days <= 14
    )

    # College outcomes
    accepted = sum(1 for c in colleges if c.decision.lower() == "accepted")
    rejected = sum(1 for c in colleges if c.decision.lower() == "rejected")
    waitlisted = sum(1 for c in colleges if c.decision.lower() == "waitlisted")
    deferred = sum(1 for c in colleges if c.decision.lower() == "deferred")
    pending = len(colleges) - (accepted + rejected + waitlisted + deferred)

    within_target_count = 0
    awaiting_offer_count = 0
    for c in colleges:
        np = compute_net_price(c.cost, c.merit, c.need_grant)
        if np is None:
            awaiting_offer_count += 1
        elif compute_within_target(np, student.year_one_net_price_target) is True:
            within_target_count += 1

    return DashboardResponse(
        trackers=[
            TrackerStats(
                tracker="Milestones",
                total=len(milestones),
                done=m_done,
                in_progress=m_in_prog,
                not_started=m_not_started,
                blocked=m_blocked,
                overdue=m_overdue,
                due_in_14_days=m_due_14,
                percent_done=compute_percent_done(m_done, len(m_active)),
            ),
            TrackerStats(
                tracker="Tasks",
                total=len(tasks),
                done=t_done,
                in_progress=t_in_prog,
                not_started=t_not_started,
                blocked=t_blocked,
                overdue=t_overdue,
                due_in_14_days=t_due_14,
                percent_done=compute_percent_done(t_done, len(t_active)),
            ),
            TrackerStats(
                tracker="Deadlines",
                total=len(deadlines),
                done=d_done,
                in_progress=0,
                not_started=d_not_started,
                blocked=0,
                overdue=d_overdue,
                due_in_14_days=d_due_14,
                percent_done=compute_percent_done(d_done, len(d_active)),
            ),
            TrackerStats(
                tracker="Colleges",
                total=len(colleges),
                done=c_done,
                in_progress=c_in_prog,
                not_started=c_not_started,
                blocked=c_blocked,
                overdue=c_overdue,
                due_in_14_days=c_due_14,
                percent_done=compute_percent_done(c_done, len(c_active)),
            ),
        ],
        college_outcomes=CollegeOutcomeSummary(
            total=len(colleges),
            accepted=accepted,
            rejected=rejected,
            waitlisted=waitlisted,
            deferred=deferred,
            pending=pending,
            within_target_count=within_target_count,
            awaiting_offer_count=awaiting_offer_count,
        ),
    )


# --- Milestones ---
@router.get("/milestones", response_model=list[MilestoneResponse])
def list_milestones(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[MilestoneResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    cd_map = _college_cycle_dates_map(student, db)
    rows = db.scalars(
        _apply_college_filter(
            select(Milestone).where(Milestone.student_id == student.id), Milestone.college_id, cid
        ).order_by(Milestone.sort_order, Milestone.target_date)
    ).all()
    return [_serialize_milestone(m, student, cd_map) for m in rows]


@router.post("/milestones", response_model=MilestoneResponse, status_code=status.HTTP_201_CREATED)
def create_milestone(
    payload: MilestoneCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> MilestoneResponse:
    student, _, _ = ctx
    m = Milestone(student_id=student.id, **payload.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return _serialize_milestone(m)


@router.patch("/milestones/{milestone_id}", response_model=MilestoneResponse)
def update_milestone(
    milestone_id: str,
    payload: MilestoneUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> MilestoneResponse:
    student, _, _ = ctx
    m = db.get(Milestone, milestone_id)
    if not m or m.student_id != student.id:
        raise HTTPException(status_code=404, detail="Milestone not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    db.refresh(m)
    return _serialize_milestone(m)


@router.delete("/milestones/{milestone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_milestone(
    milestone_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> None:
    student, _, _ = ctx
    m = db.get(Milestone, milestone_id)
    if not m or m.student_id != student.id:
        raise HTTPException(status_code=404, detail="Milestone not found")
    db.delete(m)
    db.commit()


# --- Tasks ---
@router.get("/tasks", response_model=list[TaskResponse])
def list_tasks(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[TaskResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    cd_map = _college_cycle_dates_map(student, db)
    rows = db.scalars(
        _apply_college_filter(select(Task).where(Task.student_id == student.id), Task.college_id, cid)
    ).all()
    rows_sorted = sorted(
        rows,
        key=lambda t: (t.college_id or "", t.sort_order, natural_wbs_sort_key(t.number)),
    )
    return [_serialize_task(t, student, cd_map) for t in rows_sorted]


@router.post("/tasks", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> TaskResponse:
    student, _, _ = ctx
    t = Task(student_id=student.id, **payload.model_dump())
    db.add(t)
    db.commit()
    db.refresh(t)
    return _serialize_task(t)


@router.patch("/tasks/{task_id}", response_model=TaskResponse)
def update_task(
    task_id: str,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> TaskResponse:
    student, _, _ = ctx
    t = db.get(Task, task_id)
    if not t or t.student_id != student.id:
        raise HTTPException(status_code=404, detail="Task not found")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and "percent_complete" not in data:
        data["percent_complete"] = STATUS_PERCENT_MAP.get(data["status"], t.percent_complete)
    for k, v in data.items():
        setattr(t, k, v)
    db.commit()
    db.refresh(t)
    return _serialize_task(t)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> None:
    student, _, _ = ctx
    t = db.get(Task, task_id)
    if not t or t.student_id != student.id:
        raise HTTPException(status_code=404, detail="Task not found")
    db.delete(t)
    db.commit()


# --- Deadlines ---
@router.get("/deadlines", response_model=list[DeadlineResponse])
def list_deadlines(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[DeadlineResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    rows = db.scalars(
        _apply_college_filter(
            select(Deadline).where(Deadline.student_id == student.id), Deadline.college_id, cid
        ).order_by(Deadline.due_date)
    ).all()
    return [_serialize_deadline(d, student) for d in rows]


@router.post("/deadlines", response_model=DeadlineResponse, status_code=status.HTTP_201_CREATED)
def create_deadline(
    payload: DeadlineCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> DeadlineResponse:
    student, _, _ = ctx
    d = Deadline(student_id=student.id, **payload.model_dump())
    db.add(d)
    db.commit()
    db.refresh(d)
    return _serialize_deadline(d)


@router.patch("/deadlines/{deadline_id}", response_model=DeadlineResponse)
def update_deadline(
    deadline_id: str,
    payload: DeadlineUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> DeadlineResponse:
    student, _, _ = ctx
    d = db.get(Deadline, deadline_id)
    if not d or d.student_id != student.id:
        raise HTTPException(status_code=404, detail="Deadline not found")
    data_patch = payload.model_dump(exclude_unset=True)
    for k, v in data_patch.items():
        setattr(d, k, v)
    if "due_date" in data_patch and "User edited" not in (d.confirmation_notes or ""):
        d.confirmation_notes = (
            f"{d.confirmation_notes} | User edited".strip(" |") if d.confirmation_notes else "User edited"
        )
    db.flush()
    from app.services.tracker_builder import sync_deadline_reminders

    sync_deadline_reminders(db, student.id, d)
    db.commit()
    db.refresh(d)
    return _serialize_deadline(d)


@router.delete("/deadlines/{deadline_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_deadline(
    deadline_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> None:
    student, _, _ = ctx
    d = db.get(Deadline, deadline_id)
    if not d or d.student_id != student.id:
        raise HTTPException(status_code=404, detail="Deadline not found")
    db.delete(d)
    db.commit()


# --- Colleges ---
@router.get("/colleges", response_model=list[CollegeResponse])
def list_colleges(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[CollegeResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    cd_map = _college_cycle_dates_map(student, db)
    stmt = select(College).where(College.student_id == student.id)
    if cid == "general":
        stmt = stmt.where(College.id == "__none__")
    elif cid is not None:
        stmt = stmt.where(College.id == cid)
    rows = db.scalars(stmt.order_by(College.sort_order, College.canonical_name)).all()
    return [_serialize_college(c, student, cd_map) for c in rows]


@router.post("/colleges", response_model=CollegeResponse, status_code=status.HTTP_201_CREATED)
def create_college(
    payload: CollegeCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> CollegeResponse:
    student, _, _ = ctx
    c = College(student_id=student.id, **payload.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return _serialize_college(c, student)


@router.patch("/colleges/{college_id}", response_model=CollegeResponse)
def update_college(
    college_id: str,
    payload: CollegeUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> CollegeResponse:
    student, _, _ = ctx
    c = db.get(College, college_id)
    if not c or c.student_id != student.id:
        raise HTTPException(status_code=404, detail="College not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return _serialize_college(c, student)


@router.delete("/colleges/{college_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_college(
    college_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> None:
    student, _, _ = ctx
    c = db.get(College, college_id)
    if not c or c.student_id != student.id:
        raise HTTPException(status_code=404, detail="College not found")
    db.delete(c)
    db.commit()


# --- Grades ---
@router.get("/grades", response_model=list[GradeResponse])
def list_grades(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[GradeResponse]:
    student, _, _ = ctx
    _validate_college_id(student.id, college_id, db)
    rows = db.scalars(
        select(Grade).where(Grade.student_id == student.id).order_by(Grade.sort_order, Grade.subject)
    ).all()
    return [_serialize_grade(g) for g in rows]


@router.post("/grades", response_model=GradeResponse, status_code=status.HTTP_201_CREATED)
def create_grade(
    payload: GradeCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> GradeResponse:
    student, _, _ = ctx
    g = Grade(student_id=student.id, **payload.model_dump())
    db.add(g)
    db.commit()
    db.refresh(g)
    return _serialize_grade(g)


@router.patch("/grades/{grade_id}", response_model=GradeResponse)
def update_grade(
    grade_id: str,
    payload: GradeUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> GradeResponse:
    student, _, _ = ctx
    g = db.get(Grade, grade_id)
    if not g or g.student_id != student.id:
        raise HTTPException(status_code=404, detail="Grade not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(g, k, v)
    db.commit()
    db.refresh(g)
    return _serialize_grade(g)


@router.delete("/grades/{grade_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_grade(
    grade_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> None:
    student, _, _ = ctx
    g = db.get(Grade, grade_id)
    if not g or g.student_id != student.id:
        raise HTTPException(status_code=404, detail="Grade not found")
    db.delete(g)
    db.commit()


# --- Weekly Reviews ---
@router.get("/weekly-reviews", response_model=list[WeeklyReviewResponse])
def list_weekly_reviews(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[WeeklyReviewResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    cd_map = _college_cycle_dates_map(student, db)
    rows = db.scalars(
        _apply_college_filter(
            select(WeeklyReview).where(WeeklyReview.student_id == student.id),
            WeeklyReview.college_id,
            cid,
        ).order_by(WeeklyReview.week_start_date.desc())
    ).all()
    out: list[WeeklyReviewResponse] = []
    for w in rows:
        wr = WeeklyReviewResponse.model_validate(w)
        wr.cycle_dates = cd_map.get(w.college_id) or _empty_cycle_dates(student)
        out.append(wr)
    return out


@router.post("/weekly-reviews", response_model=WeeklyReviewResponse, status_code=status.HTTP_201_CREATED)
def create_weekly_review(
    payload: WeeklyReviewCreate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> WeeklyReviewResponse:
    student, _, _ = ctx
    w = WeeklyReview(student_id=student.id, **payload.model_dump())
    db.add(w)
    db.commit()
    db.refresh(w)
    return WeeklyReviewResponse.model_validate(w)


@router.patch("/weekly-reviews/{review_id}", response_model=WeeklyReviewResponse)
def update_weekly_review(
    review_id: str,
    payload: WeeklyReviewUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> WeeklyReviewResponse:
    student, _, _ = ctx
    w = db.get(WeeklyReview, review_id)
    if not w or w.student_id != student.id:
        raise HTTPException(status_code=404, detail="Weekly review not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(w, k, v)
    db.commit()
    db.refresh(w)
    return WeeklyReviewResponse.model_validate(w)


@router.delete("/weekly-reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_weekly_review(
    review_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> None:
    student, _, _ = ctx
    w = db.get(WeeklyReview, review_id)
    if not w or w.student_id != student.id:
        raise HTTPException(status_code=404, detail="Weekly review not found")
    db.delete(w)
    db.commit()
