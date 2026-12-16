from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import Deadline, StudentProfile
from app.schemas.search_report import AddToTrackerRequest
from app.services.search_report_service import _parse_section_items
from app.services.tracker_builder import build_and_commit_tracker
from app.services.url_verifier import is_official_domain
from tests.conftest import register_and_login


def _make_student(client: TestClient, db_session: Session, email: str) -> tuple[dict[str, str], StudentProfile]:
    auth = register_and_login(client, db_session, email, "Password123!", "BC Student")
    h = {"X-CSRF-Token": auth["csrf_token"]}
    sid = client.post(
        "/api/students",
        json={"full_name": "BC Student", "target_country": "USA", "intake": "Fall 2027"},
        headers=h,
    ).json()["id"]
    s = db_session.get(StudentProfile, sid)
    assert s is not None
    return h, s


def test_part_a_official_sibling_subdomain_tsinghua():
    assert (
        is_official_domain(
            "https://international.join-tsinghua.edu.cn/Admission1/Schedule.htm",
            "tsinghua.edu.cn",
        )
        is True
    )
    assert is_official_domain("https://fake-tsinghua.com/Admission", "tsinghua.edu.cn") is False


def test_part_b_5_tier_fallback_conflict_upgrade_and_user_edit_preserved(
    client: TestClient, db_session: Session, monkeypatch
):
    h, student = _make_student(client, db_session, "partb@example.com")
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **kw: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    parsed = _parse_section_items(
        raw_items=[
            {
                "label": "Round 2",
                "value": "28 Feb 2027",
                "date_type": "application_deadline",
                "due_date": "2027-02-28",
                "source_url": "https://international.join-tsinghua.edu.cn/Admission1/Schedule.htm",
                "evidence": "21 Nov 2026 to 28 Feb 2027",
            },
            {
                "label": "Round 2",
                "value": "15 Mar 2027",
                "date_type": "application_deadline",
                "due_date": "2027-03-15",
                "source_url": "https://www.topuniversities.com/tsinghua",
                "evidence": "Third party estimate 15 Mar 2027",
            },
        ],
        req_domain="tsinghua.edu.cn",
        sec_name="deadlines",
        citations=[],
        now=now,
    )
    assert parsed[0].source_tag == "Verified"
    assert parsed[1].source_tag == "Unverified (topuniversities.com)"

    # 1. Start with Unverified only -> creates provisional deadline labelled "Confirm on official site"
    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Tsinghua University",
            short_name="Tsinghua",
            country="China",
            official_domain="tsinghua.edu.cn",
            program="Information Management and Information Systems",
            cost_year_one=30000.0,
            cost_currency="CNY",
            deadlines=[parsed[1].model_dump(mode="json")],
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    dl = db_session.scalar(select(Deadline).where(Deadline.student_id == student.id))
    assert dl is not None
    assert dl.due_date == date(2027, 3, 15)
    assert "Confirm on official site" in dl.confirmation_notes
    assert dl.reminders_enabled is True

    # 2. Better-tier Official Verified replaces Unverified automatically and records conflict
    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Tsinghua University",
            short_name="Tsinghua",
            country="China",
            official_domain="tsinghua.edu.cn",
            program="Information Management and Information Systems",
            deadlines=[parsed[0].model_dump(mode="json"), parsed[1].model_dump(mode="json")],
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    db_session.refresh(dl)
    assert dl.due_date == date(2027, 2, 28)
    assert dl.is_verified is True
    assert "Conflict:" in dl.confirmation_notes

    # 3. User manually edits date -> subsequent AI re-run MUST NOT overwrite user edit
    client.patch(
        f"/api/students/{student.id}/deadlines/{dl.id}",
        json={"due_date": "2027-02-25"},
        headers=h,
    )
    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Tsinghua University",
            short_name="Tsinghua",
            country="China",
            official_domain="tsinghua.edu.cn",
            program="Information Management and Information Systems",
            deadlines=[parsed[0].model_dump(mode="json")],
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    db_session.refresh(dl)
    assert dl.due_date == date(2027, 2, 25)
    assert "User edited" in dl.confirmation_notes


def test_part_c1_currency_inference_and_inr_conversion(client: TestClient, db_session: Session):
    h, student = _make_student(client, db_session, "partc1@example.com")
    build_and_commit_tracker(
        AddToTrackerRequest(
            canonical_name="Tsinghua University",
            short_name="Tsinghua",
            country="China",
            program="IMIS",
            cost_year_one=30000.0,
            cost_currency="CNY",
            generate_full_milestones=True,
            preview_only=False,
        ),
        student,
        db_session,
        today_override=date(2026, 12, 16),
    )
    cols = client.get(f"/api/students/{student.id}/colleges", headers=h).json()
    assert len(cols) == 1
    assert cols[0]["cost"] == 30000.0
    assert cols[0]["cost_currency"] == "CNY"
    assert cols[0]["cost_inr"] == 351000.0
    client.patch(
        f"/api/students/{student.id}/colleges/{cols[0]['id']}",
        json={"merit": 5000, "need_grant": 0, "decision": "Accepted"},
        headers=h,
    )
    cols2 = client.get(f"/api/students/{student.id}/colleges", headers=h).json()
    assert cols2[0]["net_price_display"].startswith("CNY ")
