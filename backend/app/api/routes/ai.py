from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Permission, require_student_permission
from app.core.config import get_settings
from app.core.security import ai_rate_limiter
from app.db.session import get_db
from app.models.models import (
    AICache,
    AIResearchFact,
    AIResearchRun,
    College,
    StudentProfile,
    User,
)
from app.schemas.ai import (
    AIResearchFactResponse,
    AIResearchRunResponse,
    AIResearchStructuredOutput,
    ApproveFactsRequest,
    ResearchRequest,
    ResolveUniversityRequest,
    ResolveUniversityResponse,
)
from app.schemas.search_report import (
    AddToTrackerRequest,
    AddToTrackerResponse,
    ProgramCheckRequest,
    ProgramCheckResponse,
    SearchAllRequest,
    SearchAllResponse,
    SearchSectionRequest,
    SearchSectionResponse,
)
from app.services.ai_provider import build_research_cache_key, get_ai_adapter
from app.services.search_report_service import (
    build_simple_pdf,
    check_program_exists,
    run_search_all_sections,
    run_search_section,
)
from app.services.university_resolver import (
    is_exact_university_match,
    resolve_university_candidates,
)
from app.services.url_verifier import verify_fact_source

router = APIRouter(prefix="/api/students/{student_id}/ai", tags=["ai"])


@router.post("/resolve-university", response_model=ResolveUniversityResponse)
def resolve_university(
    payload: ResolveUniversityRequest,
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> ResolveUniversityResponse:
    _, current_user, _ = ctx
    candidates = resolve_university_candidates(payload.query, payload.country_hint)

    if not candidates:
        settings = get_settings()
        allowed, retry_after = ai_rate_limiter.check_and_record(
            f"ai_resolve:{current_user.id}",
            max_attempts=settings.ai_rate_limit_per_hour,
            window_seconds=3600,
        )
        if not allowed:
            mins, secs = divmod(retry_after, 60)
            wait_txt = f"{mins}m {secs}s" if mins else f"{secs}s"
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"AI rate limit reached. Retry in {wait_txt}.",
                headers={"Retry-After": str(retry_after)},
            )
        try:
            adapter, _, _ = get_ai_adapter()
            candidates = adapter.resolve_unknown_university(payload.query, payload.country_hint)
        except ValueError:
            candidates = []
        except Exception as exc:
            msg = str(exc)
            if (
                "429" in msg
                or "RESOURCE_EXHAUSTED" in msg
                or "insufficient_quota" in msg
                or "rate_limit" in msg.lower()
            ):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=_format_ai_error(exc),
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=_format_ai_error(exc),
            ) from exc

    exact = is_exact_university_match(payload.query, candidates)
    return ResolveUniversityResponse(
        query=payload.query,
        requires_confirmation=True,
        exact_match=exact,
        candidates=candidates,
    )


@router.post("/research", response_model=AIResearchRunResponse, status_code=status.HTTP_201_CREATED)
def run_research(
    payload: ResearchRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.RUN_AI)),
) -> AIResearchRunResponse:
    student, current_user, _ = ctx
    settings = get_settings()

    college = db.get(College, payload.college_id)
    if not college or college.student_id != student.id:
        raise HTTPException(status_code=404, detail="College not found")

    allowed, retry_after = ai_rate_limiter.check_and_record(
        f"ai:{current_user.id}",
        max_attempts=settings.ai_rate_limit_per_hour,
        window_seconds=3600,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI rate limit exceeded. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    provider_name = settings.ai_provider.strip().lower()
    model_name = settings.gemini_model if provider_name == "gemini" else settings.openai_model
    program = payload.program or college.program or student.target_course
    intake = payload.intake or student.intake

    cache_key = build_research_cache_key(
        provider=provider_name,
        model=model_name,
        college_name=college.canonical_name,
        program=program,
        degree_level=payload.degree_level,
        intake=intake,
        applicant_type=payload.applicant_type,
    )

    now = datetime.now(timezone.utc)
    cached_hit = False
    citations: list[str] = []
    structured: AIResearchStructuredOutput | None = None
    raw_payload: dict = {}

    if not payload.refresh:
        cache_entry = db.scalar(select(AICache).where(AICache.cache_key == cache_key))
        if cache_entry:
            exp = cache_entry.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp > now:
                cached_hit = True
                raw_payload = cache_entry.response_json
                citations = raw_payload.get("citations", [])
                structured = AIResearchStructuredOutput.model_validate(
                    raw_payload.get("structured", {"facts": []})
                )

    if structured is None:
        try:
            adapter, provider_name, model_name = get_ai_adapter()
            result = adapter.research_college(
                college_name=college.canonical_name,
                official_domain=college.official_domain,
                program=program,
                degree_level=payload.degree_level,
                intake=intake,
                applicant_type=payload.applicant_type,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"AI provider request failed: {exc}") from exc

        structured = result.structured
        citations = result.citations
        raw_payload = {
            "structured": structured.model_dump(),
            "citations": citations,
            "raw_text": result.raw_text,
        }

        expires_at = now + timedelta(hours=settings.ai_cache_ttl_hours)
        existing_cache = db.scalar(select(AICache).where(AICache.cache_key == cache_key))
        if existing_cache:
            existing_cache.response_json = raw_payload
            existing_cache.expires_at = expires_at
        else:
            db.add(
                AICache(
                    cache_key=cache_key,
                    provider=provider_name,
                    response_json=raw_payload,
                    expires_at=expires_at,
                )
            )

    run = AIResearchRun(
        student_id=student.id,
        college_id=college.id,
        provider=provider_name,
        model=model_name,
        query_payload=payload.model_dump(),
        raw_response=raw_payload,
        status="PendingApproval",
        created_by_user_id=current_user.id,
    )
    db.add(run)
    db.flush()

    facts_out: list[AIResearchFact] = []
    for f in structured.facts:
        v_status = verify_fact_source(
            source_url=f.source_url,
            proposed_value=f.proposed_value,
            official_domain=college.official_domain,
            provider_citations=citations,
        )
        fact_row = AIResearchFact(
            run_id=run.id,
            college_id=college.id,
            category=f.category,
            field_key=f.field_key,
            proposed_value=f.proposed_value,
            source_url=f.source_url,
            last_checked_at=now,
            verification_status=v_status,
            approval_status="Pending",
        )
        db.add(fact_row)
        facts_out.append(fact_row)

    db.commit()
    db.refresh(run)
    for fr in facts_out:
        db.refresh(fr)

    return AIResearchRunResponse(
        id=run.id,
        student_id=run.student_id,
        college_id=run.college_id,
        provider=run.provider,
        model=run.model,
        status=run.status,
        created_at=run.created_at,
        cached=cached_hit,
        facts=[AIResearchFactResponse.model_validate(fr) for fr in facts_out],
    )


@router.get("/runs", response_model=list[AIResearchRunResponse])
def list_research_runs(
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[AIResearchRunResponse]:
    student, _, _ = ctx
    runs = db.scalars(
        select(AIResearchRun)
        .where(AIResearchRun.student_id == student.id)
        .order_by(AIResearchRun.created_at.desc())
    ).all()
    return [
        AIResearchRunResponse(
            id=r.id,
            student_id=r.student_id,
            college_id=r.college_id,
            provider=r.provider,
            model=r.model,
            status=r.status,
            created_at=r.created_at,
            cached=False,
            facts=[AIResearchFactResponse.model_validate(f) for f in r.facts],
        )
        for r in runs
    ]


@router.post("/runs/{run_id}/approve", response_model=AIResearchRunResponse)
def approve_research_facts(
    run_id: str,
    payload: ApproveFactsRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.APPROVE_AI)),
) -> AIResearchRunResponse:
    student, _, _ = ctx
    run = db.get(AIResearchRun, run_id)
    if not run or run.student_id != student.id:
        raise HTTPException(status_code=404, detail="Research run not found")

    college = db.get(College, run.college_id) if run.college_id else None
    now = datetime.now(timezone.utc)
    approved_set = set(payload.approved_fact_ids)
    rejected_set = set(payload.rejected_fact_ids)

    for fact in run.facts:
        if fact.id in approved_set:
            fact.approval_status = "Approved"
            fact.applied_at = now
            if college:
                if fact.category == "credit_policy":
                    college.credit_policy = fact.proposed_value
                elif fact.category == "fees":
                    # Append verified fee note without guessing numeric overwrite unless numeric
                    try:
                        cleaned = fact.proposed_value.replace(",", "").replace("$", "").strip()
                        college.cost = float(cleaned)
                    except ValueError:
                        college.notes = f"{college.notes}\n[Fees] {fact.proposed_value}".strip()
                else:
                    line = f"[{fact.category}:{fact.field_key}] {fact.proposed_value} ({fact.verification_status})"
                    if line not in college.notes:
                        college.notes = f"{college.notes}\n{line}".strip()
        elif fact.id in rejected_set:
            fact.approval_status = "Rejected"

    statuses = {f.approval_status for f in run.facts}
    if statuses == {"Approved"}:
        run.status = "Approved"
    elif statuses == {"Rejected"}:
        run.status = "Rejected"
    elif "Approved" in statuses or "Rejected" in statuses:
        run.status = "Partial"

    db.commit()
    db.refresh(run)
    return AIResearchRunResponse(
        id=run.id,
        student_id=run.student_id,
        college_id=run.college_id,
        provider=run.provider,
        model=run.model,
        status=run.status,
        created_at=run.created_at,
        cached=False,
        facts=[AIResearchFactResponse.model_validate(f) for f in run.facts],
    )


def _format_ai_error(exc: Exception) -> str:
    raw = str(exc)
    m = re.search(
        r"try again in\s+([0-9]+m\s*[0-9]+(?:\.[0-9]+)?s|[0-9]+(?:\.[0-9]+)?[ms])",
        raw,
        flags=re.IGNORECASE,
    )
    if m:
        wait_str = m.group(1).strip()
        return f"AI rate limit reached. Retry in {wait_str}."
    if "429" in raw or "rate_limit" in raw.lower():
        return "AI rate limit reached. Please retry in ~1 minute."
    if "context_length_exceeded" in raw.lower():
        return "AI search response was too large. Please retry in 5 seconds or use Retry Section."
    return "AI search failed. Please retry in a few seconds."


@router.post("/check-program", response_model=ProgramCheckResponse)
def check_program(
    payload: ProgramCheckRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.RUN_AI)),
) -> ProgramCheckResponse:
    student, current_user, _ = ctx
    res = check_program_exists(payload)
    db.add(
        AIResearchRun(
            student_id=student.id,
            provider=res.provider or get_settings().ai_provider,
            model=res.model or get_settings().openai_model,
            query_payload={
                "canonical_name": payload.canonical_name,
                "course": payload.course,
                "section": "check_program",
            },
            raw_response={
                "status": res.status,
                "error_reason": res.reason if res.status == "could_not_verify" else "",
            },
            status="Completed" if res.status != "could_not_verify" else "Partial",
            tokens_used=res.tokens_used,
            sources=[res.source_url] if res.source_url else [],
            created_by_user_id=current_user.id,
        )
    )
    db.commit()
    return res


@router.post("/search-report/section", response_model=SearchSectionResponse)
def search_report_section(
    payload: SearchSectionRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.RUN_AI)),
) -> SearchSectionResponse:
    student, current_user, _ = ctx
    settings = get_settings()
    allowed, retry_after = ai_rate_limiter.check_and_record(
        f"ai:{current_user.id}",
        max_attempts=settings.ai_rate_limit_per_hour * 8,
        window_seconds=3600,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"AI rate limit reached. Retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        res = run_search_section(payload, db)
    except ValueError as exc:
        db.add(
            AIResearchRun(
                student_id=student.id,
                provider=settings.ai_provider,
                model=settings.openai_model,
                query_payload={"canonical_name": payload.canonical_name, "section": payload.section},
                raw_response={"error_reason": str(exc)[:300]},
                status="Error",
                sources=[],
                created_by_user_id=current_user.id,
            )
        )
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        err_msg = _format_ai_error(exc)
        db.add(
            AIResearchRun(
                student_id=student.id,
                provider=settings.ai_provider,
                model=settings.openai_model,
                query_payload={"canonical_name": payload.canonical_name, "section": payload.section},
                raw_response={"error_reason": f"{type(exc).__name__}: {str(exc)[:300]}"},
                status="Error",
                sources=[],
                created_by_user_id=current_user.id,
            )
        )
        db.commit()
        raise HTTPException(status_code=502, detail=err_msg) from exc

    db.add(
        AIResearchRun(
            student_id=student.id,
            provider=res.provider,
            model=res.model,
            query_payload={"canonical_name": payload.canonical_name, "section": payload.section},
            raw_response={"cached": res.cached, "items_count": len(res.items)},
            status="Completed",
            tokens_used=res.tokens_used,
            sources=res.sources or [it.source_url for it in res.items if it.source_url],
            created_by_user_id=current_user.id,
        )
    )
    db.commit()
    return res


@router.post("/search-report/all", response_model=SearchAllResponse)
def search_report_all(
    payload: SearchAllRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.RUN_AI)),
) -> SearchAllResponse:
    student, current_user, _ = ctx
    settings = get_settings()
    allowed, retry_after = ai_rate_limiter.check_and_record(
        f"ai:{current_user.id}",
        max_attempts=settings.ai_rate_limit_per_hour,
        window_seconds=3600,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"AI rate limit reached. Retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        res = run_search_all_sections(payload, db)
    except ValueError as exc:
        db.add(
            AIResearchRun(
                student_id=student.id,
                provider=settings.ai_provider,
                model=settings.openai_model,
                query_payload={"canonical_name": payload.canonical_name, "section": "all"},
                raw_response={"error_reason": str(exc)[:300]},
                status="Error",
                sources=[],
                created_by_user_id=current_user.id,
            )
        )
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        err_msg = _format_ai_error(exc)
        db.add(
            AIResearchRun(
                student_id=student.id,
                provider=settings.ai_provider,
                model=settings.openai_model,
                query_payload={"canonical_name": payload.canonical_name, "section": "all"},
                raw_response={"error_reason": f"{type(exc).__name__}: {str(exc)[:300]}"},
                status="Error",
                sources=[],
                created_by_user_id=current_user.id,
            )
        )
        db.commit()
        raise HTTPException(status_code=502, detail=err_msg) from exc

    err_secs = {k: v.error_reason for k, v in res.sections.items() if v.section_status == "ERROR"}
    all_srcs = res.sources or [
        it.source_url for sec_resp in res.sections.values() for it in sec_resp.items if it.source_url
    ]
    db.add(
        AIResearchRun(
            student_id=student.id,
            provider=res.provider,
            model=res.model,
            query_payload={"canonical_name": payload.canonical_name, "section": "all"},
            raw_response={
                "sections": list(res.sections.keys()),
                "errors": err_secs,
            },
            status="Partial" if err_secs else "Completed",
            tokens_used=res.tokens_used,
            sources=list(dict.fromkeys(all_srcs))[:25],
            created_by_user_id=current_user.id,
        )
    )
    db.commit()
    return res


@router.get("/logs")
def list_ai_call_logs(
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[dict]:
    student, _, _ = ctx
    runs = db.scalars(
        select(AIResearchRun)
        .where(AIResearchRun.student_id == student.id)
        .order_by(AIResearchRun.created_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "id": r.id,
            "provider": r.provider,
            "model": r.model,
            "college_name": str((r.query_payload or {}).get("canonical_name") or ""),
            "section": str((r.query_payload or {}).get("section") or "research"),
            "status": r.status,
            "error_reason": str((r.raw_response or {}).get("error_reason") or ""),
            "tokens_used": r.tokens_used,
            "sources": r.sources or [],
            "created_at": r.created_at.isoformat(),
        }
        for r in runs
    ]


@router.post("/search-report/add-to-tracker", response_model=AddToTrackerResponse)
def add_search_report_to_tracker(
    payload: AddToTrackerRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_TRACKER)),
) -> AddToTrackerResponse:
    student, _, _ = ctx
    from app.services.tracker_builder import build_and_commit_tracker

    return build_and_commit_tracker(payload=payload, student=student, db=db)


@router.post("/search-report/pdf")
def export_search_report_pdf(
    payload: dict,
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> Response:
    student, _, _ = ctx
    uni = str(payload.get("canonical_name") or "University Report")
    course = str(payload.get("course") or "")
    lines: list[str] = [
        f"Student: {student.full_name} | Intake: {student.intake}",
        f"University: {uni} | Course: {course}",
        "",
    ]
    sections = payload.get("sections") or {}
    for sec_name, sec_data in sections.items():
        lines.append(f"[{sec_name.upper()}]")
        for item in sec_data.get("items", []):
            v = item.get("verification_status", "Not verified")
            yr = f" ({item['academic_year']})" if item.get("academic_year") else ""
            lines.append(f"- {item.get('label')}: {item.get('value')}{yr} [{v}]")
            cd = item.get("cycle_dates")
            if isinstance(cd, dict):
                lines.append(
                    f"  {cd.get('previous_label', 'Previous Cycle')}: "
                    f"{cd.get('previous_date') or 'Not found'} ({cd.get('previous_status', 'Not found')}) | "
                    f"{cd.get('upcoming_label', 'Upcoming Cycle')}: "
                    f"{cd.get('upcoming_date') or 'Not found'} ({cd.get('upcoming_status', 'Not found')})"
                )
            elif item.get("official_date") or item.get("expected_date"):
                lines.append(
                    f"  Official: {item.get('official_date') or 'Not found'} | "
                    f"Expected: {item.get('expected_date') or 'Not found'}"
                )
            if item.get("source_url"):
                lines.append(f"  Source: {item['source_url']}")
        lines.append("")

    pdf_bytes = build_simple_pdf(f"{uni} - {course}", lines)
    safe_name = uni.replace(" ", "_").lower()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_report.pdf"'},
    )
