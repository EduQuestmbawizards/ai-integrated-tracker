from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import (
    College,
    Deadline,
    Milestone,
    StudentAccess,
    StudentProfile,
    Task,
)
from app.schemas.search_report import AddToTrackerRequest, ProgramCheckRequest
from app.services.calculations import compute_deadline_timing
from app.services.email_service import dispatch_due_reminder_emails
from app.services.search_report_service import _parse_section_items, check_program_exists
from app.services.tracker_builder import build_and_commit_tracker
from tests.conftest import register_and_login


def _make_student(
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


def test_invitation_negative_open_day_and_mixed_scholarships_page(
    client: TestClient, db_session: Session, monkeypatch
):
    _, _, student = _make_student(client, db_session, "p5_inv@example.com", "Inv Student")
    page_text = (
        "All prospective students are invited to our open day in London. "
        "The Imperial Inspires Scholarship is awarded by invitation only to eligible offer holders. "
        "The Global Merit Award is open to all undergraduate applicants."
    )
    monkeypatch.setattr(
        "app.services.search_report_service.fetch_page_text_safe",
        lambda url, timeout_seconds=8.0: page_text,
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_fact_source",
        lambda **kw: "Verified",
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    items = _parse_section_items(
        raw_items=[
            {
                "label": "Imperial Inspires Scholarship",
                "value": "£15,000 per year",
                "evidence": "",
                "source_url": "https://www.imperial.ac.uk/study/fees-and-funding/scholarships/",
            },
            {
                "label": "Global Merit Award",
                "value": "£5,000 per year",
                "evidence": "",
                "source_url": "https://www.imperial.ac.uk/study/fees-and-funding/scholarships/",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="scholarships",
        citations=[],
        now=now,
    )
    assert (
        items[0].evidence
        == "The Imperial Inspires Scholarship is awarded by invitation only to eligible offer holders."
    )
    assert "[" not in items[0].evidence  # Never append generated text
    assert items[1].evidence == ""  # Open day "invited" must NOT trigger on Global Merit Award

    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Imperial College London",
            short_name="Imperial",
            country="UK",
            program="BSc EFDS",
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
            scholarships_items=[it.model_dump(mode="json") for it in items],
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    titles = {t.title for t in db_session.scalars(select(Task).where(Task.student_id == student.id)).all()}
    assert "Imperial: Apply for Imperial Inspires Scholarship (if invited)" in titles
    assert "Imperial: Apply for Global Merit Award" in titles
    assert "Imperial: Apply for Global Merit Award (if invited)" not in titles


def test_unread_count_and_reminder_emails_fixed_clock_and_no_duplicate_send(
    client: TestClient, db_session: Session, monkeypatch
):
    h, _, student = _make_student(client, db_session, "p5_mail@example.com", "Mail Student")
    sent_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.services.email_service._send_smtp_raw",
        lambda to, subj, body: sent_calls.append((to, subj)),
    )

    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Imperial College London",
            short_name="Imperial",
            country="UK",
            program="BSc EFDS",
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
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )

    # On 2026-12-16: only immediate 0d alert is counted; 2d (2026-12-19) is hidden
    c_before = client.get(f"/api/students/{student.id}/reminders/unread-count?as_of=2026-12-16", headers=h).json()
    assert c_before["unread_count"] == 1

    logs_1 = dispatch_due_reminder_emails(db_session, ref_today=date(2026, 12, 16))
    assert len(logs_1) == 1
    assert len(sent_calls) == 1
    # Calling again on same day does NOT re-send
    logs_1_dup = dispatch_due_reminder_emails(db_session, ref_today=date(2026, 12, 16))
    assert len(logs_1_dup) == 0
    assert len(sent_calls) == 1

    # On 2026-12-19: 2d reminder becomes visible in unread count and is emailed once
    c_after = client.get(f"/api/students/{student.id}/reminders/unread-count?as_of=2026-12-19", headers=h).json()
    assert c_after["unread_count"] == 2
    logs_2 = dispatch_due_reminder_emails(db_session, ref_today=date(2026, 12, 19))
    assert len(logs_2) == 1
    assert len(sent_calls) == 2
    logs_2_dup = dispatch_due_reminder_emails(db_session, ref_today=date(2026, 12, 19))
    assert len(logs_2_dup) == 0


def test_authorization_create_update_delete_blocked_for_other_unlinked_readonly_and_revoked(
    client: TestClient, db_session: Session
):
    h1, _, s1 = _make_student(client, db_session, "p5_own@example.com", "Owner Student")
    m_id = client.post(
        f"/api/students/{s1.id}/milestones",
        json={"code": "M1", "name": "Owner M1"},
        headers=h1,
    ).json()["id"]
    t_id = client.post(
        f"/api/students/{s1.id}/tasks",
        json={"number": "1.1", "title": "Owner Task"},
        headers=h1,
    ).json()["id"]
    d_id = client.post(
        f"/api/students/{s1.id}/deadlines",
        json={"school_name": "Imperial", "item": "UCAS", "due_date": "2027-01-13"},
        headers=h1,
    ).json()["id"]
    c_id = client.post(
        f"/api/students/{s1.id}/colleges",
        json={"canonical_name": "Imperial College London"},
        headers=h1,
    ).json()["id"]
    w_id = client.post(
        f"/api/students/{s1.id}/weekly-reviews",
        json={"week_label": "W1", "week_start_date": "2026-12-14"},
        headers=h1,
    ).json()["id"]

    # Another student -> 403 on create, update, delete
    h2, _, _ = _make_student(client, db_session, "p5_other@example.com", "Other Student")
    assert (
        client.post(f"/api/students/{s1.id}/tasks", json={"number": "1.2", "title": "X"}, headers=h2).status_code
        == 403
    )
    assert (
        client.patch(f"/api/students/{s1.id}/tasks/{t_id}", json={"status": "Done"}, headers=h2).status_code == 403
    )
    assert client.delete(f"/api/students/{s1.id}/tasks/{t_id}", headers=h2).status_code == 403
    assert (
        client.patch(f"/api/students/{s1.id}/milestones/{m_id}", json={"status": "Done"}, headers=h2).status_code
        == 403
    )
    assert client.delete(f"/api/students/{s1.id}/deadlines/{d_id}", headers=h2).status_code == 403
    assert client.delete(f"/api/students/{s1.id}/colleges/{c_id}", headers=h2).status_code == 403
    assert client.delete(f"/api/students/{s1.id}/weekly-reviews/{w_id}", headers=h2).status_code == 403

    # Unlinked parent -> 403
    client.cookies.clear()
    p_auth = register_and_login(
        client, db_session, "p5_parent@example.com", "Password123!", "Parent", role="Parent"
    )
    hp = {"X-CSRF-Token": p_auth["csrf_token"]}
    assert (
        client.post(f"/api/students/{s1.id}/milestones", json={"code": "M2", "name": "X"}, headers=hp).status_code
        == 403
    )

    # Linked Parent -> allowed collab, 403 on Student-only college delete; once revoked -> 403 on all C/U/D
    db_session.add(
        StudentAccess(
            student_id=s1.id,
            user_id=p_auth["user"]["id"],
            invited_email="p5_parent@example.com",
            role="Parent",
            status="Active",
        )
    )
    db_session.commit()
    assert client.get(f"/api/students/{s1.id}/tasks", headers=hp).status_code == 200
    assert client.delete(f"/api/students/{s1.id}/colleges/{c_id}", headers=hp).status_code == 403

    p_user = db_session.get(
        __import__("app.models.models", fromlist=["User"]).User, p_auth["user"]["id"]
    )
    assert p_user is not None
    p_user.approval_status = "revoked"
    db_session.commit()
    assert (
        client.post(f"/api/students/{s1.id}/tasks", json={"number": "1.3", "title": "X"}, headers=hp).status_code
        == 403
    )
    assert (
        client.patch(f"/api/students/{s1.id}/tasks/{t_id}", json={"status": "Done"}, headers=hp).status_code == 403
    )
    assert client.delete(f"/api/students/{s1.id}/tasks/{t_id}", headers=hp).status_code == 403


def test_phase5_spec_1_imperial_bba_not_offered_nothing_added(
    client: TestClient, db_session: Session, monkeypatch
):
    _, _, student = _make_student(client, db_session, "p5_s1@example.com", "Spec1 Student")
    monkeypatch.setattr(
        "app.services.search_report_service._call_with_retry",
        lambda fn, **kw: type(
            "R",
            (),
            {
                "output_text": (
                    '{"status": "not_offered", "canonical_program": "", '
                    '"closest_programs": ["BSc Economics, Finance and Data Science"], '
                    '"source_url": "https://www.imperial.ac.uk/study/courses/", '
                    '"evidence": "Imperial does not offer a BBA.", "reason": "Not offered"}'
                ),
                "usage": None,
            },
        )(),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from app.core.config import get_settings

    get_settings.cache_clear()
    res = check_program_exists(
        ProgramCheckRequest(
            canonical_name="Imperial College London",
            official_domain="imperial.ac.uk",
            course="BBA",
            degree_level="Undergraduate",
            intake="Fall 2027",
        )
    )
    assert res.status == "not_offered"
    assert db_session.scalars(select(College).where(College.student_id == student.id)).all() == []


def test_phase5_spec_2_3_4_5_imperial_efds_fixed_clock_16_dec_2026(client: TestClient, db_session: Session):
    _, _, student = _make_student(client, db_session, "p5_s2@example.com", "Spec2 Student")
    fixed_today = date(2026, 12, 16)
    ist_str, _, _ = compute_deadline_timing(
        date(2027, 1, 13), "18:00", "Europe/London", datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
    )
    assert ist_str == "2027-01-13 23:30 IST"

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
                "due_time": "18:00",
                "source_timezone": "Europe/London",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
            {
                "section": "deadlines",
                "label": "TMUA Test Sitting 2",
                "date_type": "test_date",
                "due_date": "2027-01-04",
                "sitting_start": "2027-01-04",
                "sitting_end": "2027-01-08",
                "registration_deadline": "2026-12-21",
                "registration_verified": True,
                "results_date": "2027-02-08",
                "scores_auto_sent": True,
                "scores_required_before_submission": False,
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        requirements_items=[{"label": "TMUA", "value": "Required"}],
        generate_full_milestones=True,
        preview_only=False,
    )
    r1 = build_and_commit_tracker(req, student, db_session, today_override=fixed_today)
    tasks = db_session.scalars(select(Task).where(Task.student_id == student.id)).all()
    assert any("TMUA" in t.title for t in tasks)
    m9 = db_session.scalar(select(Milestone).where(Milestone.student_id == student.id, Milestone.code == "M9"))
    assert m9 is not None and m9.target_date is not None and m9.target_date <= date(2027, 1, 13)

    # Spec 3: no generated target date before today or after its deadline
    for t in tasks:
        if t.due_date is not None:
            assert t.due_date >= fixed_today
            if t.official_deadline is not None and "Save submission confirmation" not in t.title:
                assert t.due_date <= t.official_deadline

    # Spec 4 & 5: clicking Add to tracker twice gives 0 new records, and Done task stays Done
    done_t = tasks[0]
    done_t.status = "Done"
    db_session.commit()
    r2 = build_and_commit_tracker(req, student, db_session, today_override=fixed_today)
    assert (r2.created_college, r2.created_milestones, r2.created_deadlines, r2.created_tasks) == (
        False,
        0,
        0,
        0,
    )
    assert r1.created_tasks == len(tasks)
    db_session.refresh(done_t)
    assert done_t.status == "Done"


def test_phase5_spec_9_us_university_ea_and_rd_with_dst(client: TestClient, db_session: Session):
    _, _, student = _make_student(client, db_session, "p5_us@example.com", "US Student")
    # Oct 15, 2026 in America/New_York is EDT (UTC-4) -> 23:59 EDT = 2026-10-16 09:29 IST
    ea_ist, _, _ = compute_deadline_timing(
        date(2026, 10, 15), "23:59", "America/New_York", datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    )
    # Jan 15, 2027 in America/New_York is EST (UTC-5) -> 23:59 EST = 2027-01-16 10:29 IST
    rd_ist, _, _ = compute_deadline_timing(
        date(2027, 1, 15), "23:59", "America/New_York", datetime(2026, 12, 16, 0, 0, tzinfo=timezone.utc)
    )
    assert ea_ist == "2026-10-16 09:29 IST"
    assert rd_ist == "2027-01-16 10:29 IST"

    res = build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="New York University",
            short_name="NYU",
            country="USA",
            program="BS Computer Science",
            deadlines=[
                {
                    "section": "deadlines",
                    "label": "Early Action",
                    "date_type": "application_deadline",
                    "due_date": "2026-11-01",
                    "due_time": "23:59",
                    "source_timezone": "America/New_York",
                    "verification_status": "Verified",
                    "source_tag": "Official",
                },
                {
                    "section": "deadlines",
                    "label": "Regular Decision",
                    "date_type": "application_deadline",
                    "due_date": "2027-01-15",
                    "due_time": "23:59",
                    "source_timezone": "America/New_York",
                    "verification_status": "Verified",
                    "source_tag": "Official",
                },
            ],
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    assert res.created_deadlines == 2
    dls = db_session.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    assert {d.item for d in dls} == {"Early Action", "Regular Decision"}
