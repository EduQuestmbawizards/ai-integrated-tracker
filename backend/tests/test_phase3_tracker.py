from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import Deadline, Milestone, Notification, StudentProfile, Task
from app.schemas.search_report import AddToTrackerRequest
from app.services.search_report_service import _parse_section_items
from app.services.tracker_builder import build_and_commit_tracker
from tests.conftest import register_and_login


def _make_student(
    client: TestClient, db_session: Session, email: str = "p3@example.com"
) -> tuple[dict, StudentProfile]:
    auth = register_and_login(client, db_session, email, "Password123!", "Phase3 Student")
    h = {"X-CSRF-Token": auth["csrf_token"]}
    res = client.post(
        "/api/students",
        json={"full_name": "Phase3 Student", "target_country": "UK", "intake": "Fall 2027"},
        headers=h,
    )
    assert res.status_code == 201
    sid = res.json()["id"]
    student = db_session.get(StudentProfile, sid)
    assert student is not None
    return h, student


def test_case1_dedupes_13_jan_across_sections_with_extra_sources(client: TestClient, db_session: Session):
    _, student = _make_student(client, db_session, "p3_c1@example.com")
    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        official_domain="imperial.ac.uk",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "deadlines",
                "label": "UCAS Application Deadline",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "official_date": "2027-01-13",
                "due_time": "18:00",
                "source_timezone": "Europe/London",
                "verification_status": "Verified",
                "source_tag": "Official",
                "source_url": "https://www.imperial.ac.uk/business-school/study/undergraduate/economics-finance-data-science/",
                "cycle_group": "current",
            },
            {
                "section": "how_to_apply",
                "label": "Application Deadline",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "official_date": "2027-01-13",
                "due_time": "18:00",
                "source_timezone": "Europe/London",
                "verification_status": "Verified",
                "source_tag": "Official",
                "source_url": "https://www.ucas.com/applying/applying-to-university/dates-and-deadlines-for-uni-applications",
                "cycle_group": "current",
            },
        ],
        preview_only=False,
    )
    res = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    assert res.created_deadlines == 1
    dls = db_session.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    assert len(dls) == 1
    assert dls[0].due_date == date(2027, 1, 13)
    assert "ucas.com" in dls[0].confirmation_notes


def test_case2_non_deadline_facts_and_cost_sitting_stripped(client: TestClient, db_session: Session, monkeypatch):
    _, student = _make_student(client, db_session, "p3_c2@example.com")
    monkeypatch.setattr(
        "app.services.search_report_service.verify_fact_source",
        lambda **kwargs: "Verified",
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    ov_items = _parse_section_items(
        raw_items=[
            {
                "label": "Official Admissions URL",
                "value": "https://www.imperial.ac.uk/study/courses/undergraduate/economics-finance-data-science/",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "source_url": "https://www.imperial.ac.uk/study/courses/undergraduate/economics-finance-data-science/",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="overview",
        citations=[],
        now=now,
    )
    assert ov_items[0].due_date is None
    assert ov_items[0].date_type is None

    cost_items = _parse_section_items(
        raw_items=[
            {
                "label": "Tuition Fee",
                "value": "£44,800 per year",
                "sitting_start": "2027-01-04",
                "sitting_end": "2027-01-08",
                "registration_deadline": "2026-12-18",
                "source_url": "https://www.imperial.ac.uk/study/fees-and-funding/tuition-fees/",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="cost",
        citations=[],
        now=now,
    )
    assert cost_items[0].sitting_start is None
    assert cost_items[0].sitting_end is None
    assert cost_items[0].registration_deadline is None
    assert cost_items[0].due_date is None

    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "overview",
                "label": "Official Admissions URL",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
            },
            {
                "section": "requirements",
                "label": "Statement of Purpose (SOP)/Essays",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
            },
            {
                "section": "deadlines",
                "label": "UCAS Application Deadline",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        requirements_items=[
            {
                "label": "Personal Statement / SOP",
                "value": "Required via UCAS",
                "source_url": "https://www.imperial.ac.uk/",
            }
        ],
        preview_only=False,
    )
    res = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    assert res.created_deadlines == 1
    tasks = db_session.scalars(select(Task).where(Task.student_id == student.id)).all()
    essay_tasks = [t for t in tasks if "Draft Personal Statement" in t.title]
    assert len(essay_tasks) == 1
    assert essay_tasks[0].official_deadline == date(2027, 1, 13)


def test_case3_excludes_post_deadline_sitting_and_opening_dates(client: TestClient, db_session: Session):
    _, student = _make_student(client, db_session, "p3_c3@example.com")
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
            },
            {
                "section": "deadlines",
                "label": "UCAS Application Opening",
                "date_type": "application_opening",
                "due_date": "2026-09-01",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
            {
                "section": "deadlines",
                "label": "TMUA Test Sitting 1 (Next Cycle Expected)",
                "date_type": "test_date",
                "due_date": "2027-10-12",
                "sitting_start": "2027-10-12",
                "is_estimated": True,
                "source_tag": "Expected (estimated from last year)",
            },
        ],
        preview_only=False,
    )
    res = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    assert res.created_deadlines == 1
    dls = db_session.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    assert [d.item for d in dls] == ["UCAS Application Deadline"]


def test_case4_tmua_registration_verified_vs_unverified(client: TestClient, db_session: Session):
    _, student1 = _make_student(client, db_session, "p3_c4a@example.com")
    req_verified = AddToTrackerRequest(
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
            },
            {
                "section": "deadlines",
                "label": "TMUA Registration Deadline",
                "date_type": "test_registration",
                "due_date": "2026-12-21",
                "verification_status": "Verified",
                "source_tag": "Official",
                "source_url": "https://esat-tmua.ac.uk/dates-and-costs/",
            },
        ],
        preview_only=False,
    )
    build_and_commit_tracker(req_verified, student1, db_session, today_override=date(2026, 12, 16))
    dls1 = db_session.scalars(select(Deadline).where(Deadline.student_id == student1.id)).all()
    assert any(d.item == "TMUA Registration Deadline" and d.due_date == date(2026, 12, 21) for d in dls1)
    reg_task1 = db_session.scalar(
        select(Task).where(Task.student_id == student1.id, Task.title == "Imperial: Register for TMUA")
    )
    assert reg_task1 is not None
    assert reg_task1.official_deadline == date(2026, 12, 21)
    assert "Needs verification" not in reg_task1.target_label

    _, student2 = _make_student(client, db_session, "p3_c4b@example.com")
    req_unverified = AddToTrackerRequest(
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
            },
            {
                "section": "deadlines",
                "label": "TMUA Test Sitting 2",
                "date_type": "test_date",
                "due_date": "2027-01-04",
                "sitting_start": "2027-01-04",
                "sitting_end": "2027-01-08",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        preview_only=False,
    )
    build_and_commit_tracker(req_unverified, student2, db_session, today_override=date(2026, 12, 16))
    reg_task2 = db_session.scalar(
        select(Task).where(Task.student_id == student2.id, Task.title == "Imperial: Register for TMUA")
    )
    assert reg_task2 is not None
    assert reg_task2.official_deadline is None
    assert reg_task2.due_date == date(2026, 12, 16)
    assert "Urgent" in reg_task2.target_label
    assert "Needs verification" in reg_task2.target_label


def test_case5_scholarship_requires_scholarship_specific_evidence(
    client: TestClient, db_session: Session, monkeypatch
):
    _, student = _make_student(client, db_session, "p3_c5@example.com")
    monkeypatch.setattr(
        "app.services.search_report_service.verify_fact_source",
        lambda **kwargs: "Verified",
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    parsed_bad = _parse_section_items(
        raw_items=[
            {
                "label": "Business School Excellence Award",
                "value": "Merit award",
                "evidence": "UCAS equal consideration deadline is 13 January 2027",
                "date_type": "scholarship_deadline",
                "due_date": "2027-01-13",
                "source_url": "https://www.imperial.ac.uk/business-school/study/undergraduate/economics-finance-data-science/",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="scholarships",
        citations=[],
        now=now,
    )
    assert parsed_bad[0].due_date is None

    req = AddToTrackerRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        program="BSc Economics, Finance and Data Science",
        deadlines=[
            {
                "section": "scholarships",
                "label": "Copied Course Deadline Award",
                "value": "£5,000",
                "evidence": "UCAS application deadline 13 Jan 2027",
                "date_type": "scholarship_deadline",
                "due_date": "2027-01-13",
            },
            {
                "section": "scholarships",
                "label": "Imperial Inspires Scholarship",
                "value": "£15,000 per year",
                "evidence": (
                    "Scholarship application deadline is 5 February 2027 for Imperial Inspires Scholarship."
                ),
                "date_type": "scholarship_deadline",
                "due_date": "2027-02-05",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        preview_only=False,
    )
    res = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    assert res.created_deadlines == 1
    dls = db_session.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    assert [d.item for d in dls] == ["Imperial Inspires Scholarship"]


def test_case6_and_idempotency_missing_item_marked_needs_recheck_and_double_run_stable(
    client: TestClient, db_session: Session
):
    _, student = _make_student(client, db_session, "p3_c6@example.com")
    run1_req = AddToTrackerRequest(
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
                "section": "scholarships",
                "label": "Imperial Inspires Scholarship",
                "value": "£15,000 per year",
                "evidence": "Imperial Inspires Scholarship deadline is 5 February 2027.",
                "date_type": "scholarship_deadline",
                "due_date": "2027-02-05",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        scholarships_items=[{"label": "Imperial Inspires Scholarship", "value": "£15,000 per year"}],
        preview_only=False,
    )
    r1 = build_and_commit_tracker(run1_req, student, db_session, today_override=date(2026, 12, 16))
    assert r1.created_college is True
    assert r1.created_milestones == 12
    assert r1.created_deadlines == 2
    assert r1.created_tasks > 0

    # Re-run exact same payload -> counts must be 0
    r2 = build_and_commit_tracker(run1_req, student, db_session, today_override=date(2026, 12, 16))
    assert r2.created_college is False
    assert r2.created_milestones == 0
    assert r2.created_deadlines == 0
    assert r2.created_tasks == 0
    assert r2.created_reminders == 0

    # Mark one task Done before run 3
    first_task = db_session.scalar(select(Task).where(Task.student_id == student.id))
    assert first_task is not None
    first_task.status = "Done"
    db_session.commit()

    # Later run omits Imperial Inspires Scholarship -> NEVER delete/cancel; mark Needs recheck
    run3_req = AddToTrackerRequest(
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
            }
        ],
        scholarships_items=[],
        preview_only=False,
    )
    r3 = build_and_commit_tracker(run3_req, student, db_session, today_override=date(2026, 12, 16))
    assert r3.needs_recheck_count >= 1
    inspires_dl = db_session.scalar(
        select(Deadline).where(Deadline.student_id == student.id, Deadline.item == "Imperial Inspires Scholarship")
    )
    assert inspires_dl is not None
    assert inspires_dl.reminders_enabled is True
    assert "Needs recheck" in inspires_dl.confirmation_notes
    db_session.refresh(first_task)
    assert first_task.status == "Done"


def test_milestones_tight_timeline_undated_and_reminders_reschedule_cancel(
    client: TestClient, db_session: Session
):
    h, student = _make_student(client, db_session, "p3_mr@example.com")
    # No deadline -> all milestones undated with Waiting for deadline (no today+90 fallback)
    no_dl_req = AddToTrackerRequest(
        canonical_name="Test Uni",
        short_name="TU",
        country="UK",
        program="BSc Data Science",
        deadlines=[],
        generate_full_milestones=True,
        preview_only=False,
    )
    build_and_commit_tracker(no_dl_req, student, db_session, today_override=date(2026, 12, 16))
    ms = db_session.scalars(select(Milestone).where(Milestone.student_id == student.id)).all()
    assert len(ms) == 12
    assert all(m.target_date is None for m in ms)
    assert all("Waiting for deadline" in m.pass_criteria for m in ms)

    # Reminders: 30/14/7/2 days, reschedule on due_date change, cancel on Submitted
    dl_res = client.post(
        f"/api/students/{student.id}/deadlines",
        json={
            "school_name": "Imperial College London",
            "item": "UCAS Application Deadline",
            "due_date": (date.today() + timedelta_days(10)).isoformat(),
            "deadline_type": "Official",
            "is_verified": True,
        },
        headers=h,
    )
    assert dl_res.status_code == 201
    dl_id = dl_res.json()["id"]
    rems = client.get(f"/api/students/{student.id}/reminders", headers=h).json()
    assert {r["threshold_days"] for r in rems} == {30, 14}

    # Move deadline to +15 days -> reschedules future reminders (14, 7, 2 days >= today)
    upd1 = client.patch(
        f"/api/students/{student.id}/deadlines/{dl_id}",
        json={"due_date": (date.today() + timedelta_days(15)).isoformat()},
        headers=h,
    )
    assert upd1.status_code == 200
    notifs1 = db_session.scalars(select(Notification).where(Notification.deadline_id == dl_id)).all()
    assert {n.threshold_days for n in notifs1} == {14, 7, 2}

    # Mark Submitted -> cancels all notifications
    upd2 = client.patch(
        f"/api/students/{student.id}/deadlines/{dl_id}",
        json={"submission_status": "Submitted"},
        headers=h,
    )
    assert upd2.status_code == 200
    notifs2 = db_session.scalars(select(Notification).where(Notification.deadline_id == dl_id)).all()
    assert notifs2 == []


def test_official_test_provider_enrichment_and_failure_reason(monkeypatch):
    from types import SimpleNamespace

    from app.schemas.search_report import SearchReportItem
    from app.services.search_report_service import _enrich_test_provider_details

    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    it = SearchReportItem(
        label="TMUA Test Sitting 2",
        value="4-8 January 2027",
        date_type="test_date",
        due_date="2027-01-04",
        sitting_start="2027-01-04",
        sitting_end="2027-01-08",
        last_checked_at=now,
    )

    class _FakeResp:
        output_text = (
            '{"registration_deadline": "2026-12-21", "registration_time": "18:00", '
            '"registration_timezone": "Europe/London", "results_date": "2027-02-08", '
            '"scores_auto_sent": true, "scores_required_before_submission": false, '
            '"source_url": "https://esat-tmua.ac.uk/deadlines/", "evidence": "21 Dec 2026"}'
        )

    fake_adapter = SimpleNamespace(
        client=SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: _FakeResp()))
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **kw: ("Official", True),
    )
    _enrich_test_provider_details([it], "Fall 2027", now, "openai", "gpt-4o-mini", fake_adapter)
    assert it.registration_verified is True
    assert it.registration_deadline == "2026-12-21"
    assert it.registration_time == "18:00"
    assert it.registration_timezone == "Europe/London"
    assert it.results_date == "2027-02-08"
    assert it.scores_auto_sent is True
    assert it.scores_required_before_submission is False

    # Failure case records clear lookup error
    it_fail = SearchReportItem(
        label="TMUA Test Sitting 2",
        value="4-8 January 2027",
        date_type="test_date",
        due_date="2027-01-04",
        sitting_start="2027-01-04",
        last_checked_at=now,
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **kw: ("Unverified", False),
    )
    _enrich_test_provider_details([it_fail], "Fall 2027", now, "openai", "gpt-4o-mini", fake_adapter)
    assert it_fail.registration_verified is False
    assert it_fail.registration_lookup_error is not None
    assert "Could not verify" in it_fail.registration_lookup_error


def test_event_dates_scores_after_submission_and_dependency_chain(client: TestClient, db_session: Session):
    _, student = _make_student(client, db_session, "p3_ev@example.com")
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
                "registration_time": "18:00",
                "registration_timezone": "Europe/London",
                "registration_source_url": "https://esat-tmua.ac.uk/deadlines/",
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
    build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))

    # Event sitting is marked Event (not deadline) with no reminders
    sit_dl = db_session.scalar(
        select(Deadline).where(Deadline.student_id == student.id, Deadline.item == "TMUA Test Sitting 2")
    )
    assert sit_dl is not None
    assert sit_dl.deadline_type == "Event"
    assert sit_dl.reminders_enabled is False

    # M3 does not precede/block M9 when results arrive after submission (2027-02-08)
    m3 = db_session.scalar(select(Milestone).where(Milestone.student_id == student.id, Milestone.code == "M3"))
    m9 = db_session.scalar(select(Milestone).where(Milestone.student_id == student.id, Milestone.code == "M9"))
    assert m3 is not None and m9 is not None
    assert m3.target_date == date(2027, 2, 8)
    assert m9.target_date == date(2027, 1, 10)

    tasks = {t.title: t for t in db_session.scalars(select(Task).where(Task.student_id == student.id)).all()}
    reg_due = tasks["Imperial: Register for TMUA"].due_date
    prep_due = tasks["Imperial: Prepare for TMUA"].due_date
    sit_due = tasks["Imperial: Sit TMUA"].due_date
    sub_due = tasks["Imperial: Submit application"].due_date
    conf_due = tasks["Imperial: Save submission confirmation"].due_date
    assert reg_due is not None and reg_due < date(2026, 12, 21)
    assert prep_due is not None and prep_due < date(2027, 1, 4)
    assert sit_due is not None and date(2027, 1, 4) <= sit_due <= date(2027, 1, 8)
    assert "Imperial: Confirm TMUA scores automatically delivered" in tasks
    assert sub_due == m9.target_date
    assert conf_due is not None and sub_due is not None and conf_due > sub_due

    # No dated task is due before any task it depends on
    for t in tasks.values():
        if t.dependencies and t.due_date is not None:
            dep = tasks.get(t.dependencies)
            if dep and dep.due_date is not None:
                assert t.due_date >= dep.due_date


def test_preview_reminders_match_persisted_db_rows_and_by_invitation_scholarship(
    client: TestClient, db_session: Session
):
    _, student = _make_student(client, db_session, "p3_rem@example.com")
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
            },
            {
                "section": "scholarships",
                "label": "Imperial Inspires Scholarship",
                "value": "£15,000 per year",
                "evidence": "Imperial Inspires Scholarship deadline is 5 February 2027.",
                "date_type": "scholarship_deadline",
                "due_date": "2027-02-05",
                "verification_status": "Verified",
                "source_tag": "Official",
            },
        ],
        scholarships_items=[
            {"label": "Imperial Inspires Scholarship", "value": "£15,000 per year"},
            {
                "label": "President's Undergraduate Scholarship",
                "value": "£5,000 — by invitation only",
                "evidence": "Awarded by invitation to top applicants.",
            },
        ],
        generate_full_milestones=True,
        preview_only=True,
    )
    prev = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    prev_rems = [it for it in prev.items if it.kind == "reminder"]

    req.preview_only = False
    r1 = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    db_notifs = db_session.scalars(select(Notification).where(Notification.student_id == student.id)).all()
    assert len(prev_rems) == r1.created_reminders == len(db_notifs)

    r2 = build_and_commit_tracker(req, student, db_session, today_override=date(2026, 12, 16))
    assert r2.created_reminders == 0

    inv_task = db_session.scalar(
        select(Task).where(
            Task.student_id == student.id,
            Task.title == "Imperial: Apply for President's Undergraduate Scholarship (if invited)",
        )
    )
    assert inv_task is not None
    assert "if invited" in inv_task.notes.lower()


def timedelta_days(n: int):
    from datetime import timedelta

    return timedelta(days=n)
