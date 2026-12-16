from datetime import date, datetime, timezone

from app.services.calculations import compute_deadline_timing
from app.services.search_report_service import _parse_section_items
from app.services.url_verifier import is_official_domain


def test_source_quality_official_bodies_and_unofficial_never_drive_deadline(monkeypatch):
    assert is_official_domain("https://www.ucas.com/explore/courses/123", "imperial.ac.uk") is True
    assert is_official_domain("https://www.uat-uk.org/tmua", "imperial.ac.uk") is True
    assert is_official_domain("https://www.collegeboard.org/sat", "usc.edu") is True
    assert is_official_domain("https://www.youtube.com/watch?v=123", "imperial.ac.uk") is False
    assert is_official_domain("https://www.shiksha.com/college/imperial", "imperial.ac.uk") is False

    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    items = _parse_section_items(
        raw_items=[
            {
                "label": "UCAS Equal Consideration",
                "value": "13 January 2027 18:00 GMT",
                "date_type": "application_deadline",
                "official_date": "2027-01-13",
                "due_date": "2027-01-13",
                "due_time": "18:00",
                "source_timezone": "Europe/London",
                "source_url": "https://www.ucas.com/applying/after-you-apply",
                "evidence": "13 January 2027 at 18:00",
            },
            {
                "label": "Blog Rumor Deadline",
                "value": "2027-02-01",
                "date_type": "application_deadline",
                "due_date": "2027-02-01",
                "source_url": "https://www.youtube.com/watch?v=DNwLf7h9_VQ",
                "evidence": "Video description",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="deadlines",
        citations=["https://www.ucas.com/applying/after-you-apply"],
        now=now,
        intake="Fall 2027",
    )
    assert items[0].status == "Official"
    assert items[0].verification_status == "Verified"
    assert items[0].due_date == "2027-01-13"
    assert items[0].ist_datetime == "2027-01-13 23:30 IST"

    # Part B 5-tier fallback: third-party source stays Unverified (<site>) and Not verified
    assert items[1].status == "Unofficial"
    assert items[1].verification_status == "Not verified"
    assert items[1].source_tag == "Unverified (youtube.com)"
    assert items[1].due_date == "2027-02-01"


def test_typed_date_type_in_requirements_and_duration_never_gets_date(monkeypatch):
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)

    req_items = _parse_section_items(
        raw_items=[
            {
                "label": "TMUA Registration Deadline",
                "value": "2026-12-22",
                "date_type": "test_registration",
                "official_date": "2026-12-22",
                "due_date": "2026-12-22",
                "due_time": "23:59",  # Not in evidence -> must be cleared!
                "source_timezone": "Europe/London",
                "source_url": "https://www.uat-uk.org/tmua",
                "evidence": "TMUA registration closes 22 December 2026",
            }
        ],
        req_domain="imperial.ac.uk",
        sec_name="requirements",
        citations=["https://www.uat-uk.org/tmua"],
        now=now,
        intake="Fall 2027",
    )
    assert req_items[0].date_type == "test_registration"
    assert req_items[0].due_date == "2026-12-22"
    assert req_items[0].due_time is None  # 23:59 never invented
    assert req_items[0].cycle_dates is not None

    ov_items = _parse_section_items(
        raw_items=[
            {
                "label": "Program Duration",
                "value": "3 years full-time",
                "date_type": "term_start",
                "due_date": "2026-12-16",
                "source_url": "https://www.imperial.ac.uk/course",
            },
            {
                "label": "Campus Location",
                "value": "South Kensington, London",
                "due_date": "2026-12-16",
                "source_url": "https://www.imperial.ac.uk/course",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="overview",
        citations=["https://www.imperial.ac.uk/course"],
        now=now,
        intake="Fall 2027",
    )
    assert ov_items[0].due_date is None
    assert ov_items[0].cycle_dates is None
    assert ov_items[1].due_date is None
    assert ov_items[1].cycle_dates is None


def test_uk_winter_and_us_dst_ist_conversions():
    # UK winter (GMT = UTC+0): 13 Jan 2027 18:00 Europe/London -> 23:30 IST
    ist_uk, _, _ = compute_deadline_timing(
        date(2027, 1, 13), "18:00", "Europe/London", datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)
    )
    assert ist_uk == "2027-01-13 23:30 IST"

    # US DST (EDT = UTC-4 in Sept): 15 Sep 2026 17:00 America/New_York -> 16 Sep 2026 02:30 IST
    ist_us_dst, _, _ = compute_deadline_timing(
        date(2026, 9, 15), "17:00", "America/New_York", datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
    )
    assert ist_us_dst == "2026-09-16 02:30 IST"


def test_expected_date_computed_in_code_only_and_rejects_model_guess(monkeypatch):
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    items = _parse_section_items(
        raw_items=[
            {
                "label": "Previous Cycle Scholarship",
                "value": "2026-05-02",  # Saturday 2026-05-02 -> +1yr = Sunday 2027-05-02 -> Monday 2027-05-03
                "date_type": "scholarship_deadline",
                "due_date": "2026-05-02",
                "is_estimated": True,
                "source_url": "https://www.imperial.ac.uk/scholarships",
                "evidence": "Last cycle closed 2 May 2026",
            },
            {
                "label": "Model Guessed Future Expected",
                "value": "2027-06-01",
                "date_type": "scholarship_deadline",
                "expected_date": "2027-06-01",
                "is_estimated": True,
                "source_url": "https://www.imperial.ac.uk/scholarships",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="scholarships",
        citations=["https://www.imperial.ac.uk/scholarships"],
        now=now,
        intake="Fall 2027",
    )
    assert items[0].status == "Expected"
    assert items[0].expected_date == "2027-05-03"
    assert "2026-05-02" in items[0].estimate_basis

    # Model guess without a previous-cycle date is discarded
    assert items[1].status == "Not found"
    assert items[1].expected_date is None
    assert items[1].due_date is None


def test_not_found_and_null_value_never_have_date_or_date_type(monkeypatch):
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    items = _parse_section_items(
        raw_items=[
            {
                "label": "Application Fee",
                "value": "Not found",
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "official_date": "2027-01-13",
                "due_time": "18:00",
                "source_timezone": "Europe/London",
                "source_url": "https://www.imperial.ac.uk/course",
            },
            {
                "label": "Portfolio",
                "value": None,
                "date_type": "application_deadline",
                "due_date": "2027-01-13",
                "source_url": "https://www.imperial.ac.uk/course",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="requirements",
        citations=["https://www.imperial.ac.uk/course"],
        now=now,
        intake="Fall 2027",
    )
    for it in items:
        assert it.status == "Not found"
        assert it.date_type is None
        assert it.due_date is None
        assert it.official_date is None
        assert it.expected_date is None
        assert it.cycle_dates is None
        assert it.verification_status == "Not verified"


def test_multi_sitting_tmua_past_region_and_future_sitting(monkeypatch):
    monkeypatch.setattr(
        "app.services.search_report_service.verify_deadline_url",
        lambda **_kwargs: ("Official", True),
    )
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    items = _parse_section_items(
        raw_items=[
            {
                "label": "TMUA Sitting 1 (October)",
                "value": "12-13 October 2026",
                "date_type": "test_date",
                "due_date": "2026-10-12",
                "sitting_start": "2026-10-12",
                "sitting_end": "2026-10-13",
                "region_scope": "Global",
                "source_url": "https://www.uat-uk.org/tmua",
                "evidence": "12-13 October 2026",
            },
            {
                "label": "TMUA Sitting (China, Hong Kong, Macau)",
                "value": "15 October 2026",
                "date_type": "test_date",
                "due_date": "2026-10-15",
                "sitting_start": "2026-10-15",
                "sitting_end": "2026-10-15",
                "region_scope": "China, Hong Kong, Macau",
                "source_url": "https://www.uat-uk.org/tmua",
                "evidence": "15 October 2026",
            },
            {
                "label": "TMUA Sitting 2 (January)",
                "value": "4-8 January 2027",
                "date_type": "test_date",
                "due_date": "2027-01-04",
                "official_date": "2027-01-04",
                "sitting_start": "2027-01-04",
                "sitting_end": "2027-01-08",
                "registration_deadline": "2026-12-22",
                "region_scope": "",
                "source_url": "https://www.uat-uk.org/tmua",
                "evidence": "4-8 January 2027",
            },
        ],
        req_domain="imperial.ac.uk",
        sec_name="requirements",
        citations=["https://www.uat-uk.org/tmua"],
        now=now,
        intake="Fall 2027",
        citizenship="India",
    )
    assert items[0].cycle_group == "passed"
    assert items[0].region_applicable is True

    assert items[1].cycle_group == "passed"
    assert items[1].region_applicable is False

    assert items[2].cycle_group == "current"
    assert items[2].sitting_start == "2027-01-04"
    assert items[2].sitting_end == "2027-01-08"
    assert items[2].registration_deadline == "2026-12-22"
    assert items[2].region_applicable is None

