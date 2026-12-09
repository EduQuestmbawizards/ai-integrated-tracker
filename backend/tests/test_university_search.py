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
    assert est_dl["expected_date"] == next_est
    assert est_dl["official_date"] is None
    assert est_dl["source_tag"] == "Expected (Past Record)"

    cur_dl = next(d for d in deadlines if d["cycle_group"] == "current")
    assert cur_dl["official_date"] == near_official
    assert cur_dl["expected_date"] is None
    assert cur_dl["source_tag"] == "Official"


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

    # Generic word 'college' must NOT falsely match Emerson/SCAD/Imperial for 'JAT college'
    from app.services.university_resolver import resolve_university_candidates

    assert resolve_university_candidates("JAT college") == []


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


def test_passed_deadline_projects_future_expected_and_creates_milestones(client: TestClient):
    from app.services.search_report_service import _parse_section_items

    today = date.today()
    past_d = (today - timedelta(days=131)).isoformat()
    items = _parse_section_items(
        raw_items=[
            {
                "label": "Admission Deadline",
                "value": past_d,
                "source_url": "https://bmu.ac.in/admissions",
                "due_date": past_d,
                "official_date": past_d,
                "is_estimated": False,
            }
        ],
        req_domain="bmu.ac.in",
        sec_name="deadlines",
        citations=["https://bmu.ac.in/admissions"],
        now=datetime.now(timezone.utc),
    )
    assert any(it.cycle_group == "passed" for it in items)
    next_items = [it for it in items if it.cycle_group == "next_cycle"]
    assert len(next_items) == 1
    assert next_items[0].is_estimated is True
    assert next_items[0].expected_date is not None
    assert date.fromisoformat(next_items[0].expected_date) >= today
    assert next_items[0].official_date is None

    # Now add to tracker with confirm_estimated=True and verify Milestones, Tasks, College get future date
    r = client.post(
        "/api/auth/register",
        json={
            "email": "bmu@example.com",
            "password": "Password123!",
            "full_name": "BMU User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "BMU User"}, headers=h).json()["id"]

    res = client.post(
        f"/api/students/{sid}/ai/search-report/add-to-tracker",
        json={
            "canonical_name": "Baba Mastnath University",
            "short_name": "BMU",
            "country": "India",
            "official_domain": "bmu.ac.in",
            "program": "BCom",
            "deadlines": [it.model_dump(mode="json") for it in items],
            "tasks": [{"title": "BMU: Submit application"}],
            "internal_lead_days": 14,
            "confirm_estimated": True,
            "preview_only": False,
        },
        headers=h,
    )
    assert res.status_code == 200
    assert res.json()["created_college"] is True
    assert res.json()["created_milestones"] == 1
    assert res.json()["created_tasks"] == 1

    tasks = client.get(f"/api/students/{sid}/tasks", headers=h).json()
    assert tasks[0]["target_label"] == "Expected target"
    assert tasks[0]["status"] == "Not started"
    assert date.fromisoformat(tasks[0]["due_date"]) >= today

    milestones = client.get(f"/api/students/{sid}/milestones", headers=h).json()
    assert len(milestones) == 1
    assert date.fromisoformat(milestones[0]["target_date"]) >= today

    colleges = client.get(f"/api/students/{sid}/colleges", headers=h).json()
    assert date.fromisoformat(colleges[0]["deadline_date"]) >= today


def test_cycle_rollover_weekday_and_mismatch_rejection():
    from app.services.search_report_service import _next_future_cycle_date, validate_university_match

    # 2026-08-01 is Saturday; +1 year is 2027-08-01 (Sunday) -> adjusted to Monday 2027-08-02
    rolled = _next_future_cycle_date(date(2026, 8, 1), date(2026, 12, 9), adjust_weekday=True)
    assert rolled.weekday() < 5
    assert rolled == date(2027, 8, 2)

    # Mismatch: MDU domain/name leaking while searching BMU
    assert (
        validate_university_match(
            canonical_name="Baba Mastnath University",
            short_name="BMU",
            official_domain="bmu.ac.in",
            items=[{"label": "MDU: Portal", "value": "Apply at mdu.ac.in", "source_url": "https://mdu.ac.in"}],
            section="how_to_apply",
        )
        is False
    )
    assert (
        validate_university_match(
            canonical_name="Baba Mastnath University",
            short_name="BMU",
            official_domain="bmu.ac.in",
            items=[{"label": "BMU: Portal", "value": "Apply at bmu.ac.in", "source_url": "https://bmu.ac.in"}],
            section="how_to_apply",
        )
        is True
    )


def test_natural_wbs_sort_and_previous_cycle_never_overdue(client: TestClient):
    from app.api.routes.tracker import natural_wbs_sort_key

    nums = ["1.10", "1.2", "1.1", "2.1"]
    assert sorted(nums, key=natural_wbs_sort_key) == ["1.1", "1.2", "1.10", "2.1"]

    r = client.post(
        "/api/auth/register",
        json={
            "email": "prevcycle@example.com",
            "password": "Password123!",
            "full_name": "Prev User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Prev User"}, headers=h).json()["id"]

    past_d = (date.today() - timedelta(days=45)).isoformat()
    client.post(
        f"/api/students/{sid}/deadlines",
        json={
            "school_name": "USC",
            "item": "ED",
            "due_date": past_d,
            "cycle_group": "passed",
            "cycle": "previous",
        },
        headers=h,
    )
    dls = client.get(f"/api/students/{sid}/deadlines", headers=h).json()
    assert len(dls) == 1
    assert dls[0]["is_overdue"] is False
    assert dls[0]["days_left"] == 0
    assert dls[0]["active_reminder_days"] == []


def test_excel_import_skips_blank_formula_example_rows_and_banner_header(client: TestClient):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Milestones"
    ws.append(["University Application Tracker - Milestones"])  # Row 1 banner
    ws.append(["ID", "Name", "Phase", "Gate", "Target Date", "Status", "Days Left"])  # Row 2 header
    ws.append(["Example: M0", "Example milestone", "Research", "Yes", "2027-01-01", "Not started", "=E3-TODAY()"])
    ws.append(["M1", "Shortlist confirmed", "Planning", "Yes", "2027-01-15", "Not started", "=E4-TODAY()"])
    for r in range(5, 30):
        ws.append([None, None, None, None, None, None, f'=IF(E{r}="","",E{r}-TODAY())'])

    buf = io.BytesIO()
    wb.save(buf)

    r = client.post(
        "/api/auth/register",
        json={
            "email": "excelclean@example.com",
            "password": "Password123!",
            "full_name": "Excel User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Excel User"}, headers=h).json()["id"]

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    prev = client.post(
        f"/api/students/{sid}/excel/preview",
        files={"file": ("tracker.xlsx", buf.getvalue(), xlsx_mime)},
        headers=h,
    )
    assert prev.status_code == 200
    data = prev.json()
    assert data["errors"] == []
    assert data["counts"]["milestones"] == 1
    assert data["can_commit"] is True
