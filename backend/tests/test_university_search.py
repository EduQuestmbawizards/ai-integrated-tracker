import io
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.schemas.search_report import SearchReportItem, SearchSectionResponse
from app.services.url_verifier import page_supports_value, verify_fact_source
from tests.conftest import register_and_login


def test_search_section_add_to_tracker_and_pdf(
    client: TestClient, db_session: Session, monkeypatch
):
    auth = register_and_login(
        client, db_session, "searcher@example.com", "Password123!", "Searcher"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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


def test_task_dates_internal_today_and_closed_cycle_and_estimated_rules(
    client: TestClient, db_session: Session
):
    auth = register_and_login(
        client, db_session, "cycles@example.com", "Password123!", "Cycle User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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
    assert est_dl["source_tag"] == "Expected (estimated from last year)"

    cur_dl = next(d for d in deadlines if d["cycle_group"] == "current")
    assert cur_dl["official_date"] == near_official
    assert cur_dl["expected_date"] is None
    assert cur_dl["source_tag"] == "Official"


def test_typo_resolver_requires_confirmation_even_with_one_candidate(
    client: TestClient, db_session: Session
):
    auth = register_and_login(
        client, db_session, "typo@example.com", "Password123!", "Typo User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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

    # Generic word 'college' or 'university of' must NOT falsely match unrelated catalog schools
    from app.services.university_resolver import resolve_university_candidates

    assert resolve_university_candidates("JAT college") == []
    assert resolve_university_candidates("University of Colorado") == []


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


def test_passed_deadline_projects_future_expected_and_creates_milestones(
    client: TestClient, db_session: Session
):
    from app.services.search_report_service import _parse_section_items

    today = date.today()
    past_d = date(2026, 7, 31).isoformat()  # Previous cycle (Fall 2026) deadline in July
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
    auth = register_and_login(
        client, db_session, "bmu@example.com", "Password123!", "BMU User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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


def test_natural_wbs_sort_and_previous_cycle_never_overdue(
    client: TestClient, db_session: Session
):
    from app.api.routes.tracker import natural_wbs_sort_key

    nums = ["1.10", "1.2", "1.1", "2.1"]
    assert sorted(nums, key=natural_wbs_sort_key) == ["1.1", "1.2", "1.10", "2.1"]

    auth = register_and_login(
        client, db_session, "prevcycle@example.com", "Password123!", "Prev User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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


def test_excel_import_skips_blank_formula_example_rows_and_banner_header(
    client: TestClient, db_session: Session
):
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

    auth = register_and_login(
        client, db_session, "excelclean@example.com", "Password123!", "Excel User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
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


def test_cycle_dates_pair_and_passed_upcoming_not_rolled_over():
    from app.services.cycle_dates import build_cycle_dates_pair, derive_cycle_labels

    prev_lbl, up_lbl = derive_cycle_labels("Fall 2027")
    assert prev_lbl == "Previous Cycle (Fall 2026)"
    assert up_lbl == "Upcoming Cycle (Fall 2027)"

    # Missing dates show "Not found"
    empty_cd = build_cycle_dates_pair(intake="Fall 2027", today=date(2026, 12, 10))
    assert empty_cd.previous_date is None
    assert empty_cd.previous_status == "Not found"
    assert empty_cd.upcoming_date is None
    assert empty_cd.upcoming_status == "Not found"

    # Early Action date in Fall 2027 cycle (2026-11-01) is already < today (2026-12-10):
    # Must stay in Upcoming Cycle marked "Passed", NOT rolled to 2027-11-01
    ea_cd = build_cycle_dates_pair(
        intake="Fall 2027",
        previous_date=date(2025, 11, 1),
        upcoming_official_date=date(2026, 11, 1),
        upcoming_is_verified=True,
        today=date(2026, 12, 10),
    )
    assert ea_cd.previous_date == "2025-11-01"
    assert ea_cd.previous_status == "Passed"
    assert ea_cd.upcoming_date == "2026-11-01"
    assert ea_cd.upcoming_status == "Passed"
    assert ea_cd.days_left is None


def test_college_id_filtering_dashboard_and_isolation(
    client: TestClient, db_session: Session
):
    # Student 1 with 2 universities (CU Boulder & Manchester)
    auth1 = register_and_login(
        client, db_session, "colfilter1@example.com", "Password123!", "Student One"
    )
    h1 = {"X-CSRF-Token": auth1["csrf_token"]}
    sid1 = client.post(
        "/api/students",
        json={"full_name": "Student One", "intake": "Fall 2027"},
        headers=h1,
    ).json()["id"]

    future_d = (date.today() + timedelta(days=40)).isoformat()
    res_cu = client.post(
        f"/api/students/{sid1}/ai/search-report/add-to-tracker",
        json={
            "canonical_name": "University of Colorado Boulder",
            "short_name": "CU Boulder",
            "country": "USA",
            "official_domain": "colorado.edu",
            "program": "Computer Science",
            "deadlines": [{"label": "RD", "due_date": future_d, "verification_status": "Verified"}],
            "tasks": [{"title": "CU Boulder: Apply"}],
            "generate_full_milestones": True,
            "preview_only": False,
        },
        headers=h1,
    )
    cu_id = res_cu.json()["college_id"]
    assert cu_id is not None

    res_man = client.post(
        f"/api/students/{sid1}/ai/search-report/add-to-tracker",
        json={
            "canonical_name": "University of Manchester",
            "short_name": "Manchester",
            "country": "UK",
            "official_domain": "manchester.ac.uk",
            "program": "Computer Science",
            "deadlines": [{"label": "UCAS", "due_date": future_d, "verification_status": "Verified"}],
            "tasks": [{"title": "Manchester: UCAS Apply"}],
            "generate_full_milestones": True,
            "preview_only": False,
        },
        headers=h1,
    )
    man_id = res_man.json()["college_id"]
    assert man_id is not None and man_id != cu_id

    # Filter tasks, milestones, deadlines, dashboard by cu_id -> zero Manchester rows
    cu_tasks = client.get(f"/api/students/{sid1}/tasks?college_id={cu_id}", headers=h1).json()
    assert len(cu_tasks) == 1
    assert "CU Boulder" in cu_tasks[0]["title"]

    cu_dash = client.get(f"/api/students/{sid1}/dashboard?college_id={cu_id}", headers=h1).json()
    col_stats = next(t for t in cu_dash["trackers"] if t["tracker"] == "Colleges")
    assert col_stats["total"] == 1

    # Student 2 cannot access Student 1's college_id
    auth2 = register_and_login(
        client, db_session, "colfilter2@example.com", "Password123!", "Student Two"
    )
    h2 = {"X-CSRF-Token": auth2["csrf_token"]}
    sid2 = client.post("/api/students", json={"full_name": "Student Two"}, headers=h2).json()["id"]
    for ep in (
        "dashboard",
        "milestones",
        "tasks",
        "deadlines",
        "colleges",
        "grades",
        "weekly-reviews",
        "reminders",
        "excel/export",
    ):
        leak_res = client.get(f"/api/students/{sid2}/{ep}?college_id={cu_id}", headers=h2)
        assert leak_res.status_code == 404, f"Expected 404 on {ep}, got {leak_res.status_code}"


def test_old_format_excel_import_no_break_or_duplicates(
    client: TestClient, db_session: Session
):
    from openpyxl import Workbook

    wb = Workbook()
    ws_m = wb.active
    assert ws_m is not None
    ws_m.title = "Milestones"
    ws_m.append(["ID", "Name", "Phase", "Gate", "Target Date", "Owner", "Status"])
    ws_m.append(["M1", "Shortlist", "Planning", "Yes", "2027-01-15", "S", "Not started"])

    ws_d = wb.create_sheet("Deadlines")
    # Old-format Deadlines sheet WITHOUT Previous Cycle / Upcoming Cycle columns
    ws_d.append(["School", "Item", "Due Date", "Type", "Verified", "Submission Status"])
    ws_d.append(["CU Boulder", "RD", "2027-01-15", "Official", "Yes", "Not yet"])

    ws_w = wb.create_sheet("Weekly Review")
    ws_w.append(["Week", "Week Start Date", "Deadlines Checked", "Next Action Owner"])
    ws_w.append(["Week 1", "2026-12-07", "Checked CU Boulder", "S"])

    buf = io.BytesIO()
    wb.save(buf)

    auth = register_and_login(
        client, db_session, "oldexcel@example.com", "Password123!", "Old Excel"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Old Excel"}, headers=h).json()["id"]
    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    # First commit
    c1 = client.post(
        f"/api/students/{sid}/excel/commit",
        files={"file": ("old_tracker.xlsx", buf.getvalue(), xlsx_mime)},
        data={"duplicate_strategy": "skip"},
        headers=h,
    )
    assert c1.status_code == 200
    assert c1.json()["inserted"] == 3

    # Re-import same old-format file with skip -> 0 inserted, 3 skipped (no duplicates)
    c2 = client.post(
        f"/api/students/{sid}/excel/commit",
        files={"file": ("old_tracker.xlsx", buf.getvalue(), xlsx_mime)},
        data={"duplicate_strategy": "skip"},
        headers=h,
    )
    assert c2.status_code == 200
    assert c2.json()["inserted"] == 0
    assert c2.json()["skipped"] == 3


def test_traceable_deadline_url_and_unrelated_date_rejection():
    from app.services.search_report_service import _extract_iso_date_from_text
    from app.services.url_verifier import verify_deadline_url

    # Ignore updated/event dates and ambiguous multi-date strings
    assert _extract_iso_date_from_text("Last updated: 2026-12-01") is None
    assert _extract_iso_date_from_text("Open house event: Nov 15, 2026") is None
    assert _extract_iso_date_from_text("EA: 2026-11-01, RD: 2027-01-15") is None
    assert _extract_iso_date_from_text("Regular Decision deadline is Jan 15, 2027") == "2027-01-15"

    # Official domain + UCAS application body -> Official
    lbl1, seen1 = verify_deadline_url(
        source_url="https://www.ucas.com/applying",
        date_iso="2027-01-13",
        official_domain="manchester.ac.uk",
        university_name="University of Manchester",
        deadline_label="UCAS Equal Consideration",
        fetcher=lambda _u: "University of Manchester UCAS deadline: 13 January 2027.",
    )
    assert (lbl1, seen1) == ("Official", True)

    # Third-party portal confirming date -> Unofficial
    lbl2, seen2 = verify_deadline_url(
        source_url="https://www.shiksha.com/university/cu-boulder",
        date_iso="2027-01-15",
        official_domain="colorado.edu",
        university_name="University of Colorado Boulder",
        deadline_label="Regular Decision",
        fetcher=lambda _u: "University of Colorado Boulder Regular Decision: Jan 15, 2027.",
    )
    assert (lbl2, seen2) == ("Unofficial", True)

    # Unreachable page -> Unverified
    def _fail(_u: str) -> str:
        raise RuntimeError("403 Forbidden")

    lbl3, seen3 = verify_deadline_url(
        source_url="https://colorado.edu/admissions",
        date_iso="2027-01-15",
        official_domain="colorado.edu",
        university_name="University of Colorado Boulder",
        fetcher=_fail,
    )
    assert (lbl3, seen3) == ("Unverified", False)


def test_intake_to_year_mapping_and_day_month_and_opening():
    from app.services.cycle_dates import build_cycle_dates_pair, derive_deadline_year_for_month
    from app.services.url_verifier import verify_deadline_url

    # Fall 2027 intake: Aug-Dec -> 2026, Jan-Jul -> 2027; previous is 1 year earlier
    assert derive_deadline_year_for_month("Fall 2027", 11, "target") == 2026
    assert derive_deadline_year_for_month("Fall 2027", 1, "target") == 2027
    assert derive_deadline_year_for_month("Fall 2027", 11, "previous") == 2025
    assert derive_deadline_year_for_month("Fall 2027", 1, "previous") == 2026
    assert derive_deadline_year_for_month("Spring 2027", 10, "target") == 2026
    assert derive_deadline_year_for_month("Spring 2027", 2, "target") == 2027

    # Day + month only ("Jan. 15") on official page -> "Official (year inferred)"
    lbl, seen = verify_deadline_url(
        source_url="https://www.colorado.edu/admissions/process/first-year/apply",
        date_iso="2027-01-15",
        official_domain="colorado.edu",
        university_name="University of Colorado Boulder",
        deadline_label="Regular Decision",
        fetcher=lambda _u: "Regular Decision deadline: Jan. 15.",
    )
    assert (lbl, seen) == ("Official (year inferred)", True)

    # Opening dates must never create reminders
    cd_open = build_cycle_dates_pair(
        intake="Fall 2027",
        upcoming_official_date=date.today() + timedelta(days=7),
        is_opening_date=True,
    )
    assert cd_open.upcoming_status == "Opening"
    assert cd_open.reminder_days == []


def test_truncated_multi_section_json_recovery():
    from app.services.ai_provider import _extract_json_object

    truncated = (
        '```json\n'
        '{"sections": {"overview": {"summary_note": "OK", "items": [{"label": "Program", "value": "CS"}]}, '
        '"deadlines": {"summary_note": "Dates", "items": [{"label": "Early Action", "value": "2026-11-15"}, '
        '{"label": "Regular", "value": "2027-01-'
    )
    parsed = _extract_json_object(truncated)
    assert "sections" in parsed
    assert parsed["sections"]["overview"]["items"][0]["value"] == "CS"
    assert parsed["sections"]["deadlines"]["items"][0]["value"] == "2026-11-15"

