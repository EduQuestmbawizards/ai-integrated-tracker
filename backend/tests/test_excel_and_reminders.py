import io
from datetime import date, timedelta

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from tests.conftest import register_and_login


def test_excel_round_trip_formulas_duplicates_and_reminders(
    client: TestClient, db_session: Session, monkeypatch, tmp_path
):
    monkeypatch.setattr("app.services.storage_service.LOCAL_UPLOAD_ROOT", tmp_path)
    auth = register_and_login(
        client, db_session, "excel@example.com", "Password123!", "Excel Student"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}

    s1 = client.post(
        "/api/students",
        json={
            "full_name": "Excel Student",
            "target_country": "USA",
            "year_one_net_price_target": 48000,
        },
        headers=h,
    ).json()
    sid1 = s1["id"]

    # Populate all modules + formula-injection string
    client.post(
        f"/api/students/{sid1}/milestones",
        json={"code": "M1", "name": "=HYPERLINK(\"http://evil\",\"Click\")", "status": "Done"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/tasks",
        json={"number": "1.1", "title": "Draft essay", "owner_code": "S", "status": "In progress"},
        headers=h,
    )
    due_soon = (date.today() + timedelta(days=5)).isoformat()
    client.post(
        f"/api/students/{sid1}/deadlines",
        json={
            "school_name": "NYU",
            "item": "Tisch Portfolio",
            "due_date": due_soon,
            "deadline_type": "Official",
            "is_verified": True,
        },
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/colleges",
        json={
            "canonical_name": "New York University",
            "short_name": "NYU",
            "cost": 85000,
            "merit": 40000,
            "need_grant": 0,
        },
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/grades",
        json={"subject": "Film Studies", "predicted": "A", "final": "A*"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/weekly-reviews",
        json={"week_label": "Week 1", "week_start_date": "2026-12-07", "decision": "On track"},
        headers=h,
    )

    # Reminders check (due in 5 days -> triggers 30, 14, 7-day reminders)
    rem_res = client.get(f"/api/students/{sid1}/reminders", headers=h)
    assert rem_res.status_code == 200
    rems = rem_res.json()
    thresholds = {x["threshold_days"] for x in rems}
    assert {30, 14, 7}.issubset(thresholds)
    mark = client.post(f"/api/students/{sid1}/reminders/{rems[0]['id']}/read", headers=h)
    assert mark.status_code == 200
    assert mark.json()["is_read"] is True

    # Export workbook
    exp = client.get(f"/api/students/{sid1}/excel/export", headers=h)
    assert exp.status_code == 200
    wb = load_workbook(io.BytesIO(exp.content), data_only=False)
    assert set(wb.sheetnames) == {
        "Dashboard",
        "Milestones",
        "Tasks (WBS)",
        "Deadlines",
        "Colleges",
        "A-Level Grades",
        "Weekly Review",
    }
    # Check formula preservation and formula-injection escaping
    assert str(wb["Dashboard"]["B2"].value) == "48000.0" or wb["Dashboard"]["B2"].value == 48000
    assert str(wb["Milestones"]["B2"].value).startswith("'=HYPERLINK")
    assert str(wb["Colleges"]["W2"].value).startswith("=IF(")
    assert str(wb["A-Level Grades"]["H2"].value).startswith("=IF(")

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    # Re-import into same student -> detects duplicates
    prev_dup = client.post(
        f"/api/students/{sid1}/excel/preview",
        files={"file": ("tracker.xlsx", exp.content, xlsx_mime)},
        headers=h,
    )
    assert prev_dup.status_code == 200
    assert len(prev_dup.json()["duplicates"]) >= 5

    # Round-trip import into a fresh student
    s2 = client.post(
        "/api/students",
        json={"full_name": "Imported Student"},
        headers=h,
    ).json()
    sid2 = s2["id"]
    commit_res = client.post(
        f"/api/students/{sid2}/excel/commit",
        files={"file": ("tracker.xlsx", exp.content, xlsx_mime)},
        data={"duplicate_strategy": "skip"},
        headers=h,
    )
    assert commit_res.status_code == 200
    assert commit_res.json()["inserted"] == 6

    # Affordability target preserved
    s2_after = client.get(f"/api/students/{sid2}", headers=h).json()
    assert s2_after["year_one_net_price_target"] == 48000.0
    # All modules populated
    assert len(client.get(f"/api/students/{sid2}/milestones", headers=h).json()) == 1
    assert len(client.get(f"/api/students/{sid2}/tasks", headers=h).json()) == 1
    assert len(client.get(f"/api/students/{sid2}/deadlines", headers=h).json()) == 1
    assert len(client.get(f"/api/students/{sid2}/colleges", headers=h).json()) == 1
    assert len(client.get(f"/api/students/{sid2}/grades", headers=h).json()) == 1
    assert len(client.get(f"/api/students/{sid2}/weekly-reviews", headers=h).json()) == 1


def test_excel_multi_college_event_na_closed_roundtrip(
    client: TestClient, db_session: Session, monkeypatch, tmp_path
):
    monkeypatch.setattr("app.services.storage_service.LOCAL_UPLOAD_ROOT", tmp_path)
    auth = register_and_login(
        client, db_session, "excel2@example.com", "Password123!", "Multi College Excel"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
    sid1 = client.post("/api/students", json={"full_name": "Student A"}, headers=h).json()["id"]
    sid2 = client.post("/api/students", json={"full_name": "Student B"}, headers=h).json()["id"]

    # Two colleges both using M1 / 1.1, plus N/A milestone, Closed for this cycle task, Event & Opening deadlines
    assert (
        client.post(
            f"/api/students/{sid1}/milestones",
            json={"code": "M1", "name": "Imperial: Research", "status": "N/A"},
            headers=h,
        ).status_code
        == 201
    )
    client.post(
        f"/api/students/{sid1}/milestones",
        json={"code": "M1", "name": "Tsinghua: Research", "status": "Not started"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/tasks",
        json={"number": "1.1", "title": "Imperial: Task 1", "status": "Closed for this cycle"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/tasks",
        json={"number": "1.1", "title": "Tsinghua: Task 1", "status": "Not started"},
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/deadlines",
        json={
            "school_name": "Imperial",
            "item": "TMUA Sitting 2",
            "due_date": "2027-01-04",
            "deadline_type": "Event",
        },
        headers=h,
    )
    client.post(
        f"/api/students/{sid1}/deadlines",
        json={
            "school_name": "Tsinghua",
            "item": "Application Opening",
            "due_date": "2026-11-21",
            "deadline_type": "Opening",
        },
        headers=h,
    )

    exp = client.get(f"/api/students/{sid1}/excel/export", headers=h)
    assert exp.status_code == 200
    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    prev = client.post(
        f"/api/students/{sid2}/excel/preview",
        files={"file": ("multi.xlsx", exp.content, xlsx_mime)},
        headers=h,
    )
    assert prev.status_code == 200
    assert prev.json()["errors"] == []
    assert prev.json()["duplicates"] == []
    assert prev.json()["counts"]["milestones"] == 2
    assert prev.json()["counts"]["tasks"] == 2
    assert prev.json()["counts"]["deadlines"] == 2

    commit = client.post(
        f"/api/students/{sid2}/excel/commit",
        files={"file": ("multi.xlsx", exp.content, xlsx_mime)},
        data={"duplicate_strategy": "skip"},
        headers=h,
    )
    assert commit.status_code == 200
    assert commit.json()["inserted"] == 6
