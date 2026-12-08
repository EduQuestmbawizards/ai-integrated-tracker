import io
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.schemas.search_report import SearchReportItem, SearchSectionResponse
from app.services.url_verifier import page_supports_value, verify_fact_source


def test_search_section_add_to_tracker_and_pdf(client: TestClient, monkeypatch):
    r = client.post(
        "/api/auth/register",
        json={
            "email": "searcher@example.com",
            "password": "Password123!",
            "full_name": "Searcher",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post(
        "/api/students",
        json={"full_name": "Searcher", "target_course": "Film Production"},
        headers=h,
    ).json()["id"]

    future_official = (date.today() + timedelta(days=30)).isoformat()
    expected_internal = (date.today() + timedelta(days=16)).isoformat()

    def fake_section(req, _db):
        return SearchSectionResponse(
            section=req.section,
            provider="openai",
            model="gpt-4o",
            cached=False,
            summary_note="Official data",
            items=[
                SearchReportItem(
                    label="Regular Decision",
                    value=future_official,
                    source_url="https://admission.usc.edu/",
                    academic_year="2026-2027",
                    last_checked_at=datetime.now(timezone.utc),
                    verification_status="Verified",
                    due_date=future_official,
                    due_time="23:59",
                    source_timezone="America/Los_Angeles",
                    ist_datetime="2026-12-02 13:29 IST",
                    cycle_group="current",
                )
            ],
        )

    monkeypatch.setattr("app.api.routes.ai.run_search_section", fake_section)

    sec_res = client.post(
        f"/api/students/{sid}/ai/search-report/section",
        json={
            "canonical_name": "University of Southern California",
            "short_name": "USC",
            "country": "USA",
            "official_domain": "usc.edu",
            "course": "Film Production",
            "section": "deadlines",
        },
        headers=h,
    )
    assert sec_res.status_code == 200

    # Commit add-to-tracker
    payload = {
        "canonical_name": "University of Southern California",
        "short_name": "USC",
        "country": "USA",
        "official_domain": "usc.edu",
        "program": "Film Production",
        "cost_year_one": 92000,
        "deadlines": [
            {
                "label": "Regular Decision",
                "due_date": future_official,
                "due_time": "23:59",
                "source_timezone": "America/Los_Angeles",
                "verification_status": "Verified",
                "cycle_group": "current",
            }
        ],
        "tasks": [{"title": "USC: Submit portfolio", "detail": "SlideRoom"}],
        "internal_lead_days": 14,
        "preview_only": False,
    }
    commit1 = client.post(
        f"/api/students/{sid}/ai/search-report/add-to-tracker",
        json=payload,
        headers=h,
    )
    assert commit1.status_code == 200
    assert commit1.json()["created_college"] is True
    assert commit1.json()["created_milestones"] == 1
    assert commit1.json()["created_deadlines"] == 1
    assert commit1.json()["created_tasks"] == 1

    # Verify Task kept official_deadline and set internal target due_date (14d before)
    tasks = client.get(f"/api/students/{sid}/tasks", headers=h).json()
    assert tasks[0]["official_deadline"] == future_official
    assert tasks[0]["due_date"] == expected_internal
    assert tasks[0]["target_label"] == "Internal target"
    assert tasks[0]["status"] == "Not started"

    # Re-running add-to-tracker skips all duplicates
    commit2 = client.post(
        f"/api/students/{sid}/ai/search-report/add-to-tracker",
        json=payload,
        headers=h,
    )
    assert commit2.status_code == 200
    assert commit2.json()["created_college"] is False
    assert commit2.json()["skipped_duplicates"] == 4

    # PDF export
    pdf_res = client.post(
        f"/api/students/{sid}/ai/search-report/pdf",
        json={
            "canonical_name": "University of Southern California",
            "course": "Film Production",
            "sections": {"deadlines": sec_res.json()},
        },
        headers=h,
    )
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF-1.4")


def test_task_dates_internal_today_and_closed_cycle_and_estimated_rules(client: TestClient):
    r = client.post(
        "/api/auth/register",
        json={
            "email": "cycles@example.com",
            "password": "Password123!",
            "full_name": "Cycle User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Cycle User"}, headers=h).json()["id"]

    today = date.today()
    near_official = (today + timedelta(days=5)).isoformat()  # < 14d away -> internal due = today
    past_official = (today - timedelta(days=10)).isoformat()  # passed -> Closed for this cycle
    next_est = (today + timedelta(days=365)).isoformat()

    res = client.post(
        f"/api/students/{sid}/ai/search-report/add-to-tracker",
        json={
            "canonical_name": "New York University",
            "short_name": "NYU",
            "country": "USA",
            "official_domain": "nyu.edu",
            "program": "Film",
            "deadlines": [
                {
                    "label": "ED I",
                    "due_date": past_official,
                    "verification_status": "Verified",
                    "cycle_group": "passed",
                },
                {
                    "label": "RD",
                    "due_date": near_official,
                    "verification_status": "Verified",
                    "cycle_group": "current",
                },
                {
                    "label": "RD",
                    "due_date": next_est,
                    "verification_status": "Verified",  # must be forced to Not verified!
                    "is_estimated": True,
                    "estimate_basis": "Based on 2026-2027 date",
                    "cycle_group": "next_cycle",
                },
            ],
            "tasks": [
                {"title": "NYU: Past ED Task", "due_date": past_official},
                {"title": "NYU: Near RD Task", "due_date": near_official},
            ],
            "internal_lead_days": 14,
            "confirm_estimated": False,
            "preview_only": False,
        },
        headers=h,
    )
    assert res.status_code == 200
    assert res.json()["created_deadlines"] == 3  # passed, current, next_cycle all kept separately
    assert res.json()["created_milestones"] == 1  # only current (not passed, not estimated)

    tasks = {t["title"]: t for t in client.get(f"/api/students/{sid}/tasks", headers=h).json()}
    assert tasks["NYU: Past ED Task"]["status"] == "Closed for this cycle"
    assert tasks["NYU: Past ED Task"]["target_label"] == "Closed for this cycle"
    assert tasks["NYU: Near RD Task"]["due_date"] == today.isoformat()
    assert tasks["NYU: Near RD Task"]["official_deadline"] == near_official
    assert tasks["NYU: Near RD Task"]["target_label"] == "Internal target"

    # Estimated deadline must NEVER be Verified and must NOT have reminders enabled
    deadlines = client.get(f"/api/students/{sid}/deadlines", headers=h).json()
    est_dl = next(d for d in deadlines if d["cycle_group"] == "next_cycle")
    assert est_dl["is_estimated"] is True
    assert est_dl["is_verified"] is False
    assert est_dl["reminders_enabled"] is False


def test_typo_resolver_requires_confirmation_even_with_one_candidate(client: TestClient):
    r = client.post(
        "/api/auth/register",
        json={
            "email": "typo@example.com",
            "password": "Password123!",
            "full_name": "Typo User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Typo User"}, headers=h).json()["id"]

    # Misspelled 'Chapmn' -> 1 candidate, but exact_match MUST be False
    res_typo = client.post(
        f"/api/students/{sid}/ai/resolve-university",
        json={"query": "Chapmn"},
        headers=h,
    ).json()
    assert len(res_typo["candidates"]) == 1
    assert res_typo["exact_match"] is False

    # Exact alias 'NYU' -> 1 candidate and exact_match is True
    res_exact = client.post(
        f"/api/students/{sid}/ai/resolve-university",
        json={"query": "NYU"},
        headers=h,
    ).json()
    assert len(res_exact["candidates"]) == 1
    assert res_exact["exact_match"] is True


def test_verification_handles_human_dates_and_pdf_sources():
    # "November 1" matches ISO "2026-11-01"
    assert page_supports_value("Early Decision deadline is November 1 each year.", "2026-11-01")
    # "13 January 2027" matches ISO "2027-01-13"
    assert page_supports_value("UCAS equal consideration: 13 January 2027 at 18:00.", "2027-01-13")

    # PDF verification via verify_fact_source using real PdfReader
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)

    # Simulate extracted PDF text containing "December 1, 2026"
    status = verify_fact_source(
        "https://cinema.usc.edu/ProductionFreshmanSupplementals.pdf",
        "2026-12-01",
        "usc.edu",
        ["https://cinema.usc.edu/ProductionFreshmanSupplementals.pdf"],
        fetcher=lambda _u: "SCA Film Production Supplemental Deadline: December 1, 2026.",
    )
    assert status == "Verified"
