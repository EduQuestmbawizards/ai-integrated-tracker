from __future__ import annotations

import io
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import Milestone, Notification, StudentAccess, StudentProfile, Task, User
from app.schemas.search_report import AddToTrackerRequest
from app.services.search_report_service import _parse_section_items
from app.services.tracker_builder import build_and_commit_tracker
from tests.conftest import register_and_login


def _setup_student(
    client: TestClient, db_session: Session, email: str, name: str
) -> tuple[dict[str, str], str, StudentProfile]:
    auth = register_and_login(client, db_session, email, "Password123!", name)
    h = {"X-CSRF-Token": auth["csrf_token"]}
    sid = client.post(
        "/api/students",
        json={"full_name": name, "target_country": "UK", "intake": "Fall 2027"},
        headers=h,
    ).json()["id"]
    student = db_session.get(StudentProfile, sid)
    assert student is not None
    return h, auth["user"]["id"], student


def test_fix1_internal_submission_3_days_before_official_and_early_lors(
    client: TestClient, db_session: Session
):
    _, _, student = _setup_student(client, db_session, "p4_sub@example.com", "Sub Student")
    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "deadlines",
                "label": "UCAS Application Deadline",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "verification_status": "Verified",
                "source_tag": "Official",
            }
        ],
        requirements_items=[{"label": "Academic Reference (LOR)", "value": "1 referee"}],
        generate_full_milestones=True,
        preview_only=False,
    )
    build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    ms = {
        m.code: m
        for m in db_session.scalars(select(Milestone).where(Milestone.student_id == student.id)).all()
    }
    # M9 Submitted is 3 days before 2027-01-13 -> 2027-01-10, official visible in pass_criteria
    assert ms["M9"].target_date == date(2027, 1, 10)
    assert "2027-01-13" in ms["M9"].pass_criteria
    # M5 LORs requested starts early (before or on M3)
    assert ms["M5"].target_date is not None and ms["M3"].target_date is not None
    assert ms["M5"].target_date <= ms["M3"].target_date

    tasks = {
        t.title: t
        for t in db_session.scalars(select(Task).where(Task.student_id == student.id)).all()
    }
    sub_t = tasks["Imperial: Submit application"]
    conf_t = tasks["Imperial: Save submission confirmation"]
    assert sub_t.due_date == date(2027, 1, 10)
    assert sub_t.official_deadline == date(2027, 1, 13)
    assert conf_t.due_date == date(2027, 1, 11)
    assert conf_t.due_date > sub_t.due_date


def test_fix2_by_invitation_scholarship_from_page_and_how_to_apply(
    client: TestClient, db_session: Session, monkeypatch
):
    _, _, student = _setup_student(client, db_session, "p4_inv@example.com", "Inv Student")
    monkeypatch.setattr(
        "app.services.search_report_service.fetch_page_text_safe",
        lambda url, timeout_seconds=8.0: "Imperial Inspires Scholarship is awarded by invitation only.",
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_fact_source",
        lambda **kw: "Verified",
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    sch_items = _parse_section_items(
        raw_items=[
            {
                "label": "Imperial Inspires Scholarship",
                "value": "£15,000 per year",
                "evidence": "Awarded to undergraduate students.",
                "source_url": "https://www.imperial.ac.uk/study/fees-and-funding/scholarships/",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="scholarships",
        citations=[],
        now=now,
    )
    assert "invitation" in sch_items[0].evidence.lower()

    # Also test detection when invitation wording comes from linked how_to_apply_items
    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "deadlines",
                "label": "UCAS Application Deadline",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "verification_status": "Verified",
                "source_tag": "Official",
            }
        ],
        scholarships_items=[{"label": "Dean's Merit Award", "value": "£10,000 per year"}],
        how_to_apply_items=[
            {"label": "Scholarships", "value": "Dean's Merit Award is by invitation only."}
        ],
        generate_full_milestones=True,
        preview_only=False,
    )
    build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    t = db_session.scalar(
        select(Task).where(
            Task.student_id == student.id,
            Task.title == "Imperial: Apply for Dean's Merit Award (if invited)",
        )
    )
    assert t is not None


def test_fix3_and_fix4_immediate_alert_within_7_days_and_future_hidden_until_due(
    client: TestClient, db_session: Session
):
    h, _, student = _setup_student(client, db_session, "p4_notif@example.com", "Notif Student")
    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "deadlines",
                "label": "TMUA Registration Deadline",
                "date_type": "test_registration",
                "due_date": "2026-12-21",
                "verification_status": "Verified",
                "source_tag": "Official",
            }
        ],
        generate_full_milestones=True,
        preview_only=False,
    )
    build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))

    # DB has BOTH threshold=0 (immediate: Due in 5 day(s)) and threshold=2 (scheduled 2026-12-19)
    all_db = db_session.scalars(
        select(Notification).where(Notification.student_id == student.id)
    ).all()
    assert {n.threshold_days for n in all_db} == {0, 2}

    # On 2026-12-16: only immediate alert (threshold=0) is visible; future 2d reminder is hidden
    before = client.get(f"/api/students/{student.id}/reminders?as_of=2026-12-16", headers=h).json()
    assert [r["threshold_days"] for r in before] == [0]
    assert "Due in 5 day(s)" in before[0]["message"]

    # On 2026-12-19: scheduled 2d reminder becomes visible alongside immediate alert
    after = client.get(f"/api/students/{student.id}/reminders?as_of=2026-12-19", headers=h).json()
    assert {r["threshold_days"] for r in after} == {0, 2}


def test_phase4_cross_tab_consistency_two_universities_and_rbac_isolation(
    client: TestClient, db_session: Session
):
    h1, uid1, s1 = _setup_student(client, db_session, "p4_u1@example.com", "Student One")

    r_imp = build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Imperial College London",
            short_name="Imperial",
            country="UK",
            program="BSc EFDS",
            cost_year_one=44800.0,
            deadlines=[
                {
                    "section": "deadlines",
                    "label": "UCAS Application Deadline",
                    "date_type": "application_deadline",
                    "due_date": "2027-01-13",
                    "verification_status": "Verified",
                    "source_tag": "Official",
                }
            ],
            requirements_items=[{"label": "Personal Statement", "value": "Required"}],
            generate_full_milestones=True,
            preview_only=False,
        ),
        s1,
        db_session,
        today_override=date(2026, 12, 16),
    )
    r_cu = build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="University of Colorado Boulder",
            short_name="CU Boulder",
            country="USA",
            program="BS Computer Science",
            cost_year_one=62000.0,
            deadlines=[
                {
                    "section": "deadlines",
                    "label": "Regular Decision",
                    "date_type": "application_deadline",
                    "due_date": "2027-01-15",
                    "verification_status": "Verified",
                    "source_tag": "Official",
                }
            ],
            requirements_items=[{"label": "Common App Essay", "value": "Required"}],
            generate_full_milestones=True,
            preview_only=False,
        ),
        s1,
        db_session,
        today_override=date(2026, 12, 16),
    )
    imp_id = r_imp.college_id
    cu_id = r_cu.college_id
    assert imp_id and cu_id and imp_id != cu_id

    client.post(
        f"/api/students/{s1.id}/weekly-reviews",
        json={
            "college_id": imp_id,
            "week_label": "W1",
            "week_start_date": "2026-12-14",
            "decision": "On track",
        },
        headers=h1,
    )

    # All tabs return identical counts when filtered by Imperial vs CU Boulder vs All
    dash_imp = client.get(f"/api/students/{s1.id}/dashboard?college_id={imp_id}", headers=h1).json()
    ms_imp = client.get(f"/api/students/{s1.id}/milestones?college_id={imp_id}", headers=h1).json()
    tasks_imp = client.get(f"/api/students/{s1.id}/tasks?college_id={imp_id}", headers=h1).json()
    dls_imp = client.get(f"/api/students/{s1.id}/deadlines?college_id={imp_id}", headers=h1).json()
    cols_imp = client.get(f"/api/students/{s1.id}/colleges?college_id={imp_id}", headers=h1).json()
    wr_imp = client.get(f"/api/students/{s1.id}/weekly-reviews?college_id={imp_id}", headers=h1).json()

    tracker_totals = {t["tracker"]: t["total"] for t in dash_imp["trackers"]}
    assert len(cols_imp) == 1 and cols_imp[0]["canonical_name"] == "Imperial College London"
    assert len(ms_imp) == 12 and all(m["college_id"] == imp_id for m in ms_imp)
    assert tracker_totals["Milestones"] == len(ms_imp)
    assert tracker_totals["Tasks"] == len(tasks_imp) and all(t["college_id"] == imp_id for t in tasks_imp)
    assert tracker_totals["Deadlines"] == len(dls_imp) == 1 and dls_imp[0]["college_id"] == imp_id
    assert tracker_totals["Colleges"] == len(cols_imp) == 1
    assert len(wr_imp) == 1 and wr_imp[0]["college_id"] == imp_id

    # Excel export filtered by imp_id matches exact counts
    exp = client.get(f"/api/students/{s1.id}/excel/export?college_id={imp_id}", headers=h1)
    assert exp.status_code == 200
    wb = load_workbook(io.BytesIO(exp.content), data_only=False)
    assert wb["Colleges"].max_row - 1 == 1
    assert wb["Milestones"].max_row - 1 == 12
    assert wb["Tasks (WBS)"].max_row - 1 == len(tasks_imp)
    assert wb["Deadlines"].max_row - 1 == 1

    # Admin view reads the exact same records and counts
    settings = get_settings()
    admin_user = db_session.scalar(select(User).where(User.email == settings.admin_email))
    if admin_user is None:
        admin_user = User(
            email=settings.admin_email,
            password_hash="x",
            full_name="Admin",
            role="Admin",
            approval_status="approved",
        )
        db_session.add(admin_user)
        db_session.commit()
    from app.core.security import create_access_token

    admin_tok = create_access_token(admin_user.id, admin_user.email, admin_user.role)
    client.cookies.set("access_token", admin_tok)
    adm_res = client.get(f"/api/admin/students/{uid1}").json()
    client.cookies.clear()
    bundle = adm_res["profiles"][0]
    assert len(bundle["colleges"]) == 2
    assert len(bundle["milestones"]) == 24
    assert len(bundle["deadlines"]) == 2
    assert len(bundle["weekly_reviews"]) == 1

    # Another student, unlinked parent/counselor, and revoked access are all blocked (403)
    h2, _, _ = _setup_student(client, db_session, "p4_other@example.com", "Other Student")
    for ep in ("dashboard", "milestones", "tasks", "deadlines", "colleges", "weekly-reviews", "reminders"):
        assert client.get(f"/api/students/{s1.id}/{ep}", headers=h2).status_code == 403

    parent_auth = register_and_login(
        client, db_session, "p4_parent@example.com", "Password123!", "Parent", role="Parent"
    )
    hp = {"X-CSRF-Token": parent_auth["csrf_token"]}
    assert client.get(f"/api/students/{s1.id}/dashboard", headers=hp).status_code == 403

    # Link parent, confirm access works, then revoke parent user -> immediately blocked (403)
    db_session.add(
        StudentAccess(
            student_id=s1.id,
            user_id=parent_auth["user"]["id"],
            invited_email="p4_parent@example.com",
            role="Parent",
            status="Active",
        )
    )
    db_session.commit()
    assert client.get(f"/api/students/{s1.id}/dashboard", headers=hp).status_code == 200

    p_user = db_session.get(User, parent_auth["user"]["id"])
    assert p_user is not None
    p_user.approval_status = "revoked"
    db_session.commit()
    assert client.get(f"/api/students/{s1.id}/dashboard", headers=hp).status_code == 403
