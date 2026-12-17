from __future__ import annotations

import io
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import (
    College,
    Deadline,
    Grade,
    Milestone,
    StudentProfile,
    Task,
    WeeklyReview,
)
from app.services.calculations import GRADE_SCALE
from app.services.cycle_dates import build_cycle_dates_pair, derive_cycle_labels

VALID_STATUSES = {
    "Not started",
    "In progress",
    "Blocked",
    "Done",
    "Dropped",
    "N/A",
    "Closed for this cycle",
}
VALID_CATEGORIES = {"Reach", "Target-Reach", "Target", "Likely"}
VALID_DEADLINE_TYPES = {"Official", "Internal target", "Event", "Opening"}
VALID_SUBMISSION_STATUSES = {"Not yet", "Submitted", "Confirmed", "N/A"}
VALID_GRADES = set(GRADE_SCALE.keys()) | {""}

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.startswith(FORMULA_PREFIXES):
        return f"'{s}"
    return s


def unsanitize_imported_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.startswith("'") and len(s) > 1 and s[1] in FORMULA_PREFIXES:
        s = s[1:]
    # Strip any remaining leading formula trigger on untrusted import text
    while s.startswith(FORMULA_PREFIXES):
        s = s[1:].lstrip()
    return s


def _parse_date(val: Any) -> date | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date '{val}' (expected YYYY-MM-DD)")


def _parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").replace("$", "").strip()
    if not s or s.lower() == "awaiting offer":
        return None
    return float(s)


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val or "").strip().lower()
    return s in ("yes", "true", "1", "y")


def _filter_col(stmt, col_attr, college_id: str | None):
    if college_id is None:
        return stmt
    if college_id == "general":
        return stmt.where(col_attr.is_(None))
    return stmt.where(col_attr == college_id)


def export_student_workbook(student: StudentProfile, db: Session, college_id: str | None = None) -> bytes:
    wb = Workbook()
    prev_lbl, up_lbl = derive_cycle_labels(student.intake)

    # 1. Dashboard sheet
    ws_dash = wb.active
    assert ws_dash is not None
    ws_dash.title = "Dashboard"
    ws_dash.append(["Metric", "Value"])
    ws_dash.append(["Year-One Net Price Target", student.year_one_net_price_target or ""])
    ws_dash.append(["Milestones Total", "=COUNTA(Milestones!A2:A500)"])
    ws_dash.append(["Milestones Done", '=COUNTIF(Milestones!H2:H500,"Done")'])
    ws_dash.append(["Tasks Total", "=COUNTA('Tasks (WBS)'!A2:A500)"])
    ws_dash.append(["Tasks Done", "=COUNTIF('Tasks (WBS)'!I2:I500,\"Done\")"])
    ws_dash.append(["Deadlines Total", "=COUNTA(Deadlines!A2:A500)"])
    ws_dash.append(["Colleges Total", "=COUNTA(Colleges!A2:A500)"])

    # 2. Milestones
    ws_m = wb.create_sheet("Milestones")
    ws_m.append(
        [
            "ID",
            "Name",
            "Phase",
            "Gate",
            "Target Date",
            "Pass Criteria",
            "Owner",
            "Status",
            "Actual Date",
            "Days Left",
            "Notes",
        ]
    )
    milestones = db.scalars(
        _filter_col(
            select(Milestone).where(Milestone.student_id == student.id),
            Milestone.college_id,
            college_id,
        ).order_by(Milestone.sort_order, Milestone.code)
    ).all()
    for idx, m in enumerate(milestones, start=2):
        ws_m.append(
            [
                sanitize_cell_text(m.code),
                sanitize_cell_text(m.name),
                sanitize_cell_text(m.phase),
                "Yes" if m.is_gate else "No",
                m.target_date,
                sanitize_cell_text(m.pass_criteria),
                sanitize_cell_text(m.owner_code),
                m.status,
                m.actual_date,
                f'=IF(E{idx}="","",E{idx}-TODAY())',
                sanitize_cell_text(m.notes),
            ]
        )

    # 3. Tasks (WBS)
    ws_t = wb.create_sheet("Tasks (WBS)")
    ws_t.append(
        [
            "Number",
            "Task",
            "Sub-Tasks",
            "Owner",
            "Start",
            "Due",
            "Dependencies",
            "Effort Hours",
            "Status",
            "% Complete",
            "Days Left",
            "Notes",
        ]
    )
    tasks = db.scalars(
        _filter_col(
            select(Task).where(Task.student_id == student.id),
            Task.college_id,
            college_id,
        ).order_by(Task.sort_order, Task.number)
    ).all()
    for idx, t in enumerate(tasks, start=2):
        ws_t.append(
            [
                sanitize_cell_text(t.number),
                sanitize_cell_text(t.title),
                sanitize_cell_text("; ".join(t.sub_tasks)),
                sanitize_cell_text(t.owner_code),
                t.start_date,
                t.due_date,
                sanitize_cell_text(t.dependencies),
                t.effort_hours,
                t.status,
                t.percent_complete,
                f'=IF(F{idx}="","",F{idx}-TODAY())',
                sanitize_cell_text(t.notes),
            ]
        )

    # 4. Deadlines
    ws_d = wb.create_sheet("Deadlines")
    ws_d.append(
        [
            "School",
            "Item",
            "Due Date",
            "Due Time",
            "Source Time Zone",
            "Type",
            "Verified",
            "Submission Status",
            "Confirmation Notes",
            prev_lbl,
            up_lbl,
        ]
    )
    deadlines = db.scalars(
        _filter_col(
            select(Deadline).where(Deadline.student_id == student.id),
            Deadline.college_id,
            college_id,
        ).order_by(Deadline.due_date)
    ).all()
    for d in deadlines:
        is_prev = d.cycle == "previous" or d.cycle_group == "passed"
        cd = build_cycle_dates_pair(
            intake=student.intake,
            previous_date=(d.official_date or d.due_date) if is_prev else None,
            upcoming_official_date=(
                (d.official_date or d.due_date) if (not is_prev and not d.is_estimated) else None
            ),
            upcoming_expected_date=((d.expected_date or d.due_date) if (not is_prev and d.is_estimated) else None),
            upcoming_is_verified=d.is_verified,
            due_time=d.due_time,
            source_timezone=d.source_timezone,
        )
        ws_d.append(
            [
                sanitize_cell_text(d.school_name),
                sanitize_cell_text(d.item),
                d.due_date,
                sanitize_cell_text(d.due_time),
                sanitize_cell_text(d.source_timezone),
                d.deadline_type,
                "Yes" if d.is_verified else "No",
                d.submission_status,
                sanitize_cell_text(d.confirmation_notes),
                cd.previous_date or "Not found",
                cd.upcoming_date or "Not found",
            ]
        )

    # 5. Colleges
    ws_c = wb.create_sheet("Colleges")
    ws_c.append(
        [
            "College",
            "Short Name",
            "Country",
            "Official Domain",
            "Program",
            "Category",
            "Round",
            "Deadline",
            "Application",
            "Portfolio",
            "Recommendations",
            "School Report",
            "Test Scores",
            "Requires FAFSA",
            "FAFSA",
            "Requires CSS",
            "CSS",
            "Portal Last Checked",
            "Decision",
            "Cost",
            "Merit",
            "Need Grant",
            "Net Price",
            "Within Target",
            "Credit Policy",
            "Credential Evaluation",
            "Notes",
        ]
    )
    col_stmt = select(College).where(College.student_id == student.id)
    if college_id == "general":
        col_stmt = col_stmt.where(College.id == "__none__")
    elif college_id is not None:
        col_stmt = col_stmt.where(College.id == college_id)
    colleges = db.scalars(col_stmt.order_by(College.sort_order, College.canonical_name)).all()
    for idx, c in enumerate(colleges, start=2):
        ws_c.append(
            [
                sanitize_cell_text(c.canonical_name),
                sanitize_cell_text(c.short_name),
                sanitize_cell_text(c.country),
                sanitize_cell_text(c.official_domain),
                sanitize_cell_text(c.program),
                c.category,
                sanitize_cell_text(c.round),
                c.deadline_date,
                sanitize_cell_text(c.application_status),
                sanitize_cell_text(c.portfolio_status),
                sanitize_cell_text(c.recommendations_status),
                sanitize_cell_text(c.school_report_status),
                sanitize_cell_text(c.test_scores_status),
                "Yes" if c.requires_fafsa else "No",
                sanitize_cell_text(c.fafsa_status),
                "Yes" if c.requires_css else "No",
                sanitize_cell_text(c.css_status),
                c.portal_last_checked,
                sanitize_cell_text(c.decision),
                c.cost,
                c.merit,
                c.need_grant,
                f'=IF(AND(N(U{idx})<=0,N(V{idx})<=0),"Awaiting offer",T{idx}-U{idx}-V{idx})',
                (
                    f'=IF(ISNUMBER(W{idx}),IF(Dashboard!$B$2="","",'
                    f'IF(W{idx}<=Dashboard!$B$2,"Yes","No")),"Awaiting offer")'
                ),
                sanitize_cell_text(c.credit_policy),
                sanitize_cell_text(c.credential_evaluation),
                sanitize_cell_text(c.notes),
            ]
        )

    # 6. A-Level Grades
    ws_g = wb.create_sheet("A-Level Grades")
    ws_g.append(
        [
            "Subject",
            "Board",
            "Level",
            "Earlier Result",
            "Predicted",
            "Mock",
            "Final",
            "Change vs Predicted",
            "Notes",
        ]
    )
    grades = db.scalars(
        select(Grade).where(Grade.student_id == student.id).order_by(Grade.sort_order, Grade.subject)
    ).all()
    rank_formula = 'MATCH({col}{r},{{"U","E","D","C","B","A","A*"}},0)'
    for idx, g in enumerate(grades, start=2):
        f_rank = rank_formula.format(col="G", r=idx)
        p_rank = rank_formula.format(col="E", r=idx)
        ws_g.append(
            [
                sanitize_cell_text(g.subject),
                sanitize_cell_text(g.board),
                sanitize_cell_text(g.level),
                g.earlier_result,
                g.predicted,
                g.mock,
                g.final,
                f'=IF(OR(E{idx}="",G{idx}=""),"",{f_rank}-{p_rank})',
                sanitize_cell_text(g.notes),
            ]
        )

    # 7. Weekly Review
    ws_w = wb.create_sheet("Weekly Review")
    ws_w.append(
        [
            "Week",
            "Week Start Date",
            "Deadlines Checked",
            "Portfolio vs Gate",
            "Essays",
            "School Report / Recs",
            "Aid / Documents",
            "Portals",
            "Studies & Wellbeing",
            "Decision",
            "Next Action Owner",
        ]
    )
    reviews = db.scalars(
        _filter_col(
            select(WeeklyReview).where(WeeklyReview.student_id == student.id),
            WeeklyReview.college_id,
            college_id,
        ).order_by(WeeklyReview.week_start_date)
    ).all()
    for w in reviews:
        ws_w.append(
            [
                sanitize_cell_text(w.week_label),
                w.week_start_date,
                sanitize_cell_text(w.deadlines_checked),
                sanitize_cell_text(w.portfolio_vs_gate),
                sanitize_cell_text(w.essays),
                sanitize_cell_text(w.school_report_recs),
                sanitize_cell_text(w.aid_documents),
                sanitize_cell_text(w.portals),
                sanitize_cell_text(w.studies_wellbeing),
                sanitize_cell_text(w.decision),
                sanitize_cell_text(w.next_action_owner),
            ]
        )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


SHEET_EXPECTED_HEADERS: dict[str, list[str]] = {
    "Dashboard": ["Metric", "Value"],
    "Milestones": [
        "ID",
        "Name",
        "Phase",
        "Gate",
        "Target Date",
        "Pass Criteria",
        "Owner",
        "Status",
        "Actual Date",
        "Notes",
    ],
    "Tasks (WBS)": [
        "Number",
        "Task",
        "Sub-Tasks",
        "Owner",
        "Start",
        "Due",
        "Dependencies",
        "Effort Hours",
        "Status",
        "% Complete",
        "Notes",
    ],
    "Deadlines": [
        "School",
        "Item",
        "Due Date",
        "Due Time",
        "Source Time Zone",
        "Type",
        "Verified",
        "Submission Status",
        "Confirmation Notes",
    ],
    "Colleges": [
        "College",
        "Short Name",
        "Country",
        "Official Domain",
        "Program",
        "Category",
        "Round",
        "Deadline",
        "Application",
        "Decision",
        "Cost",
        "Merit",
        "Need Grant",
        "Notes",
    ],
    "A-Level Grades": [
        "Subject",
        "Board",
        "Level",
        "Earlier Result",
        "Predicted",
        "Mock",
        "Final",
        "Notes",
    ],
    "Weekly Review": [
        "Week",
        "Week Start Date",
        "Deadlines Checked",
        "Portfolio vs Gate",
        "Essays",
        "School Report / Recs",
        "Aid / Documents",
        "Portals",
        "Studies & Wellbeing",
        "Decision",
        "Next Action Owner",
    ],
}

FORMULA_ONLY_HEADERS = {
    "days left",
    "net price",
    "within target",
    "change vs predicted",
}

HEADER_ALIASES: dict[str, str] = {
    "code": "ID",
    "milestone": "Name",
    "wbs": "Number",
    "wbs #": "Number",
    "title": "Task",
    "university": "College",
    "status": "Status",
}


def _is_example_or_blank_row(row_vals: tuple[Any, ...], mapped_headers: dict[int, str]) -> bool:
    non_formula_vals: list[str] = []
    for idx, hdr in mapped_headers.items():
        if hdr.lower() in FORMULA_ONLY_HEADERS:
            continue
        raw = row_vals[idx] if idx < len(row_vals) else None
        if raw is None:
            continue
        s = str(raw).strip()
        if not s or s.startswith("="):
            continue
        non_formula_vals.append(s)

    if not non_formula_vals:
        return True
    first = non_formula_vals[0].lower()
    if first.startswith(("example", "e.g.", "instruction", "sample", "enter ", "note:")):
        return True
    return False


def _sheet_rows(wb: Workbook, name: str) -> list[dict[str, Any]]:
    if name not in wb.sheetnames:
        return []
    ws = wb[name]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []

    expected = SHEET_EXPECTED_HEADERS.get(name, [])
    expected_lower = {h.lower(): h for h in expected}
    expected_lower.update(HEADER_ALIASES)

    # Locate the header row dynamically within the first 10 rows
    header_row_idx = 0
    best_hits = -1
    for i, r in enumerate(rows[:10]):
        hits = sum(1 for cell in r if cell is not None and str(cell).strip().lower() in expected_lower)
        if hits > best_hits:
            best_hits = hits
            header_row_idx = i

    raw_headers = [str(h or "").strip() for h in rows[header_row_idx]]
    mapped_headers: dict[int, str] = {}
    for i, h in enumerate(raw_headers):
        if not h:
            continue
        canon = expected_lower.get(h.lower(), h)
        mapped_headers[i] = canon

    out: list[dict[str, Any]] = []
    for offset, r in enumerate(rows[header_row_idx + 1 :], start=header_row_idx + 2):
        if _is_example_or_blank_row(r, mapped_headers):
            continue
        item = {hdr: (r[i] if i < len(r) else None) for i, hdr in mapped_headers.items()}
        item["_row"] = offset
        out.append(item)
    return out


def parse_and_validate_workbook(
    file_bytes: bytes,
    student: StudentProfile,
    db: Session,
) -> dict[str, Any]:
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
    errors: list[str] = []
    duplicates: list[str] = []
    parsed: dict[str, Any] = {
        "year_one_net_price_target": None,
        "milestones": [],
        "tasks": [],
        "deadlines": [],
        "colleges": [],
        "grades": [],
        "weekly_reviews": [],
    }

    # Dashboard affordability target
    if "Dashboard" in wb.sheetnames:
        for row in _sheet_rows(wb, "Dashboard"):
            metric = str(row.get("Metric") or "").strip().lower()
            if metric == "year-one net price target":
                try:
                    parsed["year_one_net_price_target"] = _parse_float(row.get("Value"))
                except ValueError as exc:
                    errors.append(f"Dashboard row {row['_row']}: {exc}")

    # Existing keys for duplicate detection
    existing_m = {
        (m.code.lower(), m.name.lower())
        for m in db.scalars(select(Milestone).where(Milestone.student_id == student.id)).all()
    }
    existing_t = {
        (t.number.lower(), t.title.lower())
        for t in db.scalars(select(Task).where(Task.student_id == student.id)).all()
    }
    existing_c = {
        c.canonical_name.lower() for c in db.scalars(select(College).where(College.student_id == student.id)).all()
    }
    existing_d = {
        (d.school_name.lower(), d.item.lower(), str(d.due_date))
        for d in db.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    }
    existing_g = {g.subject.lower() for g in db.scalars(select(Grade).where(Grade.student_id == student.id)).all()}
    existing_w = {
        w.week_label.lower()
        for w in db.scalars(select(WeeklyReview).where(WeeklyReview.student_id == student.id)).all()
    }

    # Milestones
    seen_m: set[tuple[str, str]] = set()
    for row in _sheet_rows(wb, "Milestones"):
        rnum = row["_row"]
        code = unsanitize_imported_text(row.get("ID"))
        name = unsanitize_imported_text(row.get("Name"))
        if not code or not name:
            errors.append(f"Milestones row {rnum}: ID and Name are required")
            continue
        status_val = unsanitize_imported_text(row.get("Status")) or "Not started"
        if status_val not in VALID_STATUSES:
            errors.append(f"Milestones row {rnum}: Invalid status '{status_val}'")
            continue
        try:
            t_date = _parse_date(row.get("Target Date"))
            a_date = _parse_date(row.get("Actual Date"))
        except ValueError as exc:
            errors.append(f"Milestones row {rnum}: {exc}")
            continue

        m_key = (code.lower(), name.lower())
        is_dup = m_key in existing_m or m_key in seen_m
        if is_dup:
            duplicates.append(f"Milestones row {rnum}: duplicate '{code} - {name}'")
        seen_m.add(m_key)
        parsed["milestones"].append(
            {
                "code": code,
                "name": name,
                "phase": unsanitize_imported_text(row.get("Phase")),
                "is_gate": _parse_bool(row.get("Gate")),
                "target_date": t_date,
                "pass_criteria": unsanitize_imported_text(row.get("Pass Criteria")),
                "owner_code": unsanitize_imported_text(row.get("Owner")) or "S",
                "status": status_val,
                "actual_date": a_date,
                "notes": unsanitize_imported_text(row.get("Notes")),
                "_duplicate": is_dup,
            }
        )

    # Tasks
    seen_t: set[tuple[str, str]] = set()
    for row in _sheet_rows(wb, "Tasks (WBS)"):
        rnum = row["_row"]
        num = unsanitize_imported_text(row.get("Number"))
        title = unsanitize_imported_text(row.get("Task"))
        if not num or not title:
            errors.append(f"Tasks (WBS) row {rnum}: Number and Task are required")
            continue
        status_val = unsanitize_imported_text(row.get("Status")) or "Not started"
        if status_val not in VALID_STATUSES:
            errors.append(f"Tasks (WBS) row {rnum}: Invalid status '{status_val}'")
            continue
        try:
            s_date = _parse_date(row.get("Start"))
            d_date = _parse_date(row.get("Due"))
            effort = _parse_float(row.get("Effort Hours"))
            pct = int(_parse_float(row.get("% Complete")) or 0)
        except ValueError as exc:
            errors.append(f"Tasks (WBS) row {rnum}: {exc}")
            continue
        t_key = (num.lower(), title.lower())
        is_dup = t_key in existing_t or t_key in seen_t
        if is_dup:
            duplicates.append(f"Tasks (WBS) row {rnum}: duplicate '{num} - {title}'")
        seen_t.add(t_key)
        sub_raw = unsanitize_imported_text(row.get("Sub-Tasks"))
        parsed["tasks"].append(
            {
                "number": num,
                "title": title,
                "sub_tasks": [s.strip() for s in sub_raw.split(";") if s.strip()] if sub_raw else [],
                "owner_code": unsanitize_imported_text(row.get("Owner")) or "S",
                "start_date": s_date,
                "due_date": d_date,
                "dependencies": unsanitize_imported_text(row.get("Dependencies")),
                "effort_hours": effort,
                "status": status_val,
                "percent_complete": max(0, min(100, pct)),
                "notes": unsanitize_imported_text(row.get("Notes")),
                "_duplicate": is_dup,
            }
        )

    # Deadlines
    seen_d: set[tuple[str, str, str]] = set()
    for row in _sheet_rows(wb, "Deadlines"):
        rnum = row["_row"]
        school = unsanitize_imported_text(row.get("School"))
        item = unsanitize_imported_text(row.get("Item"))
        if not school or not item:
            errors.append(f"Deadlines row {rnum}: School and Item are required")
            continue
        try:
            due_d = _parse_date(row.get("Due Date"))
            if due_d is None:
                raise ValueError("Due Date is required")
        except ValueError as exc:
            errors.append(f"Deadlines row {rnum}: {exc}")
            continue
        d_type = unsanitize_imported_text(row.get("Type")) or "Official"
        if d_type not in VALID_DEADLINE_TYPES:
            errors.append(f"Deadlines row {rnum}: Invalid Type '{d_type}'")
            continue
        sub_st = unsanitize_imported_text(row.get("Submission Status")) or "Not yet"
        if sub_st not in VALID_SUBMISSION_STATUSES:
            errors.append(f"Deadlines row {rnum}: Invalid Submission Status '{sub_st}'")
            continue
        key = (school.lower(), item.lower(), str(due_d))
        is_dup = key in existing_d or key in seen_d
        if is_dup:
            duplicates.append(f"Deadlines row {rnum}: duplicate deadline '{school} - {item}'")
        seen_d.add(key)
        parsed["deadlines"].append(
            {
                "school_name": school,
                "item": item,
                "due_date": due_d,
                "due_time": unsanitize_imported_text(row.get("Due Time")) or None,
                "source_timezone": unsanitize_imported_text(row.get("Source Time Zone")) or None,
                "deadline_type": d_type,
                "is_verified": _parse_bool(row.get("Verified")),
                "submission_status": sub_st,
                "confirmation_notes": unsanitize_imported_text(row.get("Confirmation Notes")),
                "_duplicate": is_dup,
            }
        )

    # Colleges
    seen_c: set[str] = set()
    for row in _sheet_rows(wb, "Colleges"):
        rnum = row["_row"]
        cname = unsanitize_imported_text(row.get("College"))
        if not cname:
            errors.append(f"Colleges row {rnum}: College name is required")
            continue
        cat = unsanitize_imported_text(row.get("Category")) or "Target"
        if cat not in VALID_CATEGORIES:
            errors.append(f"Colleges row {rnum}: Invalid Category '{cat}'")
            continue
        try:
            d_date = _parse_date(row.get("Deadline"))
            p_date = _parse_date(row.get("Portal Last Checked"))
            cost = _parse_float(row.get("Cost"))
            merit = _parse_float(row.get("Merit"))
            need_grant = _parse_float(row.get("Need Grant"))
        except ValueError as exc:
            errors.append(f"Colleges row {rnum}: {exc}")
            continue
        is_dup = cname.lower() in existing_c or cname.lower() in seen_c
        if is_dup:
            duplicates.append(f"Colleges row {rnum}: duplicate College '{cname}'")
        seen_c.add(cname.lower())
        parsed["colleges"].append(
            {
                "canonical_name": cname,
                "short_name": unsanitize_imported_text(row.get("Short Name")),
                "country": unsanitize_imported_text(row.get("Country")) or "USA",
                "official_domain": unsanitize_imported_text(row.get("Official Domain")),
                "program": unsanitize_imported_text(row.get("Program")),
                "category": cat,
                "round": unsanitize_imported_text(row.get("Round")) or "RD",
                "deadline_date": d_date,
                "application_status": unsanitize_imported_text(row.get("Application")) or "Not started",
                "portfolio_status": unsanitize_imported_text(row.get("Portfolio")) or "Not started",
                "recommendations_status": unsanitize_imported_text(row.get("Recommendations")) or "Not started",
                "school_report_status": unsanitize_imported_text(row.get("School Report")) or "Not started",
                "test_scores_status": unsanitize_imported_text(row.get("Test Scores")) or "Not started",
                "requires_fafsa": _parse_bool(row.get("Requires FAFSA")),
                "fafsa_status": unsanitize_imported_text(row.get("FAFSA")) or "N/A",
                "requires_css": _parse_bool(row.get("Requires CSS")),
                "css_status": unsanitize_imported_text(row.get("CSS")) or "N/A",
                "portal_last_checked": p_date,
                "decision": unsanitize_imported_text(row.get("Decision")) or "Pending",
                "cost": cost,
                "merit": merit,
                "need_grant": need_grant,
                "credit_policy": unsanitize_imported_text(row.get("Credit Policy")),
                "credential_evaluation": unsanitize_imported_text(row.get("Credential Evaluation")),
                "notes": unsanitize_imported_text(row.get("Notes")),
                "_duplicate": is_dup,
            }
        )

    # A-Level Grades
    seen_g: set[str] = set()
    for row in _sheet_rows(wb, "A-Level Grades"):
        rnum = row["_row"]
        subj = unsanitize_imported_text(row.get("Subject"))
        if not subj:
            errors.append(f"A-Level Grades row {rnum}: Subject is required")
            continue
        vals = {
            k: unsanitize_imported_text(row.get(label)).upper()
            for k, label in (
                ("earlier_result", "Earlier Result"),
                ("predicted", "Predicted"),
                ("mock", "Mock"),
                ("final", "Final"),
            )
        }
        bad = [f"{k}={v}" for k, v in vals.items() if v not in VALID_GRADES]
        if bad:
            errors.append(f"A-Level Grades row {rnum}: Invalid grade(s) {', '.join(bad)}")
            continue
        is_dup = subj.lower() in existing_g or subj.lower() in seen_g
        if is_dup:
            duplicates.append(f"A-Level Grades row {rnum}: duplicate Subject '{subj}'")
        seen_g.add(subj.lower())
        parsed["grades"].append(
            {
                "subject": subj,
                "board": unsanitize_imported_text(row.get("Board")),
                "level": unsanitize_imported_text(row.get("Level")) or "A-Level",
                **vals,
                "notes": unsanitize_imported_text(row.get("Notes")),
                "_duplicate": is_dup,
            }
        )

    # Weekly Review
    seen_w: set[str] = set()
    for row in _sheet_rows(wb, "Weekly Review"):
        rnum = row["_row"]
        wlabel = unsanitize_imported_text(row.get("Week"))
        if not wlabel:
            errors.append(f"Weekly Review row {rnum}: Week is required")
            continue
        try:
            wdate = _parse_date(row.get("Week Start Date"))
            if wdate is None:
                raise ValueError("Week Start Date is required")
        except ValueError as exc:
            errors.append(f"Weekly Review row {rnum}: {exc}")
            continue
        is_dup = wlabel.lower() in existing_w or wlabel.lower() in seen_w
        if is_dup:
            duplicates.append(f"Weekly Review row {rnum}: duplicate Week '{wlabel}'")
        seen_w.add(wlabel.lower())
        parsed["weekly_reviews"].append(
            {
                "week_label": wlabel,
                "week_start_date": wdate,
                "deadlines_checked": unsanitize_imported_text(row.get("Deadlines Checked")),
                "portfolio_vs_gate": unsanitize_imported_text(row.get("Portfolio vs Gate")),
                "essays": unsanitize_imported_text(row.get("Essays")),
                "school_report_recs": unsanitize_imported_text(row.get("School Report / Recs")),
                "aid_documents": unsanitize_imported_text(row.get("Aid / Documents")),
                "portals": unsanitize_imported_text(row.get("Portals")),
                "studies_wellbeing": unsanitize_imported_text(row.get("Studies & Wellbeing")),
                "decision": unsanitize_imported_text(row.get("Decision")),
                "next_action_owner": unsanitize_imported_text(row.get("Next Action Owner")) or "S",
                "_duplicate": is_dup,
            }
        )

    return {
        "errors": errors,
        "duplicates": duplicates,
        "counts": {
            "milestones": len(parsed["milestones"]),
            "tasks": len(parsed["tasks"]),
            "deadlines": len(parsed["deadlines"]),
            "colleges": len(parsed["colleges"]),
            "grades": len(parsed["grades"]),
            "weekly_reviews": len(parsed["weekly_reviews"]),
        },
        "year_one_net_price_target": parsed["year_one_net_price_target"],
        "parsed": parsed,
    }


def commit_excel_import(
    file_bytes: bytes,
    student: StudentProfile,
    db: Session,
    duplicate_strategy: str = "skip",
) -> dict[str, Any]:
    preview = parse_and_validate_workbook(file_bytes, student, db)
    if preview["errors"]:
        raise ValueError("; ".join(preview["errors"]))

    parsed = preview["parsed"]
    inserted = 0
    skipped = 0
    updated = 0

    try:
        if parsed["year_one_net_price_target"] is not None:
            student.year_one_net_price_target = parsed["year_one_net_price_target"]

        for item in parsed["milestones"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                if duplicate_strategy == "update":
                    existing = db.scalar(
                        select(Milestone).where(
                            Milestone.student_id == student.id,
                            Milestone.code == item["code"],
                            Milestone.name == item["name"],
                        )
                    )
                    if existing:
                        for k, v in item.items():
                            setattr(existing, k, v)
                        updated += 1
                        continue
                skipped += 1
                continue
            db.add(Milestone(student_id=student.id, **item))
            inserted += 1

        for item in parsed["tasks"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                if duplicate_strategy == "update":
                    existing_t = db.scalar(
                        select(Task).where(
                            Task.student_id == student.id,
                            Task.number == item["number"],
                            Task.title == item["title"],
                        )
                    )
                    if existing_t:
                        for k, v in item.items():
                            setattr(existing_t, k, v)
                        updated += 1
                        continue
                skipped += 1
                continue
            db.add(Task(student_id=student.id, **item))
            inserted += 1

        for item in parsed["deadlines"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                skipped += 1
                continue
            db.add(Deadline(student_id=student.id, **item))
            inserted += 1

        for item in parsed["colleges"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                if duplicate_strategy == "update":
                    existing_c = db.scalar(
                        select(College).where(
                            College.student_id == student.id,
                            College.canonical_name == item["canonical_name"],
                        )
                    )
                    if existing_c:
                        for k, v in item.items():
                            setattr(existing_c, k, v)
                        updated += 1
                        continue
                skipped += 1
                continue
            db.add(College(student_id=student.id, **item))
            inserted += 1

        for item in parsed["grades"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                if duplicate_strategy == "update":
                    existing_g = db.scalar(
                        select(Grade).where(
                            Grade.student_id == student.id,
                            Grade.subject == item["subject"],
                        )
                    )
                    if existing_g:
                        for k, v in item.items():
                            setattr(existing_g, k, v)
                        updated += 1
                        continue
                skipped += 1
                continue
            db.add(Grade(student_id=student.id, **item))
            inserted += 1

        for item in parsed["weekly_reviews"]:
            is_dup = item.pop("_duplicate", False)
            if is_dup:
                skipped += 1
                continue
            db.add(WeeklyReview(student_id=student.id, **item))
            inserted += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"inserted": inserted, "updated": updated, "skipped": skipped}
