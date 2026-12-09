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
from app.services.url_verifier import verify_fact_source

SEARCH_SCHEMA_VERSION = "search-v1"

SECTION_INSTRUCTIONS: dict[SearchSectionName, str] = {
    "overview": (
        "Find official program overview: exact program title, degree type, duration, "
        "campus location, and official program/admissions URLs."
    ),
    "eligibility": (
        "Find official eligibility requirements for the student's curriculum and citizenship: "
        "minimum grades/subjects, SAT/ACT policy, and English proficiency (IELTS/TOEFL/DET)."
    ),
    "requirements": (
        "Find application requirements: essays/personal statement, portfolio/audition, "
        "recommendations, transcripts/documents, and application fee."
    ),
    "deadlines": (
        "Find ALL admission start dates, application rounds (EA, ED, RD, Priority, UCAS, etc.), "
        "financial aid deadlines, and scholarship deadlines. Include: (1) dates from the current cycle "
        "even if they recently passed (label academic_year e.g. '2026-2027 (Passed)'), (2) upcoming dates, "
        "and (3) next year's published or expected dates. If a next-cycle date is NOT officially published yet, "
        "set is_estimated=true and set estimate_basis to the last cycle's date and source URL. "
        "Include due_date (YYYY-MM-DD), and ONLY if explicitly stated on the page include due_time (HH:MM) "
        "and IANA source_timezone (e.g. America/Los_Angeles)."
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


def _safe_float(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "")
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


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
        "- You MUST run web_search first and rely ONLY on official pages returned by web_search.\n"
        "- NEVER guess or invent dates, fees, or URLs from memory.\n"
        "- Every non-'Not found' item MUST include the exact source_url from web_search.\n"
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
        '"due_date": "YYYY-MM-DD or null", '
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
            if exp > now:
                data = cached.response_json
                return SearchSectionResponse.model_validate({**data, "cached": True})

    adapter, provider_name, model_name = get_ai_adapter()
    prompt = _build_section_prompt(req)

    citations: list[str] = []
    raw_text = "{}"

    # External scholarships & FX rate may need non-university official domains
    restrict_domain = (
        req.official_domain
        if req.official_domain and req.section not in ("scholarships", "cost")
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
                    max_completion_tokens=1800,
                )
                msg = response.choices[0].message
                model_name = groq_m
                break
            except Exception as exc:
                last_exc = exc
                if "429" in str(exc) or "rate_limit" in str(exc).lower():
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
        due_d_str = raw_item.get("due_date")
        due_t_str = raw_item.get("due_time")
        tz_str = raw_item.get("source_timezone")
        cycle_group: Literal["passed", "current", "next_cycle"] = "next_cycle" if is_est else "current"
        if due_d_str:
            try:
                d_obj = date.fromisoformat(str(due_d_str).replace("\u2011", "-"))
                if not is_est:
                    cycle_group = "passed" if d_obj < now.date() else "current"
                if due_t_str and tz_str:
                    ist_dt, _, _ = compute_deadline_timing(d_obj, str(due_t_str), str(tz_str), now)
            except ValueError:
                ist_dt = None

        items_out.append(
            SearchReportItem(
                label=str(raw_item.get("label") or "Detail"),
                value=val,
                source_url=src_url,
                official_page_to_check=str(raw_item.get("official_page_to_check") or ""),
                academic_year=acad_yr,
                last_checked_at=now,
                verification_status="Verified" if v_status == "Verified" else "Not verified",
                due_date=str(due_d_str).replace("\u2011", "-") if due_d_str else None,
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
            )
        )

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
