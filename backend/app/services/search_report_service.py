from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from google.genai import types
from openai.types.responses import WebSearchToolParam
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import AICache
from app.schemas.search_report import (
    ALL_SECTIONS,
    SearchAllRequest,
    SearchAllResponse,
    SearchReportItem,
    SearchSectionName,
    SearchSectionRequest,
    SearchSectionResponse,
)
from app.services.ai_provider import (
    _extract_groq_citations,
    _extract_json_object,
    get_ai_adapter,
)
from app.services.calculations import compute_deadline_timing
from app.services.cycle_dates import (
    build_cycle_dates_pair,
    derive_deadline_year_for_month,
    roll_previous_to_upcoming,
)
from app.services.url_verifier import (
    is_official_domain,
    verify_deadline_url,
    verify_fact_source,
)

SEARCH_SCHEMA_VERSION = "search-v3"

SECTION_INSTRUCTIONS: dict[SearchSectionName, str] = {
    "overview": (
        "Find official program overview: exact program title, degree type (e.g. B.S., B.A., M.S., MBA), "
        "duration (e.g. 4 years / 2 years), campus location, and official program/admissions URLs."
    ),
    "eligibility": (
        "Find official eligibility requirements for the student's curriculum and citizenship: "
        "minimum grades/subjects, SAT/ACT/GRE/GMAT policy, English proficiency (IELTS/TOEFL/DET min scores), "
        "and backlog/gap year policy."
    ),
    "requirements": (
        "Find application requirements: application fee + fee waiver availability and how to get it, "
        "LOR count, SOP/essays, resume/CV, portfolio/audition, transcripts, and credential evaluation (WES etc.)."
    ),
    "deadlines": (
        "Find ALL application deadlines (EA, ED, RD, Priority, UCAS, etc.), financial aid deadlines, "
        "scholarship deadlines, and application opening dates (label as 'Application Opening'). "
        "CRITICAL YEAR RULE: The student's intake (e.g. Fall 2027) is the INTAKE, NOT the deadline year. "
        "For Fall 2027 intake, Aug-Dec deadlines are in 2026 (e.g. Nov 15, 2026) and Jan-Jul deadlines "
        "are in 2027 (e.g. Jan 15, 2027). Previous cycle (Fall 2026) is 1 year earlier. "
        "For UK universities, also check ucas.com. Include BOTH previous cycle AND target cycle dates. "
        "Search official pages FIRST; if not listed, check trusted portals with exact source_url."
    ),
    "cost": (
        "Find official annual and full-course costs: tuition, mandatory fees, housing, food/meals, "
        "health insurance, books/supplies, travel, and total per year + full course in original currency "
        "AND in INR with the exchange rate and rate date."
    ),
    "scholarships": (
        "Find university scholarships AND official external provider scholarships (only from official "
        "providers, never aggregators): amount, eligibility, international students allowed (Yes/No), "
        "deadline, how to apply, and official link."
    ),
    "financial_aid": (
        "Find need-based and merit aid policies for this applicant's citizenship, and required forms "
        "(FAFSA, CSS Profile, ISFAA, etc.)."
    ),
    "how_to_apply": (
        "Provide the official step-by-step application process (portal, portfolio upload, score sending, "
        "financial aid submission, and tracking). For each step, include the exact due_date (YYYY-MM-DD) "
        "from the official deadlines found by web search if applicable (otherwise null)."
    ),
}


_UNRELATED_DATE_PREFIX = re.compile(
    r"(updated|last\s+updated|published|posted|copyright|©|event|webinar|"
    r"info\s+session|open\s+house|tour|checked|visited)\s*[:\-]?\s*$",
    re.IGNORECASE,
)


def _extract_iso_date_from_text(text: str) -> str | None:
    s = (text or "").strip()
    if not s or s.lower() == "not found":
        return None
    found: set[str] = set()
    for m_iso in re.finditer(r"\b(20\d{2}-\d{2}-\d{2})\b", s):
        prefix = s[max(0, m_iso.start() - 25) : m_iso.start()]
        if _UNRELATED_DATE_PREFIX.search(prefix):
            continue
        found.add(m_iso.group(1))
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        for m_txt in re.finditer(
            r"\b(?:[A-Za-z]+\s+\d{1,2},\s+20\d{2}|\d{1,2}\s+[A-Za-z]+\s+20\d{2})\b",
            s,
        ):
            prefix = s[max(0, m_txt.start() - 25) : m_txt.start()]
            if _UNRELATED_DATE_PREFIX.search(prefix):
                continue
            try:
                found.add(datetime.strptime(m_txt.group(0), fmt).date().isoformat())
            except ValueError:
                continue
    # Only return if there is a single unambiguous date
    return next(iter(found)) if len(found) == 1 else None


def _is_opening_label(label: str) -> bool:
    low = (label or "").lower()
    return any(k in low for k in ("open", "opens", "start date", "application start", "launch"))


def _safe_float(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "")
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _next_future_cycle_date(d_obj: date, today_d: date, adjust_weekday: bool = True) -> date:
    """Roll a previous-cycle date forward by +1 year once (never double-roll), adjusting weekends."""
    _ = today_d
    return roll_previous_to_upcoming(d_obj, adjust_weekday=adjust_weekday)


def validate_university_match(
    canonical_name: str,
    short_name: str,
    official_domain: str,
    items: list[dict],
    section: str = "",
) -> bool:
    """Reject responses that leak another university's domain or canonical name."""
    from app.services.university_resolver import KNOWN_UNIVERSITIES

    req_canon = canonical_name.strip().lower()
    req_dom = official_domain.strip().lower().removeprefix("www.")
    req_short = short_name.strip().lower()

    other_domains = {
        u.official_domain.lower().removeprefix("www."): u.canonical_name.lower()
        for u in KNOWN_UNIVERSITIES
        if u.canonical_name.lower() != req_canon
        and (not req_dom or u.official_domain.lower().removeprefix("www.") != req_dom)
    }

    for it in items:
        src = str(it.get("source_url") or "").lower()
        text = f"{it.get('label', '')} {it.get('value', '')}".lower()
        for dom, other_name in other_domains.items():
            if dom and dom in src and section not in ("scholarships", "cost"):
                return False
            if other_name and len(other_name) > 8 and other_name in text and other_name not in req_canon:
                return False
        # Also catch explicit short-name mismatch like "MDU:" when searching "BMU"
        if req_short and len(req_short) >= 2:
            m = re.match(r"^([a-z]{2,6})\s*:", text)
            if m and m.group(1) != req_short:
                return False
    return True


def build_section_cache_key(req: SearchSectionRequest, provider: str, model: str) -> str:
    raw = "|".join(
        [
            SEARCH_SCHEMA_VERSION,
            req.section,
            provider.lower(),
            model.lower(),
            req.canonical_name.strip().lower(),
            req.course.strip().lower(),
            req.degree_level.strip().lower(),
            req.intake.strip().lower(),
            req.citizenship.strip().lower(),
            req.curriculum.strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_section_prompt(req: SearchSectionRequest) -> str:
    instr = SECTION_INSTRUCTIONS[req.section]
    return (
        f"Research section '{req.section}' for {req.canonical_name} "
        f"(official domain: {req.official_domain or 'unknown'}, country: {req.country}).\n"
        f"Course: {req.course}\n"
        f"Degree: {req.degree_level}\n"
        f"Intake: {req.intake}\n"
        f"Student citizenship: {req.citizenship or 'International'}\n"
        f"Curriculum: {req.curriculum} ({req.grades_summary or 'not specified'})\n\n"
        f"Task: {instr}\n\n"
        "RULES (STRICT ANTI-HALLUCINATION):\n"
        "- You MUST run web_search first. Prefer official university pages, and fall back to trusted "
        "admissions/education portals if the official page lacks the date.\n"
        "- NEVER guess or invent dates, fees, or URLs from memory.\n"
        "- Every non-'Not found' item MUST include the exact direct source_url from web_search.\n"
        "- If not found in web_search results, set value to 'Not found' and set official_page_to_check.\n"
        "- If only last year's figure exists, set is_estimated=true, label academic_year, "
        "and set estimate_basis.\n"
        "- Prefer concise official HTML pages over large PDF brochures and keep values brief.\n"
        "- Return ONLY valid JSON matching:\n"
        '{"summary_note": "brief note", "items": [{'
        '"label": "item name", "value": "exact fact or Not found", '
        '"source_url": "https://...", "official_page_to_check": "https://...", '
        '"academic_year": "2026-2027", "is_estimated": false, '
        '"estimate_basis": "Last cycle date & source if estimated, else empty", '
        '"due_date": "YYYY-MM-DD or null", "official_date": "YYYY-MM-DD or null", '
        '"expected_date": "YYYY-MM-DD or null", '
        '"due_time": "HH:MM or null", "source_timezone": "IANA TZ or null", '
        '"currency": "USD/GBP/etc or null", "amount_original": null, '
        '"amount_inr": null, "exchange_rate_info": "1 USD = X INR (date) or null", '
        '"international_allowed": "Yes/No/null"}]}'
    )


def run_search_section(req: SearchSectionRequest, db: Session) -> SearchSectionResponse:
    intake = req.intake
    settings = get_settings()
    provider_name = settings.ai_provider.strip().lower()
    if provider_name == "groq":
        model_name = settings.groq_model
    elif provider_name == "gemini":
        model_name = settings.gemini_model
    else:
        model_name = settings.openai_model
    cache_key = build_section_cache_key(req, provider_name, model_name)
    now = datetime.now(timezone.utc)

    if not req.refresh:
        cached = db.scalar(select(AICache).where(AICache.cache_key == cache_key))
        if cached:
            exp = cached.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp > now:
                data = cached.response_json
                return SearchSectionResponse.model_validate({**data, "cached": True})

    adapter, provider_name, model_name = get_ai_adapter()
    prompt = _build_section_prompt(req)

    citations: list[str] = []
    raw_text = "{}"

    # Allow secondary sources for scholarships, cost, and deadlines fallback
    restrict_domain = (
        req.official_domain
        if req.official_domain and req.section not in ("scholarships", "cost", "deadlines")
        else ""
    )

    if provider_name == "openai":
        tool_cfg: WebSearchToolParam = {"type": "web_search"}
        if restrict_domain:
            tool_cfg["filters"] = {"allowed_domains": [restrict_domain]}
        response = adapter.client.responses.create(  # type: ignore[attr-defined]
            model=model_name,
            input=prompt,
            tools=[tool_cfg],
            include=["web_search_call.action.sources"],
        )
        for item in getattr(response, "output", []) or []:
            if getattr(item, "type", None) == "web_search_call":
                action = getattr(item, "action", None)
                for src in getattr(action, "sources", []) or []:
                    url = src if isinstance(src, str) else getattr(src, "url", "")
                    if url:
                        citations.append(str(url))
        raw_text = getattr(response, "output_text", "") or "{}"
    elif provider_name == "groq":
        alt = "openai/gpt-oss-120b" if model_name == "openai/gpt-oss-20b" else "openai/gpt-oss-20b"
        msg = None
        last_exc: Exception | None = None
        # Always require live browser_search — never fall back to ungrounded memory
        for groq_m in (model_name, alt):
            try:
                response = adapter.client.chat.completions.create(  # type: ignore[attr-defined]
                    model=groq_m,
                    messages=[{"role": "user", "content": prompt}],
                    tools=[{"type": "browser_search"}],
                    max_completion_tokens=2800,
                )
                msg = response.choices[0].message
                model_name = groq_m
                break
            except Exception as exc:
                last_exc = exc
                err_low = str(exc).lower()
                if "429" in err_low or "rate_limit" in err_low or "tool_use_failed" in err_low:
                    continue
                raise
        if msg is None:
            assert last_exc is not None
            raise last_exc
        citations = _extract_groq_citations(msg)
        raw_text = msg.content or "{}"
    else:
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        response = adapter.client.models.generate_content(  # type: ignore[attr-defined]
            model=model_name,
            contents=prompt,
            config=config,
        )
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            g_meta = getattr(candidates[0], "grounding_metadata", None)
            if g_meta and getattr(g_meta, "grounding_chunks", None):
                for chunk in g_meta.grounding_chunks:
                    web = getattr(chunk, "web", None)
                    if web and web.uri:
                        citations.append(web.uri)
        raw_text = getattr(response, "text", "") or "{}"

    parsed = _extract_json_object(raw_text)
    items_out: list[SearchReportItem] = []

    for raw_item in parsed.get("items", []):
        src_url = str(raw_item.get("source_url") or "")
        val = str(raw_item.get("value") or "Not found")
        acad_yr = str(raw_item.get("academic_year") or "")
        is_est = bool(raw_item.get("is_estimated", False)) or (
            "expected" in acad_yr.lower() or "estimated" in acad_yr.lower()
        )
        est_basis = str(raw_item.get("estimate_basis") or "")
        if is_est and not est_basis and src_url:
            est_basis = f"Based on prior cycle ({src_url})"

        # Expected/estimated dates must NEVER be marked Verified
        if is_est or val.strip().lower() == "not found" or not src_url:
            v_status = "Not verified"
        else:
            v_status = verify_fact_source(
                source_url=src_url,
                proposed_value=val,
                official_domain=req.official_domain,
                provider_citations=citations,
            )

        ist_dt: str | None = None
        off_d_raw = raw_item.get("official_date")
        exp_d_raw = raw_item.get("expected_date")
        due_d_str = raw_item.get("due_date") or off_d_raw or exp_d_raw
        if not due_d_str and val.strip().lower() != "not found":
            due_d_str = _extract_iso_date_from_text(val)
        due_t_str = raw_item.get("due_time")
        tz_str = raw_item.get("source_timezone")

        # Determine source_tag and guarantee at least one of official_date / expected_date when a date exists
        on_official_domain = is_official_domain(src_url, req.official_domain)
        if req.section in ("deadlines", "scholarships") and due_d_str:
            norm_check_d = str(due_d_str).replace("\u2011", "-")
            lbl_tag, seen_on_page = verify_deadline_url(
                source_url=src_url,
                date_iso=norm_check_d,
                official_domain=req.official_domain,
                university_name=req.canonical_name,
                course=req.course,
                degree_level=req.degree_level,
                intake=intake,
                deadline_label=str(raw_item.get("label") or ""),
                is_estimated=is_est,
            )
            # If AI put wrong year (e.g. 2027-11-15 for Fall 2027 EA), test intake-inferred year
            if lbl_tag == "Unverified" and not is_est:
                try:
                    parsed_d = date.fromisoformat(norm_check_d)
                    inf_y = derive_deadline_year_for_month(intake, parsed_d.month, "target")
                    if inf_y != parsed_d.year:
                        cand_d = parsed_d.replace(year=inf_y).isoformat()
                        lbl2, seen2 = verify_deadline_url(
                            source_url=src_url,
                            date_iso=cand_d,
                            official_domain=req.official_domain,
                            university_name=req.canonical_name,
                            course=req.course,
                            degree_level=req.degree_level,
                            intake=intake,
                            deadline_label=str(raw_item.get("label") or ""),
                            is_estimated=False,
                        )
                        if seen2:
                            lbl_tag, seen_on_page = lbl2, seen2
                            due_d_str = cand_d
                            if off_d_raw:
                                off_d_raw = cand_d
                except ValueError:
                    pass

            source_tag = lbl_tag
            if lbl_tag in ("Official", "Official (year inferred)") and seen_on_page and not is_est:
                v_status = "Verified"
            elif lbl_tag == "Unverified":
                v_status = "Not verified"
        elif is_est:
            source_tag = "Expected (estimated from last year)"
        elif v_status == "Verified" and (on_official_domain or req.section == "scholarships"):
            source_tag = "Official"
        elif on_official_domain:
            source_tag = "Official"
        elif src_url:
            source_tag = "Unofficial"
        else:
            source_tag = "Unverified"

        norm_due = str(due_d_str).replace("\u2011", "-") if due_d_str else None
        norm_off = str(off_d_raw).replace("\u2011", "-") if off_d_raw else None
        norm_exp = str(exp_d_raw).replace("\u2011", "-") if exp_d_raw else None
        if norm_due:
            if source_tag in ("Official", "Official (year inferred)", "Official (Unverified)"):
                if not norm_off:
                    norm_off = norm_due
                # Official date found -> clear expected_date so only Official Date is shown
                norm_exp = None
            elif not norm_exp:
                norm_exp = norm_due

        cycle_group: Literal["passed", "current", "next_cycle"] = "next_cycle" if is_est else "current"
        if norm_due:
            try:
                d_obj = date.fromisoformat(norm_due)
                prev_cycle_y = derive_deadline_year_for_month(intake, d_obj.month, "previous")
                if is_est and d_obj.year <= prev_cycle_y:
                    d_obj = _next_future_cycle_date(d_obj, now.date())
                    norm_due = d_obj.isoformat()
                    norm_exp = norm_due
                    norm_off = None
                if not is_est:
                    # Only dates from previous cycle year (e.g. Fall 2026) go in "passed";
                    # passed Fall 2027 dates (e.g. 2026-11-15) stay in "current" (Upcoming, marked Passed).
                    cycle_group = "passed" if d_obj.year <= prev_cycle_y else "current"
                if due_t_str and tz_str:
                    ist_dt, _, _ = compute_deadline_timing(d_obj, str(due_t_str), str(tz_str), now)
            except ValueError:
                ist_dt = None

        item_status: Literal["Official", "Expected", "Unofficial", "Not found"] = (
            "Not found"
            if val.strip().lower() == "not found"
            else ("Expected" if is_est else ("Official" if "Official" in source_tag else "Unofficial"))
        )
        item_cycle: Literal["previous", "target"] = (
            "previous" if cycle_group == "passed" else "target"
        )
        raw_conf = _safe_float(raw_item.get("confidence"))
        if raw_conf is None:
            raw_conf = (
                0.0
                if item_status == "Not found"
                else (0.95 if v_status == "Verified" else (0.6 if item_status == "Expected" else 0.5))
            )

        cd_obj = None
        if norm_due or norm_off or norm_exp:
            try:
                p_d = date.fromisoformat(norm_due) if (cycle_group == "passed" and norm_due) else None
                u_off = date.fromisoformat(norm_off) if (cycle_group != "passed" and norm_off) else None
                u_exp = date.fromisoformat(norm_exp) if (cycle_group != "passed" and norm_exp) else None
                cd_obj = build_cycle_dates_pair(
                    intake=intake,
                    previous_date=p_d,
                    upcoming_official_date=u_off,
                    upcoming_expected_date=u_exp,
                    upcoming_is_verified=(v_status == "Verified"),
                    upcoming_reason=est_basis,
                    due_time=str(due_t_str) if due_t_str else None,
                    source_timezone=str(tz_str) if tz_str else None,
                    is_opening_date=_is_opening_label(str(raw_item.get("label") or "")),
                    source_url=src_url,
                    source_tag=source_tag,
                    today=now.date(),
                )
            except ValueError:
                cd_obj = None

        items_out.append(
            SearchReportItem(
                label=str(raw_item.get("label") or "Detail"),
                value=val,
                status=item_status,
                source_url=src_url,
                source_title=str(raw_item.get("source_title") or ""),
                official_page_to_check=str(raw_item.get("official_page_to_check") or ""),
                academic_year=acad_yr,
                last_checked_at=now,
                verification_status="Verified" if v_status == "Verified" else "Not verified",
                cycle=item_cycle,
                confidence=raw_conf,
                due_date=norm_due,
                official_date=norm_off,
                expected_date=norm_exp,
                source_tag=source_tag,
                due_time=str(due_t_str) if due_t_str else None,
                source_timezone=str(tz_str) if tz_str else None,
                ist_datetime=ist_dt,
                is_estimated=is_est,
                estimate_basis=est_basis,
                cycle_group=cycle_group,
                currency=str(raw_item["currency"]) if raw_item.get("currency") is not None else None,
                amount_original=_safe_float(raw_item.get("amount_original")),
                amount_inr=_safe_float(raw_item.get("amount_inr")),
                exchange_rate_info=(
                    str(raw_item["exchange_rate_info"])
                    if raw_item.get("exchange_rate_info") is not None
                    else None
                ),
                international_allowed=(
                    str(raw_item["international_allowed"])
                    if raw_item.get("international_allowed") is not None
                    else None
                ),
                cycle_dates=cd_obj,
            )
        )

    # For any passed deadline/scholarship without a future cycle entry, project next-cycle Expected date
    if req.section in ("deadlines", "scholarships"):
        future_labels = {
            it.label.strip().lower()
            for it in items_out
            if it.cycle_group in ("current", "next_cycle") and it.due_date
        }
        projected: list[SearchReportItem] = []
        for it in items_out:
            if it.cycle_group == "passed" and it.due_date and it.label.strip().lower() not in future_labels:
                try:
                    d_obj = date.fromisoformat(it.due_date)
                except ValueError:
                    continue
                next_d = _next_future_cycle_date(d_obj, now.date()).isoformat()
                future_labels.add(it.label.strip().lower())
                projected.append(
                    SearchReportItem(
                        label=f"{it.label} (Next Cycle Expected)",
                        value=next_d,
                        status="Expected",
                        source_url=it.source_url,
                        source_title=it.source_title,
                        official_page_to_check=it.official_page_to_check,
                        academic_year="Next Cycle",
                        last_checked_at=now,
                        verification_status="Not verified",
                        cycle="target",
                        confidence=0.6,
                        due_date=next_d,
                        official_date=None,
                        expected_date=next_d,
                        source_tag="Expected (estimated from last year)",
                        due_time=it.due_time,
                        source_timezone=it.source_timezone,
                        ist_datetime=None,
                        is_estimated=True,
                        estimate_basis=f"Expected (estimated from last year: {it.due_date})",
                        cycle_group="next_cycle",
                        currency=it.currency,
                        amount_original=it.amount_original,
                        amount_inr=it.amount_inr,
                        exchange_rate_info=it.exchange_rate_info,
                        international_allowed=it.international_allowed,
                    )
                )
        items_out.extend(projected)

    result = SearchSectionResponse(
        section=req.section,
        provider=provider_name,
        model=model_name,
        cached=False,
        items=items_out,
        summary_note=str(parsed.get("summary_note") or ""),
    )

    expires_at = now + timedelta(hours=settings.ai_cache_ttl_hours)
    existing_cache = db.scalar(select(AICache).where(AICache.cache_key == cache_key))
    payload_dict = result.model_dump(mode="json")
    if existing_cache:
        existing_cache.response_json = payload_dict
        existing_cache.expires_at = expires_at
    else:
        db.add(
            AICache(
                cache_key=cache_key,
                provider=provider_name,
                response_json=payload_dict,
                expires_at=expires_at,
            )
        )
    db.commit()

    return result


def _parse_section_items(
    raw_items: list[dict],
    req_domain: str,
    sec_name: SearchSectionName,
    citations: list[str],
    now: datetime,
    intake: str = "Fall 2027",
) -> list[SearchReportItem]:
    items_out: list[SearchReportItem] = []
    for raw_item in raw_items:
        src_url = str(raw_item.get("source_url") or "")
        val = str(raw_item.get("value") or "Not found")
        acad_yr = str(raw_item.get("academic_year") or "")
        is_est = bool(raw_item.get("is_estimated", False)) or (
            "expected" in acad_yr.lower() or "estimated" in acad_yr.lower()
        )
        est_basis = str(raw_item.get("estimate_basis") or "")
        if is_est and not est_basis and src_url:
            est_basis = f"Based on prior cycle ({src_url})"

        if is_est or val.strip().lower() == "not found" or not src_url:
            v_status = "Not verified"
        else:
            v_status = verify_fact_source(
                source_url=src_url,
                proposed_value=val,
                official_domain=req_domain,
                provider_citations=citations,
            )

        ist_dt: str | None = None
        off_d_raw = raw_item.get("official_date")
        exp_d_raw = raw_item.get("expected_date")
        due_d_str = raw_item.get("due_date") or off_d_raw or exp_d_raw
        if not due_d_str and val.strip().lower() != "not found":
            due_d_str = _extract_iso_date_from_text(val)
        due_t_str = raw_item.get("due_time")
        tz_str = raw_item.get("source_timezone")

        on_official_domain = is_official_domain(src_url, req_domain)
        if sec_name in ("deadlines", "scholarships") and due_d_str:
            norm_check_d = str(due_d_str).replace("\u2011", "-")
            lbl_tag, seen_on_page = verify_deadline_url(
                source_url=src_url,
                date_iso=norm_check_d,
                official_domain=req_domain,
                university_name=req_domain or "",
                deadline_label=str(raw_item.get("label") or ""),
                is_estimated=is_est,
            )
            source_tag = lbl_tag
            if lbl_tag == "Official" and seen_on_page and not is_est:
                v_status = "Verified"
            elif lbl_tag == "Unverified":
                v_status = "Not verified"
        elif is_est:
            source_tag = "Expected (estimated from last year)"
        elif v_status == "Verified" and (on_official_domain or sec_name == "scholarships"):
            source_tag = "Official"
        elif on_official_domain:
            source_tag = "Official"
        elif src_url:
            source_tag = "Unofficial"
        else:
            source_tag = "Unverified"

        norm_due = str(due_d_str).replace("\u2011", "-") if due_d_str else None
        norm_off = str(off_d_raw).replace("\u2011", "-") if off_d_raw else None
        norm_exp = str(exp_d_raw).replace("\u2011", "-") if exp_d_raw else None
        if norm_due:
            if source_tag in ("Official", "Official (year inferred)", "Official (Unverified)"):
                if not norm_off:
                    norm_off = norm_due
                # Official date found -> clear expected_date so only Official Date is shown
                norm_exp = None
            elif not norm_exp:
                norm_exp = norm_due

        cycle_group: Literal["passed", "current", "next_cycle"] = "next_cycle" if is_est else "current"
        if norm_due:
            try:
                d_obj = date.fromisoformat(norm_due)
                prev_cycle_y = derive_deadline_year_for_month(intake, d_obj.month, "previous")
                if is_est and d_obj.year <= prev_cycle_y:
                    d_obj = _next_future_cycle_date(d_obj, now.date())
                    norm_due = d_obj.isoformat()
                    norm_exp = norm_due
                    norm_off = None
                if not is_est:
                    # Only dates from previous cycle year (e.g. Fall 2026) go in "passed";
                    # passed Fall 2027 dates (e.g. 2026-11-15) stay in "current" (Upcoming, marked Passed).
                    cycle_group = "passed" if d_obj.year <= prev_cycle_y else "current"
                if due_t_str and tz_str:
                    ist_dt, _, _ = compute_deadline_timing(d_obj, str(due_t_str), str(tz_str), now)
            except ValueError:
                ist_dt = None

        item_status: Literal["Official", "Expected", "Unofficial", "Not found"] = (
            "Not found"
            if val.strip().lower() == "not found"
            else ("Expected" if is_est else ("Official" if "Official" in source_tag else "Unofficial"))
        )
        item_cycle: Literal["previous", "target"] = (
            "previous" if cycle_group == "passed" else "target"
        )
        raw_conf = _safe_float(raw_item.get("confidence"))
        if raw_conf is None:
            raw_conf = (
                0.0
                if item_status == "Not found"
                else (0.95 if v_status == "Verified" else (0.6 if item_status == "Expected" else 0.5))
            )

        cd_obj = None
        if norm_due or norm_off or norm_exp:
            try:
                p_d = date.fromisoformat(norm_due) if (cycle_group == "passed" and norm_due) else None
                u_off = date.fromisoformat(norm_off) if (cycle_group != "passed" and norm_off) else None
                u_exp = date.fromisoformat(norm_exp) if (cycle_group != "passed" and norm_exp) else None
                cd_obj = build_cycle_dates_pair(
                    intake=intake,
                    previous_date=p_d,
                    upcoming_official_date=u_off,
                    upcoming_expected_date=u_exp,
                    upcoming_is_verified=(v_status == "Verified"),
                    upcoming_reason=est_basis,
                    due_time=str(due_t_str) if due_t_str else None,
                    source_timezone=str(tz_str) if tz_str else None,
                    is_opening_date=_is_opening_label(str(raw_item.get("label") or "")),
                    source_url=src_url,
                    source_tag=source_tag,
                    today=now.date(),
                )
            except ValueError:
                cd_obj = None

        items_out.append(
            SearchReportItem(
                label=str(raw_item.get("label") or "Detail"),
                value=val,
                status=item_status,
                source_url=src_url,
                source_title=str(raw_item.get("source_title") or ""),
                official_page_to_check=str(raw_item.get("official_page_to_check") or ""),
                academic_year=acad_yr,
                last_checked_at=now,
                verification_status="Verified" if v_status == "Verified" else "Not verified",
                cycle=item_cycle,
                confidence=raw_conf,
                due_date=norm_due,
                official_date=norm_off,
                expected_date=norm_exp,
                source_tag=source_tag,
                due_time=str(due_t_str) if due_t_str else None,
                source_timezone=str(tz_str) if tz_str else None,
                ist_datetime=ist_dt,
                is_estimated=is_est,
                estimate_basis=est_basis,
                cycle_group=cycle_group,
                currency=str(raw_item["currency"]) if raw_item.get("currency") is not None else None,
                amount_original=_safe_float(raw_item.get("amount_original")),
                amount_inr=_safe_float(raw_item.get("amount_inr")),
                exchange_rate_info=(
                    str(raw_item["exchange_rate_info"])
                    if raw_item.get("exchange_rate_info") is not None
                    else None
                ),
                international_allowed=(
                    str(raw_item["international_allowed"])
                    if raw_item.get("international_allowed") is not None
                    else None
                ),
                cycle_dates=cd_obj,
            )
        )

    # For any passed deadline/scholarship without a future cycle entry, project next-cycle Expected date
    if sec_name in ("deadlines", "scholarships"):
        future_labels = {
            it.label.strip().lower()
            for it in items_out
            if it.cycle_group in ("current", "next_cycle") and it.due_date
        }
        projected: list[SearchReportItem] = []
        for it in items_out:
            if it.cycle_group == "passed" and it.due_date and it.label.strip().lower() not in future_labels:
                try:
                    d_obj = date.fromisoformat(it.due_date)
                except ValueError:
                    continue
                next_d = _next_future_cycle_date(d_obj, now.date()).isoformat()
                future_labels.add(it.label.strip().lower())
                projected.append(
                    SearchReportItem(
                        label=f"{it.label} (Next Cycle Expected)",
                        value=next_d,
                        status="Expected",
                        source_url=it.source_url,
                        source_title=it.source_title,
                        official_page_to_check=it.official_page_to_check,
                        academic_year="Next Cycle",
                        last_checked_at=now,
                        verification_status="Not verified",
                        cycle="target",
                        confidence=0.6,
                        due_date=next_d,
                        official_date=None,
                        expected_date=next_d,
                        source_tag="Expected (estimated from last year)",
                        due_time=it.due_time,
                        source_timezone=it.source_timezone,
                        ist_datetime=None,
                        is_estimated=True,
                        estimate_basis=f"Expected (estimated from last year: {it.due_date})",
                        cycle_group="next_cycle",
                        currency=it.currency,
                        amount_original=it.amount_original,
                        amount_inr=it.amount_inr,
                        exchange_rate_info=it.exchange_rate_info,
                        international_allowed=it.international_allowed,
                    )
                )
        items_out.extend(projected)
    return items_out


def run_search_all_sections(req: SearchAllRequest, db: Session) -> SearchAllResponse:
    """Fetch all 8 sections in a single grounded web-search call to minimize token usage."""
    settings = get_settings()
    provider_name = settings.ai_provider.strip().lower()
    if provider_name == "groq":
        model_name = settings.groq_model
    elif provider_name == "gemini":
        model_name = settings.gemini_model
    else:
        model_name = settings.openai_model

    now = datetime.now(timezone.utc)
    out_sections: dict[SearchSectionName, SearchSectionResponse] = {}

    if not req.refresh:
        all_cached = True
        for sec in ALL_SECTIONS:
            sec_req = SearchSectionRequest(**req.model_dump(), section=sec)
            ck = build_section_cache_key(sec_req, provider_name, model_name)
            cached = db.scalar(select(AICache).where(AICache.cache_key == ck))
            if cached:
                exp = cached.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp > now and cached.response_json.get("items"):
                    out_sections[sec] = SearchSectionResponse.model_validate(
                        {**cached.response_json, "cached": True}
                    )
                    continue
            all_cached = False
            break
        if all_cached and len(out_sections) == len(ALL_SECTIONS):
            return SearchAllResponse(
                provider=provider_name,
                model=model_name,
                sections=out_sections,
            )

    adapter, provider_name, model_name = get_ai_adapter()
    prompt = (
        f"Research official admissions details ONLY for {req.canonical_name} "
        f"(domain: {req.official_domain or 'unknown'}, country: {req.country}). "
        "NEVER mix data from any other university.\n"
        f"Course: {req.course} | Degree: {req.degree_level} | Intake: {req.intake}\n"
        f"Citizenship: {req.citizenship or 'International'} | Curriculum: {req.curriculum}\n\n"
        "Use live web search first. Never guess. Prefer official HTML pages over large PDFs.\n"
        f"CRITICAL YEAR RULE: '{req.intake}' is the INTAKE, NOT the deadline year. "
        "For Fall 2027 intake, Aug-Dec deadlines are in 2026 (e.g. Nov 15, 2026) and Jan-Jul deadlines "
        "are in 2027 (e.g. Jan 15, 2027). Previous cycle (Fall 2026) is 1 year earlier. "
        "For UK universities, also check ucas.com.\n"
        "Include in overview: Program Title, Degree Type, Duration, Campus.\n"
        "Include in eligibility: Grades, SAT/ACT/GRE/GMAT, IELTS/TOEFL/DET min scores, "
        "Backlog/Gap policy.\n"
        "Include in requirements: Application Fee, Fee Waiver & how to get it, LOR count, "
        "SOP/Essay, Resume, Portfolio, Credential Evaluation (WES).\n"
        "Include in cost: Tuition, Mandatory Fees, Housing, Food, Insurance, Books, Travel, "
        "Total Year-One & Full Course in original currency + INR/USD with rate date.\n"
        "Return ONLY valid JSON with all 8 keys (every section MUST have at least 2 items, "
        "especially deadlines and cost):\n"
        '{"sections": {"overview": {"items": [...]}, "eligibility": {"items": [...]}, '
        '"requirements": {"items": [...]}, "deadlines": {"items": [...]}, '
        '"cost": {"items": [...]}, "scholarships": {"items": [...]}, '
        '"financial_aid": {"items": [...]}, "how_to_apply": {"items": [...]}}}\n'
        "Each item: {\"label\": \"...\", \"value\": \"...\", \"source_url\": \"https://...\", "
        "\"source_title\": \"...\", \"academic_year\": \"2026-2027\", \"is_estimated\": false, "
        "\"estimate_basis\": \"\", \"official_date\": \"YYYY-MM-DD or null\", "
        "\"expected_date\": \"YYYY-MM-DD or null\", \"due_date\": \"YYYY-MM-DD or null\", "
        "\"due_time\": \"HH:MM or null\", \"source_timezone\": \"IANA TZ or null\", "
        "\"currency\": \"USD/INR/GBP or null\", \"amount_original\": null, "
        "\"amount_inr\": null, \"exchange_rate_info\": null}."
    )

    citations: list[str] = []
    raw_text = "{}"
    tokens_used: int | None = None
    parsed: dict = {}

    for attempt in range(2):
        attempt_prompt = (
            prompt
            if attempt == 0
            else (
                f"RETRY STRICTLY: Previous response had invalid JSON or referenced another university. "
                f"Research ONLY {req.canonical_name} ({req.official_domain}).\n\n{prompt}"
            )
        )
        citations = []
        if provider_name == "groq":
            alt = "openai/gpt-oss-120b" if model_name == "openai/gpt-oss-20b" else "openai/gpt-oss-20b"
            msg = None
            last_exc: Exception | None = None
            for groq_m, max_tok in ((model_name, 4096), (alt, 3200), (model_name, 2400)):
                try:
                    response = adapter.client.chat.completions.create(  # type: ignore[attr-defined]
                        model=groq_m,
                        messages=[{"role": "user", "content": attempt_prompt}],
                        tools=[{"type": "browser_search"}],
                        max_completion_tokens=max_tok,
                    )
                    msg = response.choices[0].message
                    model_name = groq_m
                    usage = getattr(response, "usage", None)
                    if usage and getattr(usage, "total_tokens", None) is not None:
                        tokens_used = int(usage.total_tokens)
                    break
                except Exception as exc:
                    last_exc = exc
                    err_low = str(exc).lower()
                    if (
                        "429" in err_low
                        or "rate_limit" in err_low
                        or "context_length_exceeded" in err_low
                        or "tool_use_failed" in err_low
                    ):
                        continue
                    raise
            if msg is None:
                assert last_exc is not None
                raise last_exc
            citations = _extract_groq_citations(msg)
            raw_text = msg.content or "{}"
        elif provider_name == "openai":
            response = adapter.client.responses.create(  # type: ignore[attr-defined]
                model=model_name,
                input=attempt_prompt,
                tools=[{"type": "web_search"}],
                include=["web_search_call.action.sources"],
            )
            usage = getattr(response, "usage", None)
            if usage and getattr(usage, "total_tokens", None) is not None:
                tokens_used = int(usage.total_tokens)
            raw_text = getattr(response, "output_text", "") or "{}"
        else:
            config = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
            )
            response = adapter.client.models.generate_content(  # type: ignore[attr-defined]
                model=model_name,
                contents=attempt_prompt,
                config=config,
            )
            u_meta = getattr(response, "usage_metadata", None)
            if u_meta and getattr(u_meta, "total_token_count", None) is not None:
                tokens_used = int(u_meta.total_token_count)
            raw_text = getattr(response, "text", "") or "{}"

        try:
            parsed = _extract_json_object(raw_text)
        except Exception:
            if attempt == 0:
                continue
            raise

        raw_secs_check = parsed.get("sections") if isinstance(parsed.get("sections"), dict) else parsed
        all_raw_items: list[dict] = []
        if isinstance(raw_secs_check, dict):
            for sec in ALL_SECTIONS:
                sb = raw_secs_check.get(sec)
                if isinstance(sb, dict) and isinstance(sb.get("items"), list):
                    if not validate_university_match(
                        req.canonical_name,
                        req.short_name,
                        req.official_domain,
                        sb["items"],
                        sec,
                    ):
                        all_raw_items = []
                        break
                    all_raw_items.extend(sb["items"])
            else:
                break
        if attempt == 0 and not all_raw_items:
            continue
        break

    raw_secs = parsed.get("sections") if isinstance(parsed.get("sections"), dict) else parsed
    expires_at = now + timedelta(hours=settings.ai_cache_ttl_hours)

    out_sections = {}
    for sec in ALL_SECTIONS:
        sec_block = raw_secs.get(sec) if isinstance(raw_secs, dict) else {}
        sec_raw_items = sec_block.get("items", []) if isinstance(sec_block, dict) else []
        items_out = _parse_section_items(
            sec_raw_items, req.official_domain, sec, citations, now, intake=req.intake
        )
        sec_resp = SearchSectionResponse(
            section=sec,
            provider=provider_name,
            model=model_name,
            cached=False,
            items=items_out,
            summary_note=str(sec_block.get("summary_note") or "") if isinstance(sec_block, dict) else "",
        )
        out_sections[sec] = sec_resp

        if not items_out:
            continue
        sec_req = SearchSectionRequest(**req.model_dump(), section=sec)
        ck = build_section_cache_key(sec_req, provider_name, model_name)
        payload_dict = sec_resp.model_dump(mode="json")
        existing_cache = db.scalar(select(AICache).where(AICache.cache_key == ck))
        if existing_cache:
            existing_cache.response_json = payload_dict
            existing_cache.expires_at = expires_at
        else:
            db.add(
                AICache(
                    cache_key=ck,
                    provider=provider_name,
                    response_json=payload_dict,
                    expires_at=expires_at,
                )
            )
    db.commit()
    return SearchAllResponse(
        provider=provider_name,
        model=model_name,
        sections=out_sections,
        tokens_used=tokens_used,
        sources=citations,
    )


def build_simple_pdf(title: str, lines: list[str]) -> bytes:
    """Generate a minimal valid single/multi-page PDF with Helvetica text."""
    def _esc(s: str) -> str:
        safe = s.encode("latin-1", "replace").decode("latin-1")
        return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    wrapped: list[str] = [title, "=" * 60, ""]
    for line in lines:
        s = line.strip()
        while len(s) > 88:
            wrapped.append(s[:88])
            s = s[88:]
        wrapped.append(s)

    pages_lines: list[list[str]] = [wrapped[i : i + 45] for i in range(0, len(wrapped), 45)] or [[]]
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids_refs = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages_lines)))
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_refs}] /Count {len(pages_lines)} >>\nendobj\n".encode(
            "latin-1"
        )
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for idx, p_lines in enumerate(pages_lines):
        page_obj_num = 4 + idx * 2
        content_obj_num = page_obj_num + 1
        stream_cmds = ["BT", "/F1 10 Tf", "40 760 Td", "15 TL"]
        for ln in p_lines:
            stream_cmds.append(f"({_esc(ln)}) Tj T*")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")
        objects.append(
            f"{page_obj_num} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>\nendobj\n".encode(
                "latin-1"
            )
        )
        objects.append(
            f"{content_obj_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(out)
