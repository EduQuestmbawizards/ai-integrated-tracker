from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import College, Deadline, Milestone, Notification, StudentProfile, Task
from app.schemas.search_report import (
    AddToTrackerPreviewItem,
    AddToTrackerRequest,
    AddToTrackerResponse,
)
from app.services.calculations import IST_ZONE, compute_deadline_timing
from app.services.cycle_dates import REMINDER_THRESHOLDS

_OPENING_KEYWORDS = ("open", "opens", "start date", "application start", "launch", "opens for")
_NON_DEADLINE_LABEL_KEYWORDS = (
    "admissions url",
    "official url",
    "program page",
    "website",
    "portal",
    "program title",
    "degree type",
    "duration",
    "campus",
    "location",
    "overview",
    "sop",
    "essay",
    "personal statement",
    "statement of purpose",
    "recommendation",
    "lor",
    "transcript",
    "resume",
    "cv",
    "tuition",
    "accommodation",
    "housing",
    "food",
    "insurance",
    "books",
    "travel",
    "fee waiver",
    "credential",
    "backlog",
    "gap",
)
_SCHOLARSHIP_EVIDENCE_CUES = (
    "scholarship",
    "award",
    "bursary",
    "fellowship",
    "merit",
    "funding",
    "grant",
    "studentship",
)


def _is_opening_item(label: str, date_type: str | None = None) -> bool:
    if (date_type or "").strip().lower() == "application_opening":
        return True
    low = (label or "").lower()
    return any(k in low for k in _OPENING_KEYWORDS)


def _is_non_deadline_item(d: dict[str, Any]) -> bool:
    sec = str(d.get("section") or "").strip().lower()
    if sec in ("overview", "cost"):
        return True
    lbl = str(d.get("label") or d.get("item") or "").strip()
    dt = str(d.get("date_type") or "").strip().lower()
    if _is_opening_item(lbl, dt):
        return True
    if dt in ("test_date", "test_registration"):
        return False
    low = lbl.lower()
    if any(k in low for k in _NON_DEADLINE_LABEL_KEYWORDS):
        return True
    if sec == "scholarships" or dt == "scholarship_deadline":
        ev_low = str(d.get("evidence") or "").lower()
        src_low = str(d.get("source_url") or "").lower()
        has_sch_cue = any(cue in ev_low for cue in _SCHOLARSHIP_EVIDENCE_CUES)
        has_gen_dl = any(
            k in ev_low
            for k in ("ucas", "equal consideration", "application deadline", "common app", "regular decision")
        )
        on_sch_url = any(k in src_low for k in ("scholarship", "bursar", "funding", "award"))
        if not ev_low.strip() or (has_gen_dl and not has_sch_cue) or (not on_sch_url and not has_sch_cue):
            return True
    return False


def _normalize_round_key(label: str, date_type: str | None = None) -> tuple[str, str]:
    """Return (kind_bucket, normalized_key) for deduplicating deadlines."""
    low = (label or "").lower()
    dt = (date_type or "").strip().lower()
    if dt == "test_registration" or (
        "registration" in low
        and any(t in low for t in ("tmua", "esat", "lnat", "ucat", "sat", "act", "gre", "gmat", "test"))
    ):
        test_name = _extract_test_name(label)
        return "test_registration", f"test_reg:{test_name.lower()}"
    if dt == "test_date" or any(t in low for t in ("tmua", "esat", "lnat", "ucat", "sitting")):
        return "test_date", f"test_date:{low}"
    if dt == "scholarship_deadline" or any(k in low for k in _SCHOLARSHIP_EVIDENCE_CUES):
        return "scholarship", f"sch:{low}"
    if dt == "aid_deadline" or any(k in low for k in ("fafsa", "css", "financial aid", "aid deadline")):
        return "aid", f"aid:{low}"
    app_kws = (
        "application deadline",
        "admission deadline",
        "ucas",
        "equal consideration",
        "regular decision",
        "early action",
        "early decision",
        "priority",
    )
    if dt == "application_deadline" or any(k in low for k in app_kws):
        if "early action" in low or re.search(r"\bea\b", low):
            return "application", "app:early_action"
        if "early decision" in low or re.search(r"\bed\b", low):
            return "application", "app:early_decision"
        if "priority" in low:
            return "application", "app:priority"
        return "application", "app:main"
    return "other", f"other:{low}"


def _extract_test_name(text: str) -> str:
    low = (text or "").lower()
    for name in ("TMUA", "ESAT", "LNAT", "UCAT", "SAT", "ACT", "GRE", "GMAT", "IELTS", "TOEFL", "DET"):
        if re.search(rf"\b{name.lower()}\b", low):
            return name
    return "Admission Test"


def _parse_iso_date(raw: Any) -> date | None:
    s = str(raw or "").strip().replace("\u2011", "-")
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def is_notification_due(notif: Notification, deadline: Deadline | None, ref_today: date) -> bool:
    """Return True only when a notification's scheduled date has arrived (or immediate alert)."""
    if deadline is None or notif.threshold_days == 0:
        return True
    scheduled_date = deadline.due_date - timedelta(days=notif.threshold_days)
    return ref_today >= scheduled_date


def sync_deadline_reminders(
    db: Session,
    student_id: str,
    deadline: Deadline,
    now_utc: datetime | None = None,
) -> int:
    """
    Synchronize Notification rows for a deadline using (30, 14, 7, 2) day thresholds.
    - Cancels (deletes) reminders if deadline is previous/passed, Opening, disabled, or Submitted/N/A.
    - Otherwise deletes stale notifications and creates matching active notifications.
    Returns count of active Notification rows created/present for this deadline.
    """
    ref_utc = now_utc or datetime.now(timezone.utc)
    existing = db.scalars(
        select(Notification).where(
            Notification.student_id == student_id,
            Notification.deadline_id == deadline.id,
        )
    ).all()

    is_cancelled = (
        not deadline.reminders_enabled
        or deadline.cycle == "previous"
        or deadline.cycle_group == "passed"
        or deadline.deadline_type in ("Opening", "Event")
        or deadline.submission_status in ("Submitted", "N/A")
        or deadline.submission_status != "Not yet"
    )
    if is_cancelled:
        for n in existing:
            db.delete(n)
        return 0

    ref_today = ref_utc.astimezone(IST_ZONE).date()
    _, _, days_left = compute_deadline_timing(
        deadline.due_date, deadline.due_time, deadline.source_timezone, ref_utc
    )
    if days_left < 0:
        for n in existing:
            db.delete(n)
        return 0

    valid_thresholds = {t for t in REMINDER_THRESHOLDS if (deadline.due_date - timedelta(days=t)) >= ref_today}
    if 0 <= days_left <= 7:
        valid_thresholds.add(0)
    existing_by_t: dict[int, Notification] = {}
    for n in existing:
        if n.threshold_days not in valid_thresholds:
            db.delete(n)
        else:
            existing_by_t[n.threshold_days] = n

    newly_created = 0
    for t in sorted(valid_thresholds, reverse=True):
        if t == 0:
            msg = (
                f"{deadline.school_name}: {deadline.item} — Due in {days_left} day(s) "
                f"(immediate alert, due {deadline.due_date.isoformat()})"
            )
        else:
            rem_date = deadline.due_date - timedelta(days=t)
            msg = (
                f"{deadline.school_name}: {deadline.item} — {t}-day reminder "
                f"scheduled for {rem_date.isoformat()} (due {deadline.due_date.isoformat()})"
            )
        if t in existing_by_t:
            existing_by_t[t].message = msg
        else:
            db.add(
                Notification(
                    student_id=student_id,
                    deadline_id=deadline.id,
                    threshold_days=t,
                    message=msg,
                )
            )
            newly_created += 1
    return newly_created


def _plan_milestones(
    short_label: str,
    canonical_name: str,
    app_deadline: date | None,
    test_reg_deadline: date | None,
    decision_date: date | None,
    aid_date: date | None,
    deposit_date: date | None,
    req_flags: dict[str, bool],
    today_d: date,
    scores_after_submission: bool = False,
    scores_results_date: date | None = None,
) -> list[dict[str, Any]]:
    """Deterministic M1..M12 planner. Never uses today + 90 fallback."""
    specs = [
        ("M1", "Research done", "Research", True, -60, True),
        ("M2", "Shortlist confirmed", "Planning", True, -52, True),
        ("M3", "Test scores ready", "Tests", False, -42, req_flags.get("tests", True)),
        ("M4", "Documents collected", "Documents", False, -35, True),
        ("M5", "LORs requested", "Recommendations", False, -30, req_flags.get("lors", True)),
        ("M6", "SOP / essay drafted", "Essays", False, -21, req_flags.get("essays", True)),
        ("M7", "Application form filled", "Application", False, -14, True),
        ("M8", "Fee paid / waiver", "Application", False, -7, req_flags.get("fee", True)),
        ("M9", "Submitted", "Application", True, 0, True),
        ("M10", "Decision", "Decision", False, None, True),
        ("M11", "Financial aid", "Financial Aid", False, None, True),
        ("M12", "Enrollment deposit", "Enrollment", False, None, True),
    ]

    out: list[dict[str, Any]] = []
    if app_deadline is None:
        for code, title, phase, is_gate, _, applicable in specs:
            m_target: date | None = None
            if code == "M10":
                m_target = decision_date
            elif code == "M11":
                m_target = aid_date
            elif code == "M12":
                m_target = deposit_date
            out.append(
                {
                    "code": code,
                    "name": f"{short_label}: {title}",
                    "phase": phase,
                    "is_gate": is_gate,
                    "target_date": m_target,
                    "status": "Not started" if applicable else "N/A",
                    "pass_criteria": (
                        f"{title} — Waiting for deadline"
                        if m_target is None
                        else f"{title} completed for {canonical_name}"
                    ),
                }
            )
        return out

    if app_deadline < today_d:
        for code, title, phase, is_gate, _, applicable in specs:
            out.append(
                {
                    "code": code,
                    "name": f"{short_label}: {title}",
                    "phase": phase,
                    "is_gate": is_gate,
                    "target_date": None,
                    "status": "Not started" if applicable else "N/A",
                    "pass_criteria": (f"{title} — Application deadline passed ({app_deadline}); check next round"),
                }
            )
        return out

    internal_submit_d = max(today_d, app_deadline - timedelta(days=3))
    total_days = (internal_submit_d - today_d).days
    app_days_left = (app_deadline - today_d).days
    tight_note = f" (Tight timeline: {app_days_left} days left)" if app_days_left < 60 else ""

    # Plan M1..M9 in dependency/priority order (LORs start early right after Shortlist confirmed)
    plan_order = ["M1", "M2", "M5", "M3", "M4", "M6", "M7", "M8", "M9"]
    offsets_by_code = {
        "M1": -60,
        "M2": -55,
        "M5": -50,
        "M3": -42,
        "M4": -35,
        "M6": -21,
        "M7": -14,
        "M8": -7,
        "M9": 0,
    }
    planned_dates: dict[str, date | None] = {}
    prev_target = today_d
    for code in plan_order:
        if code == "M3" and scores_after_submission:
            planned_dates[code] = scores_results_date
            continue
        offset_d = offsets_by_code[code]
        if total_days >= 60:
            t_d = max(today_d, internal_submit_d + timedelta(days=offset_d))
        else:
            ratio = (60 + offset_d) / 60.0
            t_d = today_d + timedelta(days=round(total_days * ratio))
        if code == "M3" and test_reg_deadline is not None and test_reg_deadline >= today_d:
            t_d = min(t_d, test_reg_deadline)
        t_d = max(prev_target, min(t_d, internal_submit_d))
        prev_target = t_d
        if code == "M9":
            t_d = internal_submit_d
        planned_dates[code] = t_d

    for code, title, phase, is_gate, _, applicable in specs:
        out_d: date | None = None
        extra_note = ""
        if code in planned_dates:
            out_d = planned_dates[code]
            if code == "M3" and scores_after_submission:
                extra_note = (
                    f"Results released {scores_results_date} (after submission; does not block submission)"
                    if scores_results_date
                    else "Results released after submission; does not block submission"
                )
            elif code == "M9":
                extra_note = (
                    f"Internal target: {internal_submit_d} (Official deadline: {app_deadline}){tight_note}"
                )
        else:
            if code == "M10":
                out_d = decision_date
            elif code == "M11":
                out_d = aid_date
            elif code == "M12":
                out_d = deposit_date

        criteria = (
            extra_note
            if extra_note
            else (
                f"{title} completed for {canonical_name}{tight_note}"
                if out_d is not None
                else f"{title} — Waiting for published date"
            )
        )
        out.append(
            {
                "code": code,
                "name": f"{short_label}: {title}",
                "phase": phase,
                "is_gate": is_gate,
                "target_date": out_d,
                "status": "Not started" if applicable else "N/A",
                "pass_criteria": criteria,
            }
        )
    return out


def _build_wbs_tasks(
    short_label: str,
    payload: AddToTrackerRequest,
    app_deadline: date | None,
    app_is_est: bool,
    valid_deadlines: list[dict[str, Any]],
    required_tests: list[dict[str, Any]],
    milestone_target_by_code: dict[str, date | None],
    today_d: date,
) -> list[dict[str, Any]]:
    lead_days = payload.internal_lead_days
    req_status = (payload.section_statuses.get("requirements") or "").upper()
    req_error = req_status == "ERROR"
    req_items = payload.requirements_items or []
    sch_items = payload.scholarships_items or []
    aid_items = payload.financial_aid_items or []

    def _compute_dates(
        off_d: date | None,
        force_urgent: bool = False,
        needs_verif: bool = False,
        explicit_due: date | None = None,
        explicit_label: str | None = None,
    ) -> tuple[date | None, str, str]:
        if explicit_due is not None:
            t_lbl = explicit_label or ("Expected target" if app_is_est else "Internal target")
            if needs_verif:
                t_lbl = f"{t_lbl} | Needs verification"
            return explicit_due, t_lbl, "Not started"
        if off_d is None:
            if force_urgent:
                lbl = "Urgent | Needs verification" if needs_verif else "Urgent"
                return today_d, lbl, "Not started"
            return None, ("Needs verification" if needs_verif else "Internal target"), "Not started"
        if off_d < today_d:
            return off_d, "Closed for this cycle", "Closed for this cycle"
        internal = off_d - timedelta(days=lead_days)
        urgent = force_urgent or internal <= today_d
        if internal < today_d:
            internal = today_d
        base_lbl = "Urgent" if urgent else ("Expected target" if app_is_est else "Internal target")
        if needs_verif:
            base_lbl = f"{base_lbl} | Needs verification"
        return internal, base_lbl, "Not started"

    tasks: list[dict[str, Any]] = []
    seq_by_group: dict[int, int] = {}

    def _add(
        group: int,
        milestone_code: str,
        title: str,
        official_d: date | None,
        effort_hours: float,
        dependencies: str = "",
        source_url: str = "",
        force_urgent: bool = False,
        needs_verif: bool = False,
        notes: str = "",
        explicit_due: date | None = None,
        explicit_label: str | None = None,
    ) -> None:
        seq_by_group[group] = seq_by_group.get(group, 0) + 1
        wbs_num = f"{group}.{seq_by_group[group]}"
        due_d, t_lbl, t_status = _compute_dates(
            official_d,
            force_urgent=force_urgent,
            needs_verif=needs_verif,
            explicit_due=explicit_due,
            explicit_label=explicit_label,
        )
        note_parts = [p for p in (notes, f"Source: {source_url}" if source_url else "") if p]
        tasks.append(
            {
                "number": wbs_num,
                "milestone_code": milestone_code,
                "title": f"{short_label}: {title}",
                "official_deadline": official_d,
                "due_date": due_d,
                "target_label": t_lbl,
                "effort_hours": effort_hours,
                "dependencies": dependencies,
                "status": t_status,
                "notes": " | ".join(note_parts),
            }
        )

    m1_d = milestone_target_by_code.get("M1")
    m2_d = milestone_target_by_code.get("M2")
    m4_d = milestone_target_by_code.get("M4")
    m5_d = milestone_target_by_code.get("M5")
    m6_d = milestone_target_by_code.get("M6")
    m7_d = milestone_target_by_code.get("M7")
    m8_d = milestone_target_by_code.get("M8")
    m9_d = milestone_target_by_code.get("M9") or app_deadline

    # 1. Research and shortlist
    _add(1, "M1", "Confirm program & eligibility requirements", app_deadline, 1.5, explicit_due=m1_d)
    _add(
        1,
        "M2",
        "Finalize shortlist & intake target",
        app_deadline,
        1.0,
        dependencies=f"{short_label}: Confirm program & eligibility requirements",
        explicit_due=m2_d,
    )

    # 2. Tests (register, prepare, sit, send/confirm scores; event dates separate from deadlines)
    if required_tests:
        for rt in required_tests:
            t_name = rt["name"]
            reg_d: date | None = rt.get("reg_deadline")
            reg_verified = bool(rt.get("reg_verified", False))
            sit_d: date | None = rt.get("sitting_date")
            sit_end: date | None = rt.get("sitting_end")
            res_d: date | None = rt.get("results_date")
            auto_sent = rt.get("scores_auto_sent")
            lookup_err = str(rt.get("lookup_error") or "")
            src = str(rt.get("source_url") or "")

            reg_due: date | None = None
            reg_lbl: str | None = None
            if reg_verified and reg_d is not None:
                reg_due = max(today_d, reg_d - timedelta(days=min(lead_days, 3))) if reg_d > today_d else today_d
                reg_lbl = "Urgent" if reg_due == today_d else "Internal target"
            _add(
                2,
                "M3",
                f"Register for {t_name}",
                reg_d if reg_verified else None,
                1.0,
                source_url=src,
                force_urgent=(not reg_verified),
                needs_verif=(not reg_verified),
                notes=(
                    lookup_err
                    or ("Registration deadline unverified from official test provider" if not reg_verified else "")
                ),
                explicit_due=reg_due,
                explicit_label=reg_lbl,
            )

            prep_due: date | None = None
            if sit_d is not None and sit_d > today_d:
                prep_due = max(today_d, sit_d - timedelta(days=1))
            elif sit_d is not None:
                prep_due = today_d
            _add(
                2,
                "M3",
                f"Prepare for {t_name}",
                sit_d or app_deadline,
                10.0,
                dependencies=f"{short_label}: Register for {t_name}",
                source_url=src,
                explicit_due=prep_due,
                explicit_label=("Prep target" if prep_due is not None else None),
            )

            sit_due: date | None = None
            if sit_d is not None:
                sit_due = max(today_d, sit_d)
                if sit_end is not None and sit_due > sit_end:
                    sit_due = sit_end
            _add(
                2,
                "M3",
                f"Sit {t_name}",
                sit_d,
                3.0,
                dependencies=f"{short_label}: Prepare for {t_name}",
                source_url=src,
                notes=(f"Test window: {sit_d}..{sit_end}" if (sit_d and sit_end) else ""),
                explicit_due=sit_due,
                explicit_label=("Test window" if sit_due is not None else None),
            )

            score_due = res_d or sit_d or app_deadline
            if auto_sent is True:
                _add(
                    2,
                    "M3",
                    f"Confirm {t_name} scores automatically delivered",
                    res_d or app_deadline,
                    0.25,
                    dependencies=f"{short_label}: Sit {t_name}",
                    source_url=src,
                    notes=(
                        f"Automatic delivery by official provider (results released {res_d})"
                        if res_d
                        else "Automatic delivery by official provider"
                    ),
                    explicit_due=score_due,
                    explicit_label=("Results release" if res_d else None),
                )
            else:
                _add(
                    2,
                    "M3",
                    f"Send {t_name} scores",
                    res_d or app_deadline,
                    0.5,
                    dependencies=f"{short_label}: Sit {t_name}",
                    source_url=src,
                    notes=(f"Results released {res_d}" if res_d else ""),
                    explicit_due=score_due,
                )
    elif req_error:
        _add(
            2,
            "M3",
            "Verify required admission & English tests",
            app_deadline,
            1.5,
            needs_verif=True,
            notes="Requirements section failed; retry to verify tests",
        )

    # 3. Documents
    doc_items = [
        it
        for it in req_items
        if any(
            k in str(it.get("label") or "").lower()
            for k in ("transcript", "credential", "wes", "document", "passport", "resume", "cv")
        )
        and str(it.get("value") or "").strip().lower() not in ("not found", "not required", "none", "n/a")
    ]
    if doc_items:
        for it in doc_items:
            _add(
                3,
                "M4",
                f"Collect {it.get('label')}",
                app_deadline,
                2.0,
                source_url=str(it.get("source_url") or ""),
                explicit_due=m4_d,
            )
    else:
        _add(
            3,
            "M4",
            "Collect academic transcripts & required documents",
            app_deadline,
            2.0,
            needs_verif=req_error,
            explicit_due=m4_d,
        )

    # 4. Recommendations
    lor_items = [
        it
        for it in req_items
        if any(k in str(it.get("label") or "").lower() for k in ("lor", "recommendation", "referee", "reference"))
        and str(it.get("value") or "").strip().lower() not in ("not found", "0", "none", "not required", "n/a")
    ]
    if lor_items:
        for it in lor_items:
            _add(
                4,
                "M5",
                f"Request & track {it.get('label')}",
                app_deadline,
                1.5,
                source_url=str(it.get("source_url") or ""),
                explicit_due=m5_d,
            )
    elif req_error:
        _add(
            4,
            "M5",
            "Verify & request academic reference / LOR",
            app_deadline,
            1.5,
            needs_verif=True,
            explicit_due=m5_d,
        )

    # 5. Essays (linked to application deadline, NEVER creates a second deadline)
    essay_items = [
        it
        for it in req_items
        if any(
            k in str(it.get("label") or "").lower()
            for k in ("essay", "sop", "personal statement", "statement of purpose")
        )
        and str(it.get("value") or "").strip().lower() not in ("not found", "not required", "none", "n/a")
    ]
    draft_due = max(today_d, m6_d - timedelta(days=3)) if m6_d else None
    rev_due = max(today_d, m6_d - timedelta(days=1)) if m6_d else None
    if essay_items:
        for it in essay_items:
            e_lbl = str(it.get("label") or "Personal Statement / SOP")
            src = str(it.get("source_url") or "")
            _add(5, "M6", f"Draft {e_lbl}", app_deadline, 5.0, source_url=src, explicit_due=draft_due)
            _add(
                5,
                "M6",
                f"Review {e_lbl}",
                app_deadline,
                2.0,
                dependencies=f"{short_label}: Draft {e_lbl}",
                source_url=src,
                explicit_due=rev_due,
            )
            _add(
                5,
                "M6",
                f"Finalize {e_lbl}",
                app_deadline,
                1.5,
                dependencies=f"{short_label}: Review {e_lbl}",
                source_url=src,
                explicit_due=m6_d,
            )
    else:
        _add(
            5,
            "M6",
            "Draft Personal Statement / SOP",
            app_deadline,
            5.0,
            needs_verif=req_error,
            explicit_due=draft_due,
        )
        _add(
            5,
            "M6",
            "Review Personal Statement / SOP",
            app_deadline,
            2.0,
            dependencies=f"{short_label}: Draft Personal Statement / SOP",
            needs_verif=req_error,
            explicit_due=rev_due,
        )
        _add(
            5,
            "M6",
            "Finalize Personal Statement / SOP",
            app_deadline,
            1.5,
            dependencies=f"{short_label}: Review Personal Statement / SOP",
            needs_verif=req_error,
            explicit_due=m6_d,
        )

    # 6. Application (derived from M7, M8, M9; Submit == M9, Save confirmation > Submit)
    portal_due = max(today_d, m7_d - timedelta(days=2)) if m7_d else None
    confirm_due = (m9_d + timedelta(days=1)) if m9_d else None
    _add(6, "M7", "Create application portal account", app_deadline, 0.5, explicit_due=portal_due)
    _add(
        6,
        "M7",
        "Fill application form",
        app_deadline,
        3.0,
        dependencies=f"{short_label}: Create application portal account",
        explicit_due=m7_d,
    )
    _add(
        6,
        "M8",
        "Pay application fee / request waiver",
        app_deadline,
        0.5,
        dependencies=f"{short_label}: Fill application form",
        explicit_due=m8_d,
    )
    _add(
        6,
        "M9",
        "Submit application",
        app_deadline,
        1.0,
        dependencies=f"{short_label}: Pay application fee / request waiver",
        explicit_due=m9_d,
        explicit_label=("Submission target" if m9_d else None),
    )
    _add(
        6,
        "M9",
        "Save submission confirmation",
        app_deadline,
        0.5,
        dependencies=f"{short_label}: Submit application",
        explicit_due=confirm_due,
        explicit_label=("Post-submission" if confirm_due else None),
    )

    # 7. Scholarships and aid (detect by-invitation scholarships from source evidence & how_to_apply)
    sch_dl_by_name = {d["_item"].lower(): d for d in valid_deadlines if d.get("_bucket") == "scholarship"}
    how_items = payload.how_to_apply_items or []
    inv_pat = re.compile(
        r"\b(by invitation|invitation[- ]only|selected by invitation|awarded by invitation|nominated)\b",
        re.IGNORECASE,
    )
    generic_sch_words = {
        "scholarship",
        "scholarships",
        "award",
        "awards",
        "bursary",
        "fellowship",
        "grant",
        "fund",
        "undergraduate",
        "postgraduate",
        "merit",
        "studentship",
        "the",
        "and",
        "for",
    }
    for s_it in sch_items:
        s_lbl = str(s_it.get("label") or "").strip()
        s_val = str(s_it.get("value") or "").strip()
        s_ev = str(s_it.get("evidence") or "").strip()
        if not s_lbl or s_val.lower() in ("not found", "none", "n/a"):
            continue
        matched_dl = sch_dl_by_name.get(s_lbl.lower())
        s_date = matched_dl["_due_date"] if matched_dl else None
        sig_tokens = [
            w for w in re.findall(r"[a-z0-9]+", s_lbl.lower()) if len(w) >= 4 and w not in generic_sch_words
        ]
        how_match_txt = " ".join(
            f"{h.get('label', '')} {h.get('value', '')} {h.get('evidence', '')}"
            for h in how_items
            if s_lbl.lower() in f"{h.get('label', '')} {h.get('value', '')} {h.get('evidence', '')}".lower()
            or (
                sig_tokens
                and any(
                    tok in f"{h.get('label', '')} {h.get('value', '')} {h.get('evidence', '')}".lower()
                    for tok in sig_tokens
                )
            )
        )
        combined_txt = f"{s_val} {s_ev} {how_match_txt}"
        is_invited = bool(s_it.get("is_invitation")) or (
            bool(inv_pat.search(combined_txt)) and "open day" not in combined_txt.lower()
        )
        t_title = f"Apply for {s_lbl} (if invited)" if is_invited else f"Apply for {s_lbl}"
        t_note = "Conditional: apply only if invited (per source evidence)" if is_invited else ""
        _add(
            7,
            "M11",
            t_title,
            s_date,
            2.0,
            source_url=str(s_it.get("source_url") or ""),
            notes=t_note,
        )
    for a_it in aid_items:
        a_lbl = str(a_it.get("label") or "").strip()
        a_val = str(a_it.get("value") or "").strip()
        if not a_lbl or a_val.lower() in ("not found", "none", "n/a", "not applicable"):
            continue
        _add(7, "M11", f"Submit {a_lbl}", None, 1.5, source_url=str(a_it.get("source_url") or ""))

    # 8. After submission
    _add(8, "M10", "Track admission decision", None, 0.5, dependencies=f"{short_label}: Submit application")
    _add(
        8,
        "M12",
        "Accept offer & pay enrollment deposit",
        None,
        1.0,
        dependencies=f"{short_label}: Track admission decision",
    )
    _add(
        8,
        "M12",
        "Apply for student visa & housing",
        None,
        3.0,
        dependencies=f"{short_label}: Accept offer & pay enrollment deposit",
    )

    # Fallback: preserve any custom caller-provided tasks not already covered
    existing_titles = {t["title"].lower() for t in tasks}
    for t in payload.tasks:
        raw_t = str(t.get("title") or t.get("label") or "").strip()
        if not raw_t:
            continue
        full_t = raw_t if raw_t.lower().startswith(short_label.lower()) else f"{short_label}: {raw_t}"
        if full_t.lower() in existing_titles:
            continue
        t_due = _parse_iso_date(t.get("due_date")) or app_deadline
        _add(6, "M7", raw_t.replace(f"{short_label}: ", ""), t_due, 2.0)

    # Dependency invariant: no dated task may be due before any task it depends on
    task_by_title = {t["title"]: t for t in tasks}
    for _ in range(3):
        changed = False
        for t in tasks:
            dep_str = str(t.get("dependencies") or "").strip()
            if not dep_str or t["due_date"] is None:
                continue
            for dep_name in [d.strip() for d in dep_str.split(",") if d.strip()]:
                dep_t = task_by_title.get(dep_name)
                if dep_t and dep_t["due_date"] is not None and t["due_date"] < dep_t["due_date"]:
                    t["due_date"] = dep_t["due_date"]
                    changed = True
        if not changed:
            break

    return tasks


def build_and_commit_tracker(
    payload: AddToTrackerRequest,
    student: StudentProfile,
    db: Session,
    today_override: date | None = None,
) -> AddToTrackerResponse:
    """
    Deterministic Phase 3 Add-to-Tracker builder.
    Runs in one DB transaction when preview_only=False and is idempotent on re-run.
    """
    today_d = today_override or datetime.now(IST_ZONE).date()
    now_utc = datetime.combine(today_d, datetime.min.time(), tzinfo=timezone.utc)
    short_label = payload.short_name.strip() or payload.canonical_name.strip()

    existing_college = db.scalar(
        select(College).where(
            College.student_id == student.id,
            College.canonical_name == payload.canonical_name.strip(),
        )
    )
    all_colleges = db.scalars(select(College).where(College.student_id == student.id)).all()
    col_dup = existing_college is not None

    existing_deadlines_rows = (
        db.scalars(
            select(Deadline).where(
                Deadline.student_id == student.id,
                Deadline.college_id == existing_college.id,
            )
        ).all()
        if existing_college
        else []
    )
    existing_dl_by_key: dict[tuple[str, str], Deadline] = {
        (d.item.lower(), d.cycle_group): d for d in existing_deadlines_rows
    }

    existing_milestones_rows = (
        db.scalars(
            select(Milestone).where(
                Milestone.student_id == student.id,
                Milestone.college_id == existing_college.id,
            )
        ).all()
        if existing_college
        else []
    )
    existing_m_by_code: dict[str, Milestone] = {m.code.lower(): m for m in existing_milestones_rows}
    existing_m_by_name: dict[str, Milestone] = {m.name.lower(): m for m in existing_milestones_rows}

    existing_tasks_rows = (
        db.scalars(
            select(Task).where(
                Task.student_id == student.id,
                Task.college_id == existing_college.id,
            )
        ).all()
        if existing_college
        else []
    )
    existing_t_by_title: dict[str, Task] = {t.title.lower(): t for t in existing_tasks_rows}

    # --- 1. Filter & deduplicate deadlines ---
    raw_candidates: list[dict[str, Any]] = []
    for d in payload.deadlines:
        if d.get("region_applicable") is False:
            continue
        if _is_non_deadline_item(d):
            continue
        item_name = str(d.get("label") or d.get("item") or "").strip()
        off_d = _parse_iso_date(d.get("official_date"))
        exp_d = _parse_iso_date(d.get("expected_date"))
        due_d = _parse_iso_date(d.get("due_date")) or off_d or exp_d
        if not item_name or not due_d:
            continue
        is_est = bool(d.get("is_estimated", False))
        src_tag = str(d.get("source_tag") or ("Expected (estimated from last year)" if is_est else "Official"))
        if off_d is None and exp_d is None:
            if is_est or "Unofficial" in src_tag:
                exp_d = due_d
            else:
                off_d = due_d
        c_group = str(d.get("cycle_group") or "")
        if c_group not in ("passed", "current", "next_cycle"):
            c_group = "next_cycle" if is_est else ("passed" if due_d < today_d else "current")
        bucket, norm_key = _normalize_round_key(item_name, d.get("date_type"))
        raw_candidates.append(
            {
                **d,
                "_item": item_name,
                "_due_date": due_d,
                "_official_date": off_d,
                "_expected_date": exp_d,
                "_source_tag": src_tag,
                "_is_estimated": is_est,
                "_estimate_basis": str(d.get("estimate_basis") or ""),
                "_cycle_group": c_group,
                "_cycle": "previous" if c_group == "passed" else "target",
                "_bucket": bucket,
                "_norm_key": norm_key,
                "_extra_sources": [],
            }
        )

    # Deduplicate by (bucket/norm_key, cycle_group) with 5-tier priority and conflict recording
    def _tier_rank(item_d: dict[str, Any]) -> int:
        tag = str(item_d.get("_source_tag") or "").lower()
        if (
            item_d.get("verification_status") == "Verified"
            or tag.startswith("verified")
            or tag.startswith("official (year")
        ):
            return 4
        if tag.startswith("official"):
            return 3
        if tag.startswith("unverified") or tag.startswith("unofficial"):
            return 2
        if item_d.get("_is_estimated") or tag.startswith("estimated") or tag.startswith("expected"):
            return 1
        return 0

    deduped_map: dict[tuple[str, str], dict[str, Any]] = {}
    for cand in raw_candidates:
        cand["_tier"] = _tier_rank(cand)
        cand["_provisional"] = cand["_tier"] in (1, 2, 3)
        cand["_conflict_note"] = ""
        key = (cand["_norm_key"], cand["_cycle_group"])
        if key not in deduped_map:
            deduped_map[key] = cand
        else:
            prev = deduped_map[key]
            if cand["_due_date"] != prev["_due_date"]:
                winner, loser = (cand, prev) if cand["_tier"] > prev["_tier"] else (prev, cand)
                conflict = (
                    f"Conflict: {winner['_source_tag']} {winner['_due_date']} "
                    f"vs {loser['_source_tag']} {loser['_due_date']}"
                )
                if conflict not in winner.get("_conflict_note", ""):
                    winner["_conflict_note"] = f"{winner.get('_conflict_note', '')} | {conflict}".strip(" |")
            if cand["_tier"] > prev["_tier"]:
                cand["_extra_sources"] = [
                    u
                    for u in [prev.get("source_url"), *prev["_extra_sources"]]
                    if u and u != cand.get("source_url")
                ]
                cand["_conflict_note"] = cand["_conflict_note"] or prev.get("_conflict_note", "")
                deduped_map[key] = cand
            else:
                u = str(cand.get("source_url") or "").strip()
                if u and u != prev.get("source_url") and u not in prev["_extra_sources"]:
                    prev["_extra_sources"].append(u)

    deduped_list = list(deduped_map.values())

    # Determine primary target-cycle application deadline
    app_candidates = [
        vd
        for vd in deduped_list
        if vd["_bucket"] == "application"
        and vd["_cycle"] == "target"
        and (not vd["_is_estimated"] or payload.confirm_estimated)
    ]
    app_official = [vd for vd in app_candidates if not vd["_is_estimated"]]
    primary_app = app_official[0] if app_official else (app_candidates[0] if app_candidates else None)
    primary_app_date: date | None = primary_app["_due_date"] if primary_app else None
    primary_app_is_est: bool = bool(primary_app["_is_estimated"]) if primary_app else False

    # Case 3: Exclude test sittings / test registrations after this cycle's application deadline
    valid_deadlines: list[dict[str, Any]] = []
    for vd in deduped_list:
        if (
            vd["_bucket"] in ("test_date", "test_registration")
            and primary_app_date is not None
            and vd["_due_date"] > primary_app_date
        ):
            continue
        valid_deadlines.append(vd)

    # Case 4: Extract required tests & separate verified registration deadline / results metadata
    required_tests_map: dict[str, dict[str, Any]] = {}
    for vd in valid_deadlines:
        if vd["_bucket"] in ("test_date", "test_registration"):
            t_name = _extract_test_name(vd["_item"])
            entry = required_tests_map.setdefault(
                t_name,
                {
                    "name": t_name,
                    "sitting_date": None,
                    "sitting_end": None,
                    "reg_deadline": None,
                    "reg_time": None,
                    "reg_timezone": None,
                    "reg_verified": False,
                    "results_date": None,
                    "scores_auto_sent": None,
                    "scores_required_before_submission": None,
                    "lookup_error": "",
                    "source_url": "",
                },
            )
            if vd["_bucket"] == "test_registration":
                entry["reg_deadline"] = vd["_due_date"]
                entry["reg_time"] = vd.get("due_time") or vd.get("registration_time")
                entry["reg_timezone"] = vd.get("source_timezone") or vd.get("registration_timezone")
                entry["reg_verified"] = vd.get("verification_status") == "Verified" and not vd["_is_estimated"]
                entry["source_url"] = str(vd.get("source_url") or "")
            elif vd["_bucket"] == "test_date":
                s_d = _parse_iso_date(vd.get("sitting_start")) or vd["_due_date"]
                s_e = _parse_iso_date(vd.get("sitting_end"))
                if s_d >= today_d and (entry["sitting_date"] is None or s_d < entry["sitting_date"]):
                    entry["sitting_date"] = s_d
                    entry["sitting_end"] = s_e
                reg_d = _parse_iso_date(vd.get("registration_deadline"))
                if reg_d and entry["reg_deadline"] is None:
                    entry["reg_deadline"] = reg_d
                    entry["reg_time"] = vd.get("registration_time")
                    entry["reg_timezone"] = vd.get("registration_timezone")
                    entry["reg_verified"] = bool(
                        vd.get("registration_verified")
                        if vd.get("registration_verified") is not None
                        else (vd.get("verification_status") == "Verified" and not vd["_is_estimated"])
                    )
                    entry["source_url"] = str(vd.get("registration_source_url") or vd.get("source_url") or "")
                if vd.get("registration_lookup_error") and not entry["lookup_error"]:
                    entry["lookup_error"] = str(vd.get("registration_lookup_error"))
                res_d = _parse_iso_date(vd.get("results_date"))
                if res_d and entry["results_date"] is None:
                    entry["results_date"] = res_d
                if vd.get("scores_auto_sent") is not None and entry["scores_auto_sent"] is None:
                    entry["scores_auto_sent"] = bool(vd.get("scores_auto_sent"))
                if (
                    vd.get("scores_required_before_submission") is not None
                    and entry["scores_required_before_submission"] is None
                ):
                    entry["scores_required_before_submission"] = bool(vd.get("scores_required_before_submission"))

    # Also detect required tests from requirements_items if not in deadlines
    for it in payload.requirements_items:
        lbl = str(it.get("label") or "")
        val = str(it.get("value") or "")
        if val.strip().lower() in ("not found", "not required", "none", "n/a"):
            continue
        for t_cand in ("TMUA", "ESAT", "LNAT", "UCAT"):
            if re.search(rf"\b{t_cand.lower()}\b", f"{lbl} {val}".lower()) and t_cand not in required_tests_map:
                reg_d = _parse_iso_date(it.get("registration_deadline"))
                required_tests_map[t_cand] = {
                    "name": t_cand,
                    "sitting_date": _parse_iso_date(it.get("sitting_start")),
                    "sitting_end": _parse_iso_date(it.get("sitting_end")),
                    "reg_deadline": reg_d,
                    "reg_time": it.get("registration_time"),
                    "reg_timezone": it.get("registration_timezone"),
                    "reg_verified": bool(
                        reg_d and (it.get("registration_verified") or it.get("verification_status") == "Verified")
                    ),
                    "results_date": _parse_iso_date(it.get("results_date")),
                    "scores_auto_sent": it.get("scores_auto_sent"),
                    "scores_required_before_submission": it.get("scores_required_before_submission"),
                    "lookup_error": str(it.get("registration_lookup_error") or ""),
                    "source_url": str(it.get("registration_source_url") or it.get("source_url") or ""),
                }

    # If a test has a verified registration_deadline not yet in valid_deadlines, add a test_registration deadline
    for t_name, info in required_tests_map.items():
        if info["reg_deadline"] and info["reg_verified"]:
            if primary_app_date is None or info["reg_deadline"] <= primary_app_date:
                has_reg_dl = any(
                    vd["_bucket"] == "test_registration" and _extract_test_name(vd["_item"]) == t_name
                    for vd in valid_deadlines
                )
                if not has_reg_dl:
                    reg_d = info["reg_deadline"]
                    c_grp = "passed" if reg_d < today_d else "current"
                    valid_deadlines.append(
                        {
                            "_item": f"{t_name} Registration Deadline",
                            "_due_date": reg_d,
                            "_official_date": reg_d,
                            "_expected_date": None,
                            "_source_tag": "Official",
                            "_is_estimated": False,
                            "_estimate_basis": "",
                            "_cycle_group": c_grp,
                            "_cycle": "previous" if c_grp == "passed" else "target",
                            "_bucket": "test_registration",
                            "_norm_key": f"test_reg:{t_name.lower()}",
                            "_extra_sources": [],
                            "due_time": info.get("reg_time"),
                            "source_timezone": info.get("reg_timezone"),
                            "verification_status": "Verified",
                            "source_url": info["source_url"],
                            "source_title": f"{t_name} Registration",
                            "date_type": "test_registration",
                        }
                    )

    # --- 2. Build Preview Items & Upsert Records ---
    preview_items: list[AddToTrackerPreviewItem] = [
        AddToTrackerPreviewItem(
            kind="college",
            title=payload.canonical_name,
            detail=f"{payload.program or 'General'} ({payload.country})",
            is_duplicate=col_dup,
        )
    ]

    for vd in valid_deadlines:
        is_dup = (vd["_item"].lower(), vd["_cycle_group"]) in existing_dl_by_key
        vd["_dup"] = is_dup
        extra_note = f" (+{len(vd['_extra_sources'])} sources)" if vd["_extra_sources"] else ""
        ist_note = ""
        if vd.get("due_time") and vd.get("source_timezone"):
            ist_str, _, _ = compute_deadline_timing(
                vd["_due_date"], vd.get("due_time"), vd.get("source_timezone"), now_utc
            )
            if ist_str:
                ist_note = f" | {vd['due_time']} {vd['source_timezone']} ({ist_str})"
        ev_tag = " [Event]" if vd["_bucket"] == "test_date" else ""
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="deadline",
                title=f"{payload.canonical_name}: {vd['_item']}",
                detail=(
                    f"{vd['_due_date']} ({vd['_cycle_group']}) [{vd['_source_tag']}]{ev_tag}{ist_note}{extra_note}"
                ),
                is_duplicate=is_dup,
            )
        )

    # Check Decision / Aid / Deposit dates for M10-M12
    decision_date = next(
        (
            vd["_due_date"]
            for vd in valid_deadlines
            if "decision" in vd["_item"].lower()
            and "regular" not in vd["_item"].lower()
            and "early" not in vd["_item"].lower()
        ),
        None,
    )
    aid_date = next((vd["_due_date"] for vd in valid_deadlines if vd["_bucket"] == "aid"), None)
    deposit_date = next((vd["_due_date"] for vd in valid_deadlines if "deposit" in vd["_item"].lower()), None)

    test_reg_earliest = min(
        (
            info["reg_deadline"]
            for info in required_tests_map.values()
            if info["reg_deadline"] and info["reg_verified"]
        ),
        default=None,
    )
    req_flags = {"tests": True, "lors": True, "essays": True, "fee": True}
    for it in payload.requirements_items:
        lbl_low = str(it.get("label") or "").lower()
        val_low = str(it.get("value") or "").strip().lower()
        if "application fee" in lbl_low and val_low in ("0", "none", "free", "no fee", "£0", "$0"):
            req_flags["fee"] = False
        if any(k in lbl_low for k in ("lor", "recommendation")) and val_low in (
            "0",
            "none",
            "not required",
        ):
            req_flags["lors"] = False

    has_section_context = any(
        [
            payload.requirements_items,
            payload.how_to_apply_items,
            payload.scholarships_items,
            payload.financial_aid_items,
            payload.section_statuses,
        ]
    )
    scores_after_sub = any(
        (info.get("scores_required_before_submission") is False)
        or (
            info.get("results_date") is not None
            and primary_app_date is not None
            and info["results_date"] > primary_app_date
        )
        for info in required_tests_map.values()
    )
    scores_res_date = max(
        (info["results_date"] for info in required_tests_map.values() if info.get("results_date")),
        default=None,
    )

    milestones_plan: list[dict[str, Any]]
    if payload.generate_full_milestones or has_section_context:
        milestones_plan = _plan_milestones(
            short_label=short_label,
            canonical_name=payload.canonical_name,
            app_deadline=primary_app_date,
            test_reg_deadline=test_reg_earliest,
            decision_date=decision_date,
            aid_date=aid_date,
            deposit_date=deposit_date,
            req_flags=req_flags,
            today_d=today_d,
            scores_after_submission=scores_after_sub,
            scores_results_date=scores_res_date,
        )
    else:
        upcoming_for_ms = [
            vd
            for vd in valid_deadlines
            if vd["_due_date"] >= today_d and (not vd["_is_estimated"] or payload.confirm_estimated)
        ]
        milestones_plan = [
            {
                "code": f"M{i}",
                "name": f"{short_label}: {vd['_item']}",
                "phase": "Financial Aid" if vd["_bucket"] == "aid" else "Application",
                "is_gate": True,
                "target_date": vd["_due_date"],
                "status": "Not started",
                "pass_criteria": f"Submission before {vd['_due_date']}",
            }
            for i, vd in enumerate(upcoming_for_ms[:3], start=1)
        ]

    for m in milestones_plan:
        is_dup = (m["code"].lower() in existing_m_by_code) or (m["name"].lower() in existing_m_by_name)
        m["_dup"] = is_dup
        detail_str = f"Target: {m['target_date']}" if m["target_date"] else m["pass_criteria"]
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="milestone",
                title=f"{m['code']} {m['name']}",
                detail=detail_str,
                is_duplicate=is_dup,
            )
        )

    tasks_plan: list[dict[str, Any]]
    if payload.tasks and not has_section_context:
        tasks_plan = []
        for idx, t in enumerate(payload.tasks, start=1):
            t_title = str(t.get("title") or t.get("label") or "").strip()
            if not t_title:
                continue
            raw_due = _parse_iso_date(t.get("due_date")) or primary_app_date
            if raw_due is None:
                due_d, t_lbl, t_status = None, "Internal target", "Not started"
            elif raw_due < today_d:
                due_d, t_lbl, t_status = raw_due, "Closed for this cycle", "Closed for this cycle"
            else:
                internal = max(today_d, raw_due - timedelta(days=payload.internal_lead_days))
                due_d = internal
                t_lbl = "Expected target" if primary_app_is_est else "Internal target"
                t_status = "Not started"
            tasks_plan.append(
                {
                    "number": f"1.{idx}",
                    "milestone_code": "M1",
                    "title": t_title,
                    "official_deadline": None if primary_app_is_est else raw_due,
                    "due_date": due_d,
                    "target_label": t_lbl,
                    "effort_hours": 2.0,
                    "dependencies": "",
                    "status": t_status,
                    "notes": "",
                }
            )
    else:
        milestone_target_by_code = {m["code"]: m["target_date"] for m in milestones_plan}
        tasks_plan = _build_wbs_tasks(
            short_label=short_label,
            payload=payload,
            app_deadline=primary_app_date,
            app_is_est=primary_app_is_est,
            valid_deadlines=valid_deadlines,
            required_tests=list(required_tests_map.values()),
            milestone_target_by_code=milestone_target_by_code,
            today_d=today_d,
        )
    for t in tasks_plan:
        is_dup = t["title"].lower() in existing_t_by_title
        t["_dup"] = is_dup
        if t["due_date"] and t["official_deadline"]:
            detail_str = f"{t['target_label']}: {t['due_date']} (Official: {t['official_deadline']})"
        elif t["due_date"]:
            detail_str = f"{t['target_label']}: {t['due_date']}"
        else:
            detail_str = f"{t['target_label']} (Undated)"
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="task",
                title=f"{t['number']} {t['title']}",
                detail=detail_str,
                is_duplicate=is_dup,
            )
        )

    # Reminders preview (30, 14, 7, 2 days; tags 1-4 allowed; skip event windows & past offsets)
    reminder_preview_count = 0
    for vd in valid_deadlines:
        is_est = vd["_is_estimated"]
        is_event = vd["_bucket"] == "test_date"
        is_not_ann = str(vd.get("_source_tag") or "").lower().startswith("not announced")
        rem_enabled = (
            False
            if (is_event or vd["_cycle"] == "previous" or is_not_ann)
            else (payload.confirm_estimated if is_est else True)
        )
        vd["_reminders_enabled"] = rem_enabled
        if not rem_enabled or vd["_due_date"] < today_d:
            continue
        for offset in REMINDER_THRESHOLDS:
            rem_date = vd["_due_date"] - timedelta(days=offset)
            if rem_date < today_d:
                continue
            reminder_preview_count += 1
            preview_items.append(
                AddToTrackerPreviewItem(
                    kind="reminder",
                    title=f"{short_label}: {vd['_item']} ({offset}d reminder)",
                    detail=f"Scheduled: {rem_date} (before {vd['_due_date']})",
                    is_duplicate=vd["_dup"],
                )
            )

    if payload.preview_only:
        return AddToTrackerResponse(preview_only=True, items=preview_items)

    # --- 3. Commit in a single transaction ---
    created_college = False
    created_milestones = 0
    created_deadlines = 0
    created_tasks = 0
    created_reminders = 0
    skipped = 0
    needs_recheck_count = 0

    cur_tag = f"[CURRENCY:{payload.cost_currency.strip().upper()}]" if payload.cost_currency else ""
    college_obj = existing_college
    if college_obj is None:
        college_obj = College(
            student_id=student.id,
            canonical_name=payload.canonical_name.strip(),
            short_name=payload.short_name.strip(),
            country=payload.country.strip() or "USA",
            official_domain=payload.official_domain.strip(),
            program=payload.program.strip(),
            deadline_date=primary_app_date,
            cost=payload.cost_year_one,
            notes=cur_tag,
        )
        db.add(college_obj)
        db.flush()
        created_college = True
    else:
        if primary_app_date is not None and primary_app_date >= today_d:
            if college_obj.deadline_date is None or college_obj.deadline_date < today_d:
                college_obj.deadline_date = primary_app_date
        if payload.cost_year_one is not None and college_obj.cost is None:
            college_obj.cost = payload.cost_year_one
        skipped += 1

    milestone_by_code: dict[str, Milestone] = dict(existing_m_by_code)
    for m_idx, m in enumerate(milestones_plan, start=1):
        existing_m = existing_m_by_code.get(m["code"].lower()) or existing_m_by_name.get(m["name"].lower())
        if existing_m is not None:
            if existing_m.status not in ("Done", "In progress"):
                existing_m.target_date = m["target_date"]
                existing_m.pass_criteria = m["pass_criteria"]
            milestone_by_code[m["code"].lower()] = existing_m
            skipped += 1
            continue
        m_obj = Milestone(
            student_id=student.id,
            college_id=college_obj.id,
            cycle="target",
            code=m["code"],
            name=m["name"],
            phase=m["phase"],
            is_gate=m["is_gate"],
            target_date=m["target_date"],
            pass_criteria=m["pass_criteria"],
            owner_code=payload.owner_code or "S",
            status=m["status"],
            sort_order=m_idx,
        )
        db.add(m_obj)
        db.flush()
        milestone_by_code[m["code"].lower()] = m_obj
        created_milestones += 1

    seen_dl_keys: set[tuple[str, str]] = set()
    for vd in valid_deadlines:
        dl_key = (vd["_item"].lower(), vd["_cycle_group"])
        seen_dl_keys.add(dl_key)
        note_bits = []
        if vd.get("_provisional"):
            note_bits.append("Confirm on official site")
        if vd.get("_conflict_note"):
            note_bits.append(str(vd["_conflict_note"]))
        if vd["_extra_sources"]:
            note_bits.append(f"Additional sources: {', '.join(vd['_extra_sources'])}")
        extra_note = " | ".join(note_bits)

        existing_dl = existing_dl_by_key.get(dl_key)
        if existing_dl is not None:
            user_edited = "User edited" in (existing_dl.confirmation_notes or "")
            existing_tier = (
                4
                if existing_dl.is_verified
                else (
                    3
                    if (existing_dl.source_tag or "").lower().startswith("official")
                    else (
                        2 if (existing_dl.source_tag or "").lower().startswith(("unverified", "unofficial")) else 1
                    )
                )
            )
            new_tier = int(vd.get("_tier") or 0)
            if not user_edited and new_tier >= existing_tier:
                existing_dl.due_date = vd["_due_date"]
                existing_dl.official_date = vd["_official_date"]
                existing_dl.expected_date = vd["_expected_date"]
                existing_dl.source_tag = vd["_source_tag"]
                existing_dl.is_verified = (
                    False if vd["_is_estimated"] else vd.get("verification_status") == "Verified"
                )
                existing_dl.is_estimated = vd["_is_estimated"]
                existing_dl.source_url = str(vd.get("source_url") or existing_dl.source_url)
                if extra_note:
                    existing_dl.confirmation_notes = extra_note
            elif not user_edited and "Needs recheck" in (existing_dl.confirmation_notes or ""):
                existing_dl.confirmation_notes = existing_dl.confirmation_notes.replace("Needs recheck", "").strip(
                    " |;"
                )
            if existing_dl.submission_status == "Not yet":
                created_reminders += sync_deadline_reminders(db, student.id, existing_dl, now_utc)
            skipped += 1
            continue

        is_est = vd["_is_estimated"]
        dl_obj = Deadline(
            student_id=student.id,
            college_id=college_obj.id,
            school_name=payload.canonical_name.strip(),
            item=vd["_item"],
            due_date=vd["_due_date"],
            official_date=vd["_official_date"],
            expected_date=vd["_expected_date"],
            source_tag=vd["_source_tag"],
            due_time=vd.get("due_time"),
            source_timezone=vd.get("source_timezone"),
            deadline_type=(
                "Event" if vd["_bucket"] == "test_date" else ("Official" if not is_est else "Internal target")
            ),
            is_verified=(False if is_est else vd.get("verification_status") == "Verified"),
            is_estimated=is_est,
            estimate_basis=vd["_estimate_basis"],
            cycle_group=vd["_cycle_group"],
            cycle=vd["_cycle"],
            source_url=str(vd.get("source_url") or ""),
            source_title=str(vd.get("source_title") or ""),
            confidence=vd.get("confidence"),
            confirmation_notes=extra_note,
            reminders_enabled=vd["_reminders_enabled"],
        )
        db.add(dl_obj)
        db.flush()
        created_deadlines += 1
        created_reminders += sync_deadline_reminders(db, student.id, dl_obj, now_utc)

    # Case 6: Missing target-cycle deadlines -> NEVER delete/cancel; mark "Needs recheck"
    for dl_key, old_dl in existing_dl_by_key.items():
        if old_dl.cycle == "target" and dl_key not in seen_dl_keys:
            if "Needs recheck" not in (old_dl.confirmation_notes or ""):
                old_dl.confirmation_notes = (
                    f"{old_dl.confirmation_notes} | Needs recheck".strip(" |")
                    if old_dl.confirmation_notes
                    else "Needs recheck"
                )
            needs_recheck_count += 1

    college_wbs_idx = len(all_colleges) + (1 if created_college else 0)
    if college_wbs_idx < 1:
        college_wbs_idx = 1

    seen_task_titles: set[str] = set()
    for t_seq, t in enumerate(tasks_plan, start=1):
        t_low = t["title"].lower()
        seen_task_titles.add(t_low)
        linked_m = milestone_by_code.get(t["milestone_code"].lower())
        existing_t = existing_t_by_title.get(t_low)
        if existing_t is not None:
            # Preserve anything the user edited or completed
            if existing_t.status not in ("Done", "In progress"):
                existing_t.due_date = t["due_date"]
                existing_t.official_deadline = t["official_deadline"]
                existing_t.target_label = t["target_label"]
            if "Needs recheck" in (existing_t.notes or ""):
                existing_t.notes = existing_t.notes.replace("Needs recheck", "").strip(" |;")
            skipped += 1
            continue

        is_prev_task = t["status"] == "Closed for this cycle"
        db.add(
            Task(
                student_id=student.id,
                college_id=college_obj.id,
                milestone_id=linked_m.id if linked_m else None,
                cycle=("previous" if is_prev_task else "target"),
                is_archived=is_prev_task,
                number=t["number"],
                title=t["title"],
                owner_code=payload.owner_code or "S",
                start_date=today_d if (t["due_date"] and not is_prev_task) else None,
                due_date=t["due_date"],
                official_deadline=t["official_deadline"],
                target_label=t["target_label"],
                dependencies=t.get("dependencies", ""),
                effort_hours=t.get("effort_hours"),
                status=t["status"],
                notes=t.get("notes", ""),
                sort_order=t_seq,
            )
        )
        created_tasks += 1

    # Case 6: Existing target-cycle tasks missing in this later run -> NEVER delete; mark "Needs recheck"
    for t_low, old_t in existing_t_by_title.items():
        if old_t.cycle == "target" and t_low not in seen_task_titles:
            if "Needs recheck" not in (old_t.notes or ""):
                old_t.notes = f"{old_t.notes} | Needs recheck".strip(" |") if old_t.notes else "Needs recheck"
            if old_t.status != "Done" and "Needs recheck" not in (old_t.target_label or ""):
                old_t.target_label = "Needs recheck"
            needs_recheck_count += 1

    db.commit()
    return AddToTrackerResponse(
        preview_only=False,
        college_id=college_obj.id,
        items=preview_items,
        created_college=created_college,
        created_milestones=created_milestones,
        created_deadlines=created_deadlines,
        created_tasks=created_tasks,
        created_reminders=created_reminders,
        skipped_duplicates=skipped,
        needs_recheck_count=needs_recheck_count,
    )
