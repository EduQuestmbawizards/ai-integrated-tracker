from __future__ import annotations

import hashlib
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Literal, TypeVar

from google.genai import types
from openai.types.responses import WebSearchToolParam
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import AICache
from app.schemas.search_report import (
    ALL_SECTIONS,
    ProgramCheckRequest,
    ProgramCheckResponse,
    SearchAllRequest,
    SearchAllResponse,
    SearchReportItem,
    SearchSectionName,
    SearchSectionRequest,
    SearchSectionResponse,
    SectionStatus,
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
    fetch_page_text_safe,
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
        "LOR count, SOP/essays, resume/CV, portfolio/audition, transcripts, credential evaluation "
        "(WES etc.), and required admission tests (e.g. TMUA/ESAT/SAT) with ALL sittings "
        "(sitting_start, sitting_end, registration_deadline, region_scope)."
    ),
    "deadlines": (
        "Find ALL application deadlines (EA, ED, RD, Priority, UCAS, etc.), admission test "
        "sittings & registration deadlines (return EVERY sitting separately with sitting_start, "
        "sitting_end, registration_deadline, region_scope), financial aid deadlines, scholarship "
        "deadlines, and application opening dates (label as 'Application Opening'). "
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


_T = TypeVar("_T")
DATE_SECTIONS: set[str] = {"deadlines", "scholarships", "financial_aid"}


def _is_retryable_ai_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            status_code = getattr(resp, "status_code", None)
    if status_code in (400, 401, 403, 404, 422):
        return False
    if status_code == 429 or (isinstance(status_code, int) and status_code >= 500):
        return True
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if any(k in name for k in ("timeout", "connection", "ratelimit", "internalserver")):
        return True
    if any(k in msg for k in ("429", "rate_limit", "timed out", "timeout", "502", "503", "504")):
        return True
    return False


def _parse_retry_after_seconds(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if not headers:
        return None
    ra_ms = headers.get("retry-after-ms")
    if ra_ms:
        try:
            return max(0.5, min(60.0, float(ra_ms) / 1000.0))
        except ValueError:
            pass
    ra = headers.get("retry-after")
    if ra:
        try:
            return max(0.5, min(60.0, float(ra)))
        except ValueError:
            pass
    return None


def _call_with_retry(fn: Callable[[], _T], max_retries: int = 3, base_delay: float = 1.5) -> _T:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries or not _is_retryable_ai_error(exc):
                raise
            ra_sec = _parse_retry_after_seconds(exc)
            delay = (
                ra_sec + random.uniform(0.1, 0.6)
                if ra_sec is not None
                else (base_delay * (2**attempt) + random.uniform(0.0, 0.5))
            )
            time.sleep(min(delay, 60.0))
    assert last_exc is not None
    raise last_exc


def _extract_test_name_generic(label: str) -> str | None:
    low = (label or "").lower()
    for name in ("TMUA", "ESAT", "LNAT", "UCAT", "SAT", "ACT", "GRE", "GMAT"):
        if re.search(rf"\b{name.lower()}\b", low):
            return name
    return None


def _enrich_test_provider_details(
    items_out: list[SearchReportItem],
    intake: str,
    now: datetime,
    provider_name: str,
    model_name: str,
    adapter: object,
) -> None:
    """
    For any upcoming test sitting without verified registration/results metadata,
    query the official test provider via web_search and verify the source URL.
    """
    if provider_name != "openai" or not hasattr(adapter, "client"):
        return
    today_iso = now.date().isoformat()
    seen_tests: set[tuple[str, str]] = set()
    for it in items_out:
        if it.region_applicable is False:
            continue
        if it.date_type != "test_date" and not it.sitting_start:
            continue
        sit_d = it.sitting_start or it.due_date
        if not sit_d or sit_d < today_iso:
            continue
        test_name = _extract_test_name_generic(it.label)
        if not test_name:
            continue
        if it.registration_deadline and it.registration_verified and it.results_date:
            continue
        cache_k = (test_name, sit_d)
        if cache_k in seen_tests:
            continue
        seen_tests.add(cache_k)

        window = f"{it.sitting_start} to {it.sitting_end}" if it.sitting_end else sit_d
        prompt = (
            f"Search ONLY the official {test_name} test provider website for the {window} sitting "
            f"(target intake: {intake}). Return ONLY valid JSON with keys: "
            '"registration_deadline" (YYYY-MM-DD or null), '
            '"registration_time" (HH:MM 24h or null), '
            '"registration_timezone" (IANA timezone e.g. Europe/London or null), '
            '"results_date" (YYYY-MM-DD or null), '
            '"scores_auto_sent" (boolean or null: true if provider sends scores automatically), '
            '"scores_required_before_submission" (boolean or null), '
            '"source_url" (official test provider URL), '
            '"evidence" (short exact quote from the official page).'
        )
        try:
            resp = _call_with_retry(
                lambda: adapter.client.responses.create(  # type: ignore[attr-defined]
                    model=model_name,
                    input=prompt,
                    tools=[WebSearchToolParam(type="web_search")],
                    timeout=30.0,
                ),
                max_retries=1,
            )
            raw_txt = getattr(resp, "output_text", "") or "{}"
            data = _extract_json_object(raw_txt)
            src_url = str(data.get("source_url") or "").strip()
            reg_dl = str(data.get("registration_deadline") or "").strip().replace("\u2011", "-")
            if not src_url or not is_official_domain(src_url, ""):
                it.registration_verified = False
                it.registration_lookup_error = (
                    f"Official test provider domain not confirmed ({src_url or 'no URL'})"
                )
                continue
            if not reg_dl:
                it.registration_verified = False
                it.registration_lookup_error = "Registration deadline not found on official test provider"
                continue
            lbl_tag, seen_on_page = verify_deadline_url(
                source_url=src_url,
                date_iso=reg_dl,
                official_domain="",
                university_name=test_name,
                course=test_name,
                degree_level="Undergraduate",
                intake=intake,
                deadline_label=f"{test_name} Registration Deadline",
            )
            if lbl_tag in ("Official", "Official (year inferred)") and seen_on_page:
                it.registration_deadline = reg_dl
                it.registration_time = str(data.get("registration_time") or "").strip() or None
                it.registration_timezone = str(data.get("registration_timezone") or "").strip() or None
                it.registration_source_url = src_url
                it.registration_verified = True
                it.registration_lookup_error = None
                res_d = str(data.get("results_date") or "").strip().replace("\u2011", "-")
                if res_d:
                    it.results_date = res_d
                if data.get("scores_auto_sent") is not None:
                    it.scores_auto_sent = bool(data.get("scores_auto_sent"))
                if data.get("scores_required_before_submission") is not None:
                    it.scores_required_before_submission = bool(data.get("scores_required_before_submission"))
            else:
                it.registration_verified = False
                it.registration_lookup_error = (
                    f"Could not verify {reg_dl} on official provider page {src_url} ({lbl_tag})"
                )
        except Exception as exc:
            it.registration_verified = False
            it.registration_lookup_error = f"Test provider lookup failed: {exc}"


def _compute_section_status(items: list[SearchReportItem]) -> SectionStatus:
    if not items:
        return "NOT_PUBLISHED"
    if all(it.value.strip().lower() == "not found" or it.status == "Not found" for it in items):
        return "NOT_PUBLISHED"
    if any(
        it.value.strip().lower() == "not found"
        or it.status == "Not found"
        or it.verification_status == "Not verified"
        for it in items
    ):
        return "PARTIAL"
    return "DONE"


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
        "STAGED SEARCH ORDER (stop as soon as a field is found from a higher-priority stage):\n"
        "1. Official university admissions site & international admissions subdomains.\n"
        "2. Official university PDF brochures / schedules.\n"
        "3. Same search in the university's local language (e.g. Chinese for Chinese universities, "
        "German for German universities).\n"
        "4. Official application bodies (UCAS, Common App, uni-assist, etc.) and official test providers.\n"
        "5. Trusted third-party education portals (only if stages 1-4 did not publish the field).\n\n"
        "RULES (STRICT ANTI-HALLUCINATION):\n"
        "- You MUST run web_search first using the staged order above.\n"
        "- NEVER guess or invent dates, times, fees, or URLs from memory.\n"
        "- Every non-'Not found' item MUST include exact source_url and short 'evidence' quote.\n"
        "- Zero items ('items': []) is a valid result only if stages 1-5 find nothing.\n"
        "- NEVER put today's access/checked date as official_date or due_date.\n"
        "- For any date item in ANY section (including test registration/test dates in requirements or "
        "eligibility), set 'date_type' to one of: application_deadline, test_registration, test_date, "
        "scholarship_deadline, aid_deadline, term_start. Never set date_type for Duration or Campus.\n"
        "- If no exact time is published, set due_time to null (NEVER invent 23:59).\n"
        "- NEVER guess expected_date; only report published official or previous-cycle dates.\n"
        "- If not found in stages 1-5, set value to 'Not found' and set official_page_to_check.\n"
        "- Keep values brief and always include original currency (e.g. CNY, GBP, USD) for costs.\n"
        "- Return ONLY valid JSON matching:\n"
        '{"summary_note": "brief note", "items": [{'
        '"label": "item name", "value": "exact fact or Not found", '
        '"evidence": "exact quote from source", '
        '"date_type": "application_deadline | test_registration | test_date | '
        'scholarship_deadline | aid_deadline | term_start | null", '
        '"sitting_start": "YYYY-MM-DD or null", "sitting_end": "YYYY-MM-DD or null", '
        '"registration_deadline": "YYYY-MM-DD or null", "region_scope": "region restriction or empty", '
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
            if exp > now and cached.response_json.get("section_status") != "ERROR":
                data = cached.response_json
                return SearchSectionResponse.model_validate({**data, "cached": True})

    adapter, provider_name, model_name = get_ai_adapter()
    result = _fetch_section_uncached(req, adapter, provider_name, model_name, now)

    if result.section_status != "ERROR":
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


def _fetch_section_uncached(
    req: SearchSectionRequest,
    adapter: object,
    provider_name: str,
    model_name: str,
    now: datetime,
) -> SearchSectionResponse:
    intake = req.intake
    prompt = _build_section_prompt(req)
    citations: list[str] = []
    raw_text = "{}"
    tokens_used: int | None = None

    for json_attempt in range(2):
        call_prompt = (
            prompt
            if json_attempt == 0
            else (
                "Your previous response was not valid JSON. Return ONLY valid JSON (escape any "
                'double quotes inside string values with \\").\n\n' + prompt
            )
        )
        citations = []
        raw_text = "{}"
        tokens_used = None

        if provider_name == "openai":
            tool_cfg: WebSearchToolParam = {"type": "web_search"}

            def _run_openai(cp: str = call_prompt):  # type: ignore[no-untyped-def]
                return adapter.client.responses.create(  # type: ignore[attr-defined]
                    model=model_name,
                    input=cp,
                    tools=[tool_cfg],
                    include=["web_search_call.action.sources"],
                    timeout=60.0,
                )

            response = _call_with_retry(_run_openai)
            usage = getattr(response, "usage", None)
            if usage and getattr(usage, "total_tokens", None) is not None:
                tokens_used = int(usage.total_tokens)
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
            for groq_m in (model_name, alt):
                try:

                    def _run_groq(gm: str = groq_m, cp: str = call_prompt):  # type: ignore[no-untyped-def]
                        return adapter.client.chat.completions.create(  # type: ignore[attr-defined]
                            model=gm,
                            messages=[{"role": "user", "content": cp}],
                            tools=[{"type": "browser_search"}],
                            max_completion_tokens=2800,
                            timeout=60.0,
                        )

                    response = _call_with_retry(_run_groq, max_retries=2)
                    msg = response.choices[0].message
                    model_name = groq_m
                    usage = getattr(response, "usage", None)
                    if usage and getattr(usage, "total_tokens", None) is not None:
                        tokens_used = int(usage.total_tokens)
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

            def _run_gemini(cp: str = call_prompt):  # type: ignore[no-untyped-def]
                return adapter.client.models.generate_content(  # type: ignore[attr-defined]
                    model=model_name,
                    contents=cp,
                    config=config,
                )

            response = _call_with_retry(_run_gemini)
            u_meta = getattr(response, "usage_metadata", None)
            if u_meta and getattr(u_meta, "total_token_count", None) is not None:
                tokens_used = int(u_meta.total_token_count)
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                g_meta = getattr(candidates[0], "grounding_metadata", None)
                if g_meta and getattr(g_meta, "grounding_chunks", None):
                    for chunk in g_meta.grounding_chunks:
                        web = getattr(chunk, "web", None)
                        if web and web.uri:
                            citations.append(web.uri)
            raw_text = getattr(response, "text", "") or "{}"

        try:
            parsed = _extract_json_object(raw_text)
            break
        except Exception:
            if json_attempt == 0:
                continue
            raise
    items_out = _parse_section_items(
        parsed.get("items", []),
        req.official_domain,
        req.section,
        citations,
        now,
        intake=intake,
        canonical_name=req.canonical_name,
        course=req.course,
        degree_level=req.degree_level,
        citizenship=req.citizenship,
    )
    if req.section == "deadlines":
        _enrich_test_provider_details(
            items_out,
            intake=intake,
            now=now,
            provider_name=provider_name,
            model_name=model_name,
            adapter=adapter,
        )
    if (
        provider_name == "openai"
        and hasattr(adapter, "client")
        and req.section in ("deadlines", "requirements", "cost", "scholarships", "eligibility")
        and len(items_out) > 0
        and _compute_section_status(items_out) == "NOT_PUBLISHED"
    ):
        # Targeted Stage 2-5 follow-up (local language + official PDFs + third-party fallback)
        followup_prompt = (
            f"Previous search returned no published {req.section} for {req.canonical_name} "
            f"({req.country}), {req.course}, {req.degree_level}, {req.intake}.\n"
            f"Run targeted web_search queries now:\n"
            f"1) Search {req.canonical_name}'s international admissions subdomains & official PDFs.\n"
            f"2) Search in {req.country}'s local language for {req.canonical_name} international "
            f"{req.degree_level} {req.section} {req.intake}.\n"
            f"3) If still missing, check trusted third-party portals.\n"
            + _build_section_prompt(req).split("Return ONLY valid JSON matching:", 1)[-1]
        )
        try:
            fu_resp = _call_with_retry(
                lambda: adapter.client.responses.create(  # type: ignore[attr-defined]
                    model=model_name,
                    input="Return ONLY valid JSON matching:" + followup_prompt,
                    tools=[{"type": "web_search"}],
                    include=["web_search_call.action.sources"],
                    timeout=60.0,
                ),
                max_retries=1,
            )
            fu_usage = getattr(fu_resp, "usage", None)
            if fu_usage and getattr(fu_usage, "total_tokens", None) is not None:
                tokens_used = (tokens_used or 0) + int(fu_usage.total_tokens)
            fu_parsed = _extract_json_object(getattr(fu_resp, "output_text", "") or "{}")
            fu_items = _parse_section_items(
                fu_parsed.get("items", []),
                req.official_domain,
                req.section,
                citations,
                now,
                intake=intake,
                canonical_name=req.canonical_name,
                course=req.course,
                degree_level=req.degree_level,
                citizenship=req.citizenship,
            )
            if fu_items and _compute_section_status(fu_items) != "NOT_PUBLISHED":
                items_out = fu_items
        except Exception:
            pass
    sec_status = _compute_section_status(items_out)
    return SearchSectionResponse(
        section=req.section,
        provider=provider_name,
        model=model_name,
        cached=False,
        section_status=sec_status,
        items=items_out,
        summary_note=str(parsed.get("summary_note") or ""),
        tokens_used=tokens_used,
        sources=citations,
    )


VALID_DATE_TYPES = {
    "application_deadline",
    "test_registration",
    "test_date",
    "scholarship_deadline",
    "aid_deadline",
    "term_start",
}


def _evaluate_region_applicable(region_scope: str, label: str, citizenship: str) -> bool | None:
    scope_low = f"{region_scope} {label}".lower()
    cit_low = (citizenship or "").strip().lower()
    if any(k in scope_low for k in ("all regions", "worldwide", "global", "international")):
        return True
    if cit_low and cit_low in scope_low:
        return True
    restricted_markers = ("china", "hong kong", "macau", "uk only", "us only", "domestic only")
    if any(m in scope_low for m in restricted_markers):
        if cit_low and cit_low in scope_low:
            return True
        return False
    return None if not region_scope.strip() else None


def _parse_section_items(
    raw_items: list[dict],
    req_domain: str,
    sec_name: SearchSectionName,
    citations: list[str],
    now: datetime,
    intake: str = "Fall 2027",
    canonical_name: str = "",
    course: str = "",
    degree_level: str = "",
    citizenship: str = "",
) -> list[SearchReportItem]:
    items_out: list[SearchReportItem] = []
    for raw_item in raw_items:
        src_url = str(raw_item.get("source_url") or "")
        raw_val = raw_item.get("value")
        val = "Not found" if raw_val is None else str(raw_val)
        is_missing_val = not val.strip() or val.strip().lower() in ("not found", "null", "none", "n/a")
        if is_missing_val:
            val = "Not found"
        evidence_txt = str(raw_item.get("evidence") or "")
        lbl_txt = str(raw_item.get("label") or "Detail")
        lbl_low = lbl_txt.lower()
        acad_yr = str(raw_item.get("academic_year") or "")

        raw_dt = str(raw_item.get("date_type") or "").strip().lower()
        parsed_date_type = raw_dt if (raw_dt in VALID_DATE_TYPES and not is_missing_val) else None
        is_non_date_section = sec_name in ("overview", "cost")
        is_non_date_label = any(
            k in lbl_low
            for k in (
                "duration",
                "campus",
                "location",
                "overview",
                "admissions url",
                "official url",
                "program page",
                "website",
                "portal",
                "program title",
                "degree type",
                "sop",
                "essay",
                "personal statement",
                "statement of purpose",
                "recommendation",
                "lor",
                "transcript",
                "resume",
                "cv",
                "tuition",
                "accommodation",
                "housing",
                "food",
                "insurance",
                "books",
                "travel",
                "fee waiver",
                "credential",
                "backlog",
                "gap",
            )
        )
        is_non_date_fact = is_missing_val or is_non_date_section or is_non_date_label
        if is_non_date_fact:
            parsed_date_type = None
        is_date_fact = (not is_non_date_fact) and (
            parsed_date_type is not None or sec_name in ("deadlines", "scholarships")
        )
        is_test_fact = (not is_non_date_section) and (
            parsed_date_type in ("test_date", "test_registration")
            or any(
                k in lbl_low
                for k in ("tmua", "esat", "lnat", "ucat", "sat", "act", "gre", "gmat", "test", "sitting")
            )
        )
        s_start = (
            str(raw_item.get("sitting_start") or "").strip().replace("\u2011", "-") or None
            if is_test_fact
            else None
        )
        s_end = (
            str(raw_item.get("sitting_end") or "").strip().replace("\u2011", "-") or None if is_test_fact else None
        )
        reg_dl = (
            str(raw_item.get("registration_deadline") or "").strip().replace("\u2011", "-") or None
            if is_test_fact
            else None
        )
        reg_scope = str(raw_item.get("region_scope") or "").strip() if is_test_fact else ""
        reg_app = (
            _evaluate_region_applicable(reg_scope, lbl_txt, citizenship)
            if (is_test_fact and (parsed_date_type in ("test_date", "test_registration") or s_start or reg_scope))
            else None
        )
        if is_missing_val:
            s_start = None
            s_end = None
            reg_dl = None
            reg_scope = ""
            reg_app = None

        is_est = bool(raw_item.get("is_estimated", False)) or (
            "expected" in acad_yr.lower() or "estimated" in acad_yr.lower()
        )
        est_basis = str(raw_item.get("estimate_basis") or "")

        on_official_domain = is_official_domain(src_url, req_domain)
        if sec_name == "scholarships" and on_official_domain and src_url and not is_missing_val:
            inv_pat = re.compile(
                r"\b(by invitation|invitation[- ]only|selected by invitation|awarded by invitation|nominated)\b",
                re.IGNORECASE,
            )
            if not inv_pat.search(f"{val} {evidence_txt}"):
                try:
                    page_txt = fetch_page_text_safe(src_url, timeout_seconds=8.0)
                    generic_words = {
                        "scholarship",
                        "scholarships",
                        "award",
                        "awards",
                        "bursary",
                        "fellowship",
                        "grant",
                        "fund",
                        "undergraduate",
                        "postgraduate",
                        "merit",
                        "studentship",
                        "the",
                        "and",
                        "for",
                    }
                    sig_tokens = [
                        w
                        for w in re.findall(r"[a-z0-9]+", lbl_txt.lower())
                        if len(w) >= 4 and w not in generic_words
                    ]
                    for sent in re.split(r"(?<=[.!?])\s+|\n+", page_txt):
                        s_clean = sent.strip()
                        s_low = s_clean.lower()
                        if not s_clean or "open day" in s_low:
                            continue
                        if not inv_pat.search(s_clean):
                            continue
                        if lbl_txt.lower() in s_low or (sig_tokens and any(tok in s_low for tok in sig_tokens)):
                            evidence_txt = f"{evidence_txt} {s_clean}".strip() if evidence_txt else s_clean
                            break
                except Exception:
                    pass
        if not on_official_domain or is_est or val.strip().lower() == "not found" or not src_url:
            v_status = "Not verified"
        else:
            v_status = verify_fact_source(
                source_url=src_url,
                proposed_value=val,
                official_domain=req_domain,
                provider_citations=citations,
            )

        ist_dt: str | None = None
        off_d_raw = raw_item.get("official_date") if is_date_fact else None
        exp_d_raw = raw_item.get("expected_date") if is_date_fact else None
        due_d_str = (raw_item.get("due_date") or off_d_raw or exp_d_raw) if is_date_fact else None
        # Scholarship dates need evidence that the date belongs to that scholarship
        if due_d_str and (sec_name == "scholarships" or parsed_date_type == "scholarship_deadline"):
            ev_low = evidence_txt.lower()
            sch_cues = (
                "scholarship",
                "award",
                "bursary",
                "fellowship",
                "merit",
                "funding",
                "grant",
                "studentship",
            )
            has_sch_cue = any(k in ev_low for k in sch_cues)
            has_gen_dl_cue = any(
                k in ev_low
                for k in ("ucas", "equal consideration", "application deadline", "common app", "regular decision")
            )
            on_sch_url = any(k in src_url.lower() for k in ("scholarship", "bursar", "funding", "award"))
            if (
                not evidence_txt.strip()
                or (has_gen_dl_cue and not has_sch_cue)
                or (not on_sch_url and not has_sch_cue)
            ):
                due_d_str = None
                off_d_raw = None
                exp_d_raw = None
                parsed_date_type = None
                is_date_fact = False
        due_t_raw = raw_item.get("due_time") if is_date_fact else None
        due_t_str: str | None = str(due_t_raw).strip() if due_t_raw else None
        # Never accept invented 23:59 when not supported by value or evidence
        if due_t_str in ("23:59", "23:59:00"):
            ev_low = f"{val} {evidence_txt}".lower()
            if not any(tok in ev_low for tok in ("23:59", "11:59", "midnight")):
                due_t_str = None
        tz_raw = raw_item.get("source_timezone") if is_date_fact else None
        tz_str: str | None = str(tz_raw).strip() if tz_raw else None

        # 5-tier date fallback: Verified -> Official, not verified -> Unverified -> Estimated -> Not announced
        if is_missing_val:
            source_tag = "Not announced"
        elif not on_official_domain:
            if not src_url:
                # Never invent a date without a source
                due_d_str = None
                off_d_raw = None
                exp_d_raw = None
                due_t_str = None
                tz_str = None
                source_tag = "Not announced"
            else:
                from urllib.parse import urlparse

                site_host = (urlparse(src_url).hostname or "").lower().lstrip("www.") or "third-party"
                source_tag = f"Unverified ({site_host})"
                v_status = "Not verified"
        elif is_date_fact and due_d_str:
            norm_check_d = str(due_d_str).replace("\u2011", "-")
            lbl_tag, seen_on_page = verify_deadline_url(
                source_url=src_url,
                date_iso=norm_check_d,
                official_domain=req_domain,
                university_name=canonical_name or req_domain or "",
                course=course,
                degree_level=degree_level,
                intake=intake,
                deadline_label=lbl_txt,
                is_estimated=is_est,
            )
            if lbl_tag in ("Official", "Official (year inferred)") and seen_on_page and not is_est:
                source_tag = "Verified" if lbl_tag == "Official" else lbl_tag
                v_status = "Verified"
            elif is_est:
                source_tag = "Estimated"
                v_status = "Not verified"
            else:
                source_tag = "Official, not verified"
                v_status = "Not verified"
        elif is_est:
            source_tag = "Estimated"
        else:
            source_tag = "Official, not verified" if v_status != "Verified" else "Verified"

        norm_due = str(due_d_str).replace("\u2011", "-") if due_d_str else None
        norm_off = str(off_d_raw).replace("\u2011", "-") if off_d_raw else None
        norm_exp = str(exp_d_raw).replace("\u2011", "-") if exp_d_raw else None

        # Expected dates are computed in code ONLY from a previous-cycle date; reject model guesses
        if is_est:
            norm_off = None
            if norm_due:
                try:
                    d_prev_check = date.fromisoformat(norm_due)
                    prev_cycle_y = derive_deadline_year_for_month(intake, d_prev_check.month, "previous")
                    if d_prev_check.year <= prev_cycle_y:
                        rolled_d = _next_future_cycle_date(d_prev_check, now.date())
                        norm_due = rolled_d.isoformat()
                        norm_exp = norm_due
                        if not est_basis:
                            est_basis = (
                                f"Expected (previous cycle {d_prev_check.isoformat()} + 1 year, weekday-adjusted)"
                            )
                    else:
                        # Model guessed a future expected date without a previous-cycle date -> discard
                        norm_due = None
                        norm_exp = None
                except ValueError:
                    norm_due = None
                    norm_exp = None
            else:
                norm_exp = None
        elif norm_due:
            if not norm_off:
                norm_off = norm_due
            norm_exp = None

        cycle_group: Literal["passed", "current", "next_cycle"] = "next_cycle" if is_est else "current"
        if not is_missing_val and norm_due:
            try:
                d_obj = date.fromisoformat(norm_due)
                prev_cycle_y = derive_deadline_year_for_month(intake, d_obj.month, "previous")
                if not is_est:
                    if s_end:
                        try:
                            if date.fromisoformat(s_end) < now.date():
                                cycle_group = "passed"
                        except ValueError:
                            pass
                    elif d_obj < now.date() and parsed_date_type in ("test_date", "test_registration"):
                        cycle_group = "passed"
                    elif d_obj.year <= prev_cycle_y:
                        cycle_group = "passed"
                    else:
                        cycle_group = "current"
                if due_t_str and tz_str:
                    ist_dt, _, _ = compute_deadline_timing(d_obj, due_t_str, tz_str, now)
            except ValueError:
                ist_dt = None

        if val.strip().lower() == "not found" or (is_est and not norm_due):
            item_status: Literal["Official", "Expected", "Unofficial", "Not found"] = "Not found"
            if is_est and not norm_due:
                val = "Not found"
        elif not on_official_domain:
            item_status = "Unofficial"
        elif is_est:
            item_status = "Expected"
        else:
            item_status = "Official"

        item_cycle: Literal["previous", "target"] = "previous" if cycle_group == "passed" else "target"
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
                    due_time=due_t_str,
                    source_timezone=tz_str,
                    is_opening_date=_is_opening_label(lbl_txt),
                    source_url=src_url,
                    source_tag=source_tag,
                    today=now.date(),
                )
            except ValueError:
                cd_obj = None

        items_out.append(
            SearchReportItem(
                label=lbl_txt,
                value=val,
                status=item_status,
                source_url=src_url,
                source_title=str(raw_item.get("source_title") or ""),
                official_page_to_check=str(raw_item.get("official_page_to_check") or ""),
                academic_year=acad_yr,
                last_checked_at=now,
                verification_status="Verified" if v_status == "Verified" else "Not verified",
                evidence=evidence_txt,
                cycle=item_cycle,
                confidence=raw_conf,
                date_type=parsed_date_type,  # type: ignore[arg-type]
                due_date=norm_due,
                official_date=norm_off,
                expected_date=norm_exp,
                sitting_start=s_start,
                sitting_end=s_end,
                registration_deadline=reg_dl,
                registration_time=str(raw_item.get("registration_time") or "").strip() or None,
                registration_timezone=str(raw_item.get("registration_timezone") or "").strip() or None,
                registration_source_url=str(raw_item.get("registration_source_url") or "").strip() or None,
                registration_verified=(
                    bool(raw_item.get("registration_verified"))
                    if raw_item.get("registration_verified") is not None
                    else None
                ),
                results_date=str(raw_item.get("results_date") or "").strip().replace("\u2011", "-") or None,
                scores_auto_sent=(
                    bool(raw_item.get("scores_auto_sent"))
                    if raw_item.get("scores_auto_sent") is not None
                    else None
                ),
                scores_required_before_submission=(
                    bool(raw_item.get("scores_required_before_submission"))
                    if raw_item.get("scores_required_before_submission") is not None
                    else None
                ),
                region_scope=reg_scope,
                region_applicable=reg_app,
                source_tag=source_tag,
                due_time=due_t_str,
                source_timezone=tz_str,
                ist_datetime=ist_dt,
                is_estimated=is_est,
                estimate_basis=est_basis,
                cycle_group=cycle_group,
                currency=str(raw_item["currency"]) if raw_item.get("currency") is not None else None,
                amount_original=_safe_float(raw_item.get("amount_original")),
                amount_inr=_safe_float(raw_item.get("amount_inr")),
                exchange_rate_info=(
                    str(raw_item["exchange_rate_info"]) if raw_item.get("exchange_rate_info") is not None else None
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
            if (
                it.cycle_group == "passed"
                and it.status == "Official"
                and it.due_date
                and it.label.strip().lower() not in future_labels
            ):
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


def check_program_exists(req: ProgramCheckRequest) -> ProgramCheckResponse:
    """
    Verify whether the requested course + degree is offered at canonical_name for intake.
    Returns one of: offered | not_offered | could_not_verify.
    Search errors or timeouts ALWAYS return could_not_verify (never not_offered).
    """
    adapter, provider_name, model_name = get_ai_adapter()
    prompt = (
        f"Verify using live web search whether {req.canonical_name} "
        f"(official domain: {req.official_domain or 'unknown'}, country: {req.country}) "
        f"offers the program '{req.course}' at the '{req.degree_level}' degree level "
        f"for '{req.intake}'.\n"
        "RULES:\n"
        "- Prefer official university course catalog pages.\n"
        "- If the university DOES offer this exact program/degree, return status='offered'.\n"
        "- If official pages clearly show the university does NOT offer this degree/program "
        "(e.g. a university only offers BSc Economics/Finance/Data Science and not BBA), "
        "return status='not_offered' and list up to 5 real closest_programs.\n"
        "- If web search is inconclusive or you cannot confirm either way, return status='could_not_verify'.\n"
        "Return ONLY valid JSON:\n"
        '{"status": "offered | not_offered | could_not_verify", '
        '"canonical_program": "exact official program title or empty", '
        '"closest_programs": ["..."], "source_url": "https://...", '
        '"evidence": "short quote/fact from official source", "reason": "brief explanation"}'
    )
    tokens_used: int | None = None
    raw_text = "{}"
    try:
        if provider_name == "openai":
            response = _call_with_retry(
                lambda: adapter.client.responses.create(  # type: ignore[attr-defined]
                    model=model_name,
                    input=prompt,
                    tools=[{"type": "web_search"}],
                    include=["web_search_call.action.sources"],
                    timeout=30.0,
                )
            )
            usage = getattr(response, "usage", None)
            if usage and getattr(usage, "total_tokens", None) is not None:
                tokens_used = int(usage.total_tokens)
            raw_text = getattr(response, "output_text", "") or "{}"
        elif provider_name == "groq":
            response = _call_with_retry(
                lambda: adapter.client.chat.completions.create(  # type: ignore[attr-defined]
                    model=model_name,
                    messages=[{"role": "user", "content": prompt}],
                    tools=[{"type": "browser_search"}],
                    max_completion_tokens=900,
                    timeout=30.0,
                ),
                max_retries=2,
            )
            usage = getattr(response, "usage", None)
            if usage and getattr(usage, "total_tokens", None) is not None:
                tokens_used = int(usage.total_tokens)
            raw_text = response.choices[0].message.content or "{}"
        else:
            config = types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
            )
            response = _call_with_retry(
                lambda: adapter.client.models.generate_content(  # type: ignore[attr-defined]
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
            )
            raw_text = getattr(response, "text", "") or "{}"

        parsed = _extract_json_object(raw_text)
        st = str(parsed.get("status") or "could_not_verify").strip().lower()
        if st not in ("offered", "not_offered", "could_not_verify"):
            st = "could_not_verify"
        closest = [str(p).strip() for p in (parsed.get("closest_programs") or []) if str(p).strip()][:5]
        return ProgramCheckResponse(
            status=st,  # type: ignore[arg-type]
            canonical_program=str(parsed.get("canonical_program") or ""),
            closest_programs=closest,
            source_url=str(parsed.get("source_url") or ""),
            evidence=str(parsed.get("evidence") or ""),
            reason=str(parsed.get("reason") or ""),
            provider=provider_name,
            model=model_name,
            tokens_used=tokens_used,
        )
    except Exception as exc:
        # Search failure or timeout must NEVER return not_offered
        return ProgramCheckResponse(
            status="could_not_verify",
            reason=f"Program check unavailable ({type(exc).__name__}): {str(exc)[:200]}",
            provider=provider_name,
            model=model_name,
            tokens_used=tokens_used,
        )


def run_search_all_sections(req: SearchAllRequest, db: Session) -> SearchAllResponse:
    """Run all 8 sections independently (max 3 in parallel), caching only non-error sections."""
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
    to_fetch: list[SearchSectionRequest] = []

    for sec in ALL_SECTIONS:
        sec_req = SearchSectionRequest(**req.model_dump(), section=sec)
        if not req.refresh:
            ck = build_section_cache_key(sec_req, provider_name, model_name)
            cached = db.scalar(select(AICache).where(AICache.cache_key == ck))
            if cached:
                exp = cached.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp > now and cached.response_json.get("section_status") != "ERROR":
                    out_sections[sec] = SearchSectionResponse.model_validate(
                        {**cached.response_json, "cached": True}
                    )
                    continue
        to_fetch.append(sec_req)

    total_tokens = 0
    has_tokens = False
    all_sources: list[str] = []

    if to_fetch:
        # Release any idle read transaction before long-running AI HTTP calls
        db.rollback()
        adapter, provider_name, model_name = get_ai_adapter()

        def _worker(sr: SearchSectionRequest) -> SearchSectionResponse:
            try:
                return _fetch_section_uncached(sr, adapter, provider_name, model_name, now)
            except Exception as exc:
                return SearchSectionResponse(
                    section=sr.section,
                    provider=provider_name,
                    model=model_name,
                    cached=False,
                    section_status="ERROR",
                    error_reason=f"{type(exc).__name__}: {str(exc)[:300]}",
                    items=[],
                    summary_note="Section search failed.",
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            fetched_list = list(pool.map(_worker, to_fetch))

        expires_at = now + timedelta(hours=settings.ai_cache_ttl_hours)
        for sec_resp in fetched_list:
            out_sections[sec_resp.section] = sec_resp
            if sec_resp.tokens_used is not None:
                total_tokens += sec_resp.tokens_used
                has_tokens = True
            for s_url in sec_resp.sources:
                if s_url and s_url not in all_sources:
                    all_sources.append(s_url)

            # Never cache ERROR results and never overwrite an existing good cache on failed refresh
            if sec_resp.section_status == "ERROR":
                continue

            sec_req = SearchSectionRequest(**req.model_dump(), section=sec_resp.section)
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

    ordered_sections = {sec: out_sections[sec] for sec in ALL_SECTIONS if sec in out_sections}
    return SearchAllResponse(
        provider=provider_name,
        model=model_name,
        sections=ordered_sections,
        tokens_used=(total_tokens if has_tokens else None),
        sources=all_sources,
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
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_refs}] /Count {len(pages_lines)} >>\nendobj\n".encode("latin-1")
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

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
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)
