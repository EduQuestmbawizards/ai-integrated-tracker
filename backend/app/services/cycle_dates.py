from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.services.calculations import IST_ZONE, compute_deadline_timing


class CycleDatesInfo(BaseModel):
    previous_label: str
    upcoming_label: str
    previous_date: str | None = None
    previous_status: str = "Not found"
    upcoming_date: str | None = None
    upcoming_status: str = "Not found"
    upcoming_is_official: bool = False
    upcoming_is_expected: bool = False
    upcoming_is_verified: bool = False
    upcoming_reason: str = ""
    days_left: int | None = None
    ist_datetime: str | None = None
    reminder_days: list[int] = Field(default_factory=list)
    source_url: str = ""
    source_tag: str = ""


def _parse_intake(intake: str) -> tuple[str, int]:
    text = (intake or "").strip()
    m_year = re.search(r"(20\d{2})", text)
    year = int(m_year.group(1)) if m_year else (datetime.now(IST_ZONE).date().year + 1)
    season_match = re.match(r"([A-Za-z]+)", text)
    season = season_match.group(1).lower() if season_match else "fall"
    return season, year


def derive_deadline_year_for_month(intake: str, month: int, cycle: str = "target") -> int:
    """
    Map (intake, month, cycle) to the correct calendar year.
    For Fall YYYY intake (target cycle):
      - Aug-Dec (months 8..12) -> YYYY - 1
      - Jan-Jul (months 1..7)  -> YYYY
    For Spring YYYY intake (target cycle):
      - Jun-Dec (months 6..12) -> YYYY - 1
      - Jan-May (months 1..5)  -> YYYY
    Previous cycle is 1 year earlier.
    """
    season, intake_year = _parse_intake(intake)
    if season in ("spring", "winter"):
        target_year = intake_year - 1 if month >= 6 else intake_year
    else:
        # Fall / Autumn / Summer default
        target_year = intake_year - 1 if month >= 8 else intake_year
    return target_year - 1 if cycle == "previous" else target_year


def derive_cycle_labels(intake: str) -> tuple[str, str]:
    """Derive ('Previous Cycle (<Season> <Year-1>)', 'Upcoming Cycle (<Season> <Year>)') from intake."""
    season, year = _parse_intake(intake)
    s_title = season.title()
    return f"Previous Cycle ({s_title} {year - 1})", f"Upcoming Cycle ({s_title} {year})"


def roll_previous_to_upcoming(prev_d: date, adjust_weekday: bool = True) -> date:
    """Roll a previous-cycle date forward by +1 year (only once), adjusting weekends to nearest weekday."""
    try:
        rolled = prev_d.replace(year=prev_d.year + 1)
    except ValueError:
        rolled = prev_d.replace(year=prev_d.year + 1, day=28)
    if adjust_weekday:
        if rolled.weekday() == 5:
            rolled = rolled - timedelta(days=1)
        elif rolled.weekday() == 6:
            rolled = rolled + timedelta(days=1)
    return rolled


REMINDER_THRESHOLDS: tuple[int, ...] = (30, 14, 7, 2)


def build_cycle_dates_pair(
    intake: str,
    previous_date: date | None = None,
    upcoming_official_date: date | None = None,
    upcoming_expected_date: date | None = None,
    upcoming_is_verified: bool = False,
    upcoming_reason: str = "",
    due_time: str | None = None,
    source_timezone: str | None = None,
    reminders_enabled: bool = True,
    submission_status: str = "Not yet",
    is_opening_date: bool = False,
    source_url: str = "",
    source_tag: str = "",
    today: date | None = None,
) -> CycleDatesInfo:
    """Build a unified Previous Cycle + Upcoming Cycle date pair without inventing dates."""
    ref_today = today or datetime.now(IST_ZONE).date()
    prev_label, up_label = derive_cycle_labels(intake)

    prev_iso = previous_date.isoformat() if previous_date else None
    prev_status = "Passed" if previous_date else "Not found"

    chosen_up = upcoming_official_date or upcoming_expected_date
    up_iso = chosen_up.isoformat() if chosen_up else None
    is_official = upcoming_official_date is not None
    is_expected = (not is_official) and (upcoming_expected_date is not None)

    days_left: int | None = None
    ist_str: str | None = None
    rem_days: list[int] = []

    if chosen_up is None:
        up_status = "Not found"
    elif chosen_up < ref_today:
        # Today is already past this Upcoming Cycle date (e.g. Early Action): keep in Upcoming, mark Passed
        up_status = "Passed"
        ist_str, _, _ = compute_deadline_timing(chosen_up, due_time, source_timezone, datetime.now(timezone.utc))
    else:
        up_status = "Opening" if is_opening_date else ("Official" if is_official else "Expected")
        ist_str, _, dl = compute_deadline_timing(chosen_up, due_time, source_timezone, datetime.now(timezone.utc))
        days_left = dl
        if not is_opening_date and reminders_enabled and submission_status == "Not yet":
            rem_days = [t for t in REMINDER_THRESHOLDS if 0 <= dl <= t]

    return CycleDatesInfo(
        previous_label=prev_label,
        upcoming_label=up_label,
        previous_date=prev_iso,
        previous_status=prev_status,
        upcoming_date=up_iso,
        upcoming_status=up_status,
        upcoming_is_official=is_official,
        upcoming_is_expected=is_expected,
        upcoming_is_verified=(upcoming_is_verified if is_official else False),
        upcoming_reason=upcoming_reason,
        days_left=days_left,
        ist_datetime=ist_str,
        reminder_days=rem_days,
        source_url=source_url,
        source_tag=source_tag,
    )
