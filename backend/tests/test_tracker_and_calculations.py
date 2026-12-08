from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from app.services.calculations import (
    compute_deadline_timing,
    compute_grade_change,
    compute_net_price,
    compute_percent_done,
    compute_within_target,
    is_css_applicable,
    is_fafsa_applicable,
)


def test_net_price_and_within_target_rules():
    # Zero merit and zero need_grant -> Awaiting offer (None), never compare sticker cost
    assert compute_net_price(80000, 0, 0) is None
    assert compute_net_price(80000, None, None) is None
    assert compute_within_target(None, 50000) is None

    # Positive merit -> computed net price and within_target
    np = compute_net_price(80000, 35000, 0)
    assert np == 45000.0
    assert compute_within_target(np, 50000) is True
    assert compute_within_target(np, 40000) is False


def test_deadline_timing_never_invents_time_and_handles_dst():
    ref = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)

    # No time / no timezone -> ist_datetime is None
    ist_str, is_ov, days_left = compute_deadline_timing(date(2026, 11, 10), None, None, ref)
    assert ist_str is None
    assert is_ov is False
    assert days_left == 9

    # Time without timezone -> still None
    ist_str2, _, _ = compute_deadline_timing(date(2026, 11, 10), "23:59", None, ref)
    assert ist_str2 is None

    # Summer (PDT = UTC-7 -> IST UTC+5:30 is +12h30m)
    ist_summer, _, _ = compute_deadline_timing(
        date(2026, 7, 1), "12:00", "America/Los_Angeles", ref
    )
    assert ist_summer == "2026-07-02 00:30 IST"

    # Winter (PST = UTC-8 -> IST UTC+5:30 is +13h30m)
    ist_winter, _, _ = compute_deadline_timing(
        date(2026, 12, 1), "12:00", "America/Los_Angeles", ref
    )
    assert ist_winter == "2026-12-02 01:30 IST"


def test_grade_change_rules():
    # Blank until both predicted and final exist
    assert compute_grade_change("A", "") is None
    assert compute_grade_change("", "A*") is None
    # Positive means improved
    assert compute_grade_change("B", "A*") == 2
    assert compute_grade_change("A*", "A") == -1
    assert compute_grade_change("A", "A") == 0


def test_fafsa_css_eligibility():
    assert is_fafsa_applicable(True, "India") is False
    assert is_fafsa_applicable(True, "USA") is True
    assert is_fafsa_applicable(False, "USA") is False
    assert is_css_applicable(True, True) is True
    assert is_css_applicable(True, False) is False


def test_percent_done_excludes_dropped():
    assert compute_percent_done(2, 4) == 50.0
    assert compute_percent_done(0, 0) == 0.0


def test_tracker_crud_dashboard_and_role_matrix(client: TestClient):
    # Register Student and create profile
    r = client.post(
        "/api/auth/register",
        json={
            "email": "filmstudent@example.com",
            "password": "Password123!",
            "full_name": "Film Student",
            "role": "Student",
        },
    )
    csrf = r.json()["csrf_token"]
    h = {"X-CSRF-Token": csrf}

    s = client.post(
        "/api/students",
        json={
            "full_name": "Film Student",
            "target_country": "USA",
            "target_course": "Film Production",
            "citizenship": "India",
            "aid_needed": True,
            "year_one_net_price_target": 55000,
        },
        headers=h,
    ).json()
    sid = s["id"]

    # Create college with 0 merit/grant -> Awaiting offer
    c1 = client.post(
        f"/api/students/{sid}/colleges",
        json={
            "canonical_name": "University of Southern California",
            "short_name": "USC",
            "country": "USA",
            "requires_fafsa": True,
            "requires_css": True,
            "cost": 90000,
            "merit": 0,
            "need_grant": 0,
            "application_status": "Done",
        },
        headers=h,
    ).json()
    assert c1["net_price"] is None
    assert c1["net_price_display"] == "Awaiting offer"
    assert c1["within_target"] is None
    assert c1["show_fafsa"] is False  # India citizenship -> FAFSA not applicable
    assert c1["show_css"] is True  # aid_needed=True + requires_css=True

    # Create milestones (1 Done, 1 Dropped, 1 In progress -> 50% done excluding Dropped)
    client.post(
        f"/api/students/{sid}/milestones",
        json={"code": "M1", "name": "Shortlist", "status": "Done"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid}/milestones",
        json={"code": "M2", "name": "Portfolio", "status": "In progress"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid}/milestones",
        json={"code": "M3", "name": "Old Gate", "status": "Dropped"},
        headers=h,
    )

    # Create grade
    g = client.post(
        f"/api/students/{sid}/grades",
        json={"subject": "Mathematics", "predicted": "B", "mock": "A", "final": ""},
        headers=h,
    ).json()
    assert g["change_vs_predicted"] is None
    g2 = client.patch(
        f"/api/students/{sid}/grades/{g['id']}",
        json={"final": "A*"},
        headers=h,
    ).json()
    assert g2["change_vs_predicted"] == 2

    # Dashboard check
    dash = client.get(f"/api/students/{sid}/dashboard").json()
    m_stats = next(t for t in dash["trackers"] if t["tracker"] == "Milestones")
    assert m_stats["total"] == 3
    assert m_stats["done"] == 1
    assert m_stats["percent_done"] == 50.0

    # Invite Parent and verify Parent can edit tasks (EDIT_COLLAB) but NOT colleges (EDIT_TRACKER)
    inv = client.post(
        f"/api/students/{sid}/invites",
        json={"invited_email": "mom@example.com", "role": "Parent", "owner_code": "M"},
        headers=h,
    ).json()

    client.post("/api/auth/logout")
    rp = client.post(
        "/api/auth/register",
        json={
            "email": "mom@example.com",
            "password": "Password123!",
            "full_name": "Mom",
            "role": "Parent",
        },
    )
    hp = {"X-CSRF-Token": rp.json()["csrf_token"]}
    client.post("/api/invites/accept", json={"token": inv["invite_token"]}, headers=hp)

    # Parent can create a task
    t_res = client.post(
        f"/api/students/{sid}/tasks",
        json={"number": "1.1", "title": "Book visa slot", "owner_code": "M"},
        headers=hp,
    )
    assert t_res.status_code == 201

    # Parent cannot create a college
    c_res = client.post(
        f"/api/students/{sid}/colleges",
        json={"canonical_name": "NYU"},
        headers=hp,
    )
    assert c_res.status_code == 403
