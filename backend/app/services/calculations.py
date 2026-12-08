from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

IST_ZONE = ZoneInfo("Asia/Kolkata")

GRADE_SCALE: dict[str, int] = {
    "A*": 7,
    "A": 6,
    "B": 5,
    "C": 4,
    "D": 3,
    "E": 2,
    "U": 1,
}

US_ELIGIBLE_CITIZENSHIPS = {"usa", "us", "united states", "u.s.", "us citizen", "permanent resident"}


def compute_days_left(target_date: date | None, today: date | None = None) -> int | None:
    if target_date is None:
        return None
    ref = today or datetime.now(IST_ZONE).date()
    return (target_date - ref).days


def compute_net_price(
    cost: float | None,
    merit: float | None,
    need_grant: float | None,
) -> float | None:
    """Return net price only when merit > 0 or need_grant > 0. Otherwise None ('Awaiting offer')."""
    m = merit or 0.0
    g = need_grant or 0.0
    if m <= 0 and g <= 0:
        return None
    if cost is None:
        return None
    return round(cost - m - g, 2)


def compute_within_target(
    net_price: float | None,
    year_one_net_price_target: float | None,
) -> bool | None:
    """Compare computed net_price against year_one_net_price_target. Never compare sticker cost."""
    if net_price is None or year_one_net_price_target is None:
        return None
    return net_price <= year_one_net_price_target


def is_fafsa_applicable(requires_fafsa: bool, citizenship: str) -> bool:
    if not requires_fafsa:
        return False
    return citizenship.strip().lower() in US_ELIGIBLE_CITIZENSHIPS


def is_css_applicable(requires_css: bool, aid_needed: bool) -> bool:
    return requires_css and aid_needed


def compute_deadline_timing(
    due_date: date,
    due_time: str | None,
    source_timezone: str | None,
    now_utc: datetime | None = None,
) -> tuple[str | None, bool, int]:
    """
    Return (ist_display, is_overdue, days_left).
    Never invents a time: IST is computed ONLY when both due_time and valid source_timezone are set.
    Handles DST via ZoneInfo.
    """
    ref_utc = now_utc or datetime.now(timezone.utc)
    ref_ist = ref_utc.astimezone(IST_ZONE)

    if due_time and source_timezone:
        try:
            tz = ZoneInfo(source_timezone.strip())
            parts = due_time.strip().split(":")
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0
            local_dt = datetime.combine(due_date, time(hour=hour, minute=minute), tzinfo=tz)
            ist_dt = local_dt.astimezone(IST_ZONE)
            ist_str = ist_dt.strftime("%Y-%m-%d %H:%M IST")
            is_overdue = ist_dt < ref_ist
            days_left = (ist_dt.date() - ref_ist.date()).days
            return ist_str, is_overdue, days_left
        except (ZoneInfoNotFoundError, ValueError, IndexError):
            pass

    days_left = (due_date - ref_ist.date()).days
    is_overdue = due_date < ref_ist.date()
    return None, is_overdue, days_left


def compute_grade_change(predicted: str, final: str) -> int | None:
    """
    Compare predicted with final only. Blank (None) until both exist.
    Positive means improved (e.g. predicted B (5) -> final A (6) => +1).
    """
    p = predicted.strip().upper()
    f = final.strip().upper()
    if not p or not f:
        return None
    if p not in GRADE_SCALE or f not in GRADE_SCALE:
        return None
    return GRADE_SCALE[f] - GRADE_SCALE[p]


def compute_percent_done(done_count: int, active_total: int) -> float:
    if active_total <= 0:
        return 0.0
    return round((done_count / active_total) * 100.0, 1)
