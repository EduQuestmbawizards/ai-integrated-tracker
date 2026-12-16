from datetime import date, datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.schemas.search_report import ProgramCheckRequest, SearchAllRequest
from app.services.search_report_service import (
    _parse_section_items,
    check_program_exists,
    run_search_all_sections,
)
from tests.conftest import register_and_login


def test_program_check_three_outcomes_offered_not_offered_and_could_not_verify(monkeypatch):
    class FakeClient:
        class _Resp:
            def __init__(self, mode: str) -> None:
                self.mode = mode

            def create(self, **kwargs):
                # Ensure no unsupported filters param is sent
                for t in kwargs.get("tools", []):
                    assert "filters" not in t
                if self.mode == "not_offered":
                    return SimpleNamespace(
                        output_text=(
                            '{"status":"not_offered","canonical_program":"",'
                            '"closest_programs":["BSc Economics, Finance and Data Science"],'
                            '"source_url":"https://www.imperial.ac.uk/study/courses/",'
                            '"evidence":"Imperial does not offer a BBA.","reason":"No BBA listed"}'
                        ),
                        usage=SimpleNamespace(total_tokens=120),
                    )
                if self.mode == "offered":
                    return SimpleNamespace(
                        output_text=(
                            '{"status":"offered",'
                            '"canonical_program":"BSc Economics, Finance and Data Science",'
                            '"closest_programs":[],'
                            '"source_url":"https://www.imperial.ac.uk/study/courses/undergraduate/",'
                            '"evidence":"Offered for 2027 entry","reason":"Found"}'
                        ),
                        usage=SimpleNamespace(total_tokens=110),
                    )
                raise TimeoutError("Read timed out")

        def __init__(self, mode: str) -> None:
            self.responses = self._Resp(mode)

    req = ProgramCheckRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        official_domain="imperial.ac.uk",
        course="BBA",
        degree_level="Undergraduate",
        intake="Fall 2027",
    )

    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=FakeClient("not_offered")), "openai", "gpt-4o-mini"),
    )
    res_no = check_program_exists(req)
    assert res_no.status == "not_offered"
    assert "BSc Economics, Finance and Data Science" in res_no.closest_programs

    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=FakeClient("offered")), "openai", "gpt-4o-mini"),
    )
    res_ok = check_program_exists(req)
    assert res_ok.status == "offered"

    # Timeout/error must NEVER return not_offered
    monkeypatch.setattr("app.services.search_report_service.time.sleep", lambda _s: None)
    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=FakeClient("timeout")), "openai", "gpt-4o-mini"),
    )
    res_err = check_program_exists(req)
    assert res_err.status == "could_not_verify"


def test_empty_response_not_done_error_isolation_no_retry_on_400_and_cache_preserved(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setattr("app.services.search_report_service.time.sleep", lambda _s: None)
    monkeypatch.setattr(
        "app.services.search_report_service.verify_fact_source",
        lambda **_kwargs: "Verified",
    )
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )

    auth = register_and_login(
        client, db_session, "phase1@example.com", "Password123!", "Phase1 User"
    )
    h = {"X-CSRF-Token": auth["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Phase1 User"}, headers=h).json()["id"]

    calls: list[str] = []

    class _FakeRespAPI:
        def __init__(self, fail_mode: str) -> None:
            self.fail_mode = fail_mode

        def create(self, **kwargs):
            for t in kwargs.get("tools", []):
                assert "filters" not in t
            inp = kwargs.get("input", "")
            calls.append(inp[:40])

            if "Research section 'requirements'" in inp:
                if self.fail_mode == "500":
                    err = RuntimeError("Upstream 500")
                    setattr(err, "status_code", 500)
                    raise err
                if self.fail_mode == "400":
                    err = RuntimeError("Invalid param")
                    setattr(err, "status_code", 400)
                    raise err

            if "Research section 'scholarships'" in inp:
                # Empty valid response -> NOT_PUBLISHED, never DONE
                return SimpleNamespace(
                    output=[],
                    output_text='{"summary_note": "None listed", "items": []}',
                    usage=SimpleNamespace(total_tokens=50),
                )

            if "Research section 'overview'" in inp:
                return SimpleNamespace(
                    output=[],
                    output_text=(
                        '{"summary_note": "OK", "items": [{"label": "Duration", '
                        '"value": "3 years (updated 2026-12-16)", '
                        '"source_url": "https://imperial.ac.uk/course", '
                        '"evidence": "3 years full-time"}]}'
                    ),
                    usage=SimpleNamespace(total_tokens=80),
                )

            return SimpleNamespace(
                output=[],
                output_text=(
                    '{"summary_note": "OK", "items": [{"label": "UCAS Equal Consideration", '
                    '"value": "13 Jan 2027", "official_date": "2027-01-13", '
                    '"due_date": "2027-01-13", "source_url": "https://imperial.ac.uk/apply", '
                    '"evidence": "13 January 2027"}]}'
                ),
                usage=SimpleNamespace(total_tokens=90),
            )

    # First run: requirements fails with 500 (retried 3 times -> 4 attempts), scholarships empty -> NOT_PUBLISHED
    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=SimpleNamespace(responses=_FakeRespAPI("500"))), "openai", "gpt-4o-mini"),
    )
    req = SearchAllRequest(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        official_domain="imperial.ac.uk",
        course="BSc Economics",
        degree_level="Undergraduate",
        intake="Fall 2027",
        refresh=False,
    )
    res1 = run_search_all_sections(req, db_session)
    assert res1.sections["requirements"].section_status == "ERROR"
    assert res1.sections["scholarships"].section_status == "NOT_PUBLISHED"
    assert res1.sections["overview"].section_status == "DONE"
    # Non-date section (overview) must NEVER carry due_date or cycle_dates (B9)
    assert res1.sections["overview"].items[0].due_date is None
    assert res1.sections["overview"].items[0].cycle_dates is None
    assert res1.sections["deadlines"].items[0].due_date == "2027-01-13"

    # Count 500 retries on requirements (1 initial + 3 retries = 4 calls)
    req_calls_500 = [c for c in calls if "Research section 'requirements'" in c]
    assert len(req_calls_500) == 4

    # 400 invalid-request must NOT be retried (only 1 call)
    calls.clear()
    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=SimpleNamespace(responses=_FakeRespAPI("400"))), "openai", "gpt-4o-mini"),
    )
    req_refresh = req.model_copy(update={"refresh": True})
    res2 = run_search_all_sections(req_refresh, db_session)
    req_calls_400 = [c for c in calls if "Research section 'requirements'" in c]
    assert len(req_calls_400) == 1
    assert res2.sections["requirements"].section_status == "ERROR"

    # Also verify /api/students/{sid}/ai/check-program & logs endpoint
    class _OkCheck:
        responses = SimpleNamespace(
            create=lambda **_kw: SimpleNamespace(
                output_text='{"status":"offered","canonical_program":"BSc Economics","closest_programs":[],"source_url":"https://imperial.ac.uk","evidence":"Listed"}',
                usage=SimpleNamespace(total_tokens=40),
            )
        )

    monkeypatch.setattr(
        "app.services.search_report_service.get_ai_adapter",
        lambda: (SimpleNamespace(client=_OkCheck()), "openai", "gpt-4o-mini"),
    )
    chk = client.post(
        f"/api/students/{sid}/ai/check-program",
        json={
            "canonical_name": "Imperial College London",
            "short_name": "Imperial",
            "country": "UK",
            "official_domain": "imperial.ac.uk",
            "course": "BSc Economics",
            "degree_level": "Undergraduate",
            "intake": "Fall 2027",
        },
        headers=h,
    )
    assert chk.status_code == 200
    assert chk.json()["status"] == "offered"
    logs = client.get(f"/api/students/{sid}/ai/logs", headers=h)
    assert logs.status_code == 200
    assert len(logs.json()) >= 1


def test_real_deadline_today_is_accepted_on_typed_date_field(monkeypatch):
    """B1 must NOT blacklist today's date when a real deadline is genuinely today."""
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    today_iso = date(2026, 12, 16).isoformat()
    items = _parse_section_items(
        raw_items=[
            {
                "label": "Early Deadline",
                "value": today_iso,
                "official_date": today_iso,
                "due_date": today_iso,
                "source_url": "https://imperial.ac.uk/deadlines",
                "evidence": "Application closes 16 December 2026",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="deadlines",
        citations=["https://imperial.ac.uk/deadlines"],
        now=now,
        intake="Fall 2027",
    )
    assert len(items) == 1
    assert items[0].due_date == today_iso
    assert items[0].official_date == today_iso
