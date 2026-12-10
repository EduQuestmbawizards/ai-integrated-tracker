from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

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
    Deadline,
    Milestone,
    StudentProfile,
    Task,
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
    AddToTrackerPreviewItem,
    AddToTrackerRequest,
    AddToTrackerResponse,
    SearchAllRequest,
    SearchAllResponse,
    SearchSectionRequest,
    SearchSectionResponse,
)
from app.services.ai_provider import build_research_cache_key, get_ai_adapter
from app.services.search_report_service import (
    build_simple_pdf,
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
            raise HTTPException(
                status_code=502, detail=f"AI provider request failed: {exc}"
            ) from exc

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
    ctx: tuple[StudentProfile, User, str] = Depends(
        require_student_permission(Permission.APPROVE_AI)
    ),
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
                        college.notes = (
                            f"{college.notes}\n[Fees] {fact.proposed_value}".strip()
                        )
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
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_format_ai_error(exc)) from exc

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
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_format_ai_error(exc)) from exc

    all_srcs = res.sources or [
        it.source_url
        for sec_resp in res.sections.values()
        for it in sec_resp.items
        if it.source_url
    ]
    db.add(
        AIResearchRun(
            student_id=student.id,
            provider=res.provider,
            model=res.model,
            query_payload={"canonical_name": payload.canonical_name, "section": "all"},
            raw_response={"sections": list(res.sections.keys())},
            status="Completed",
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
    ctx: tuple[StudentProfile, User, str] = Depends(
        require_student_permission(Permission.EDIT_TRACKER)
    ),
) -> AddToTrackerResponse:
    student, _, _ = ctx

    existing_colleges = {
        c.canonical_name.lower()
        for c in db.scalars(select(College).where(College.student_id == student.id)).all()
    }
    existing_deadlines = {
        (d.school_name.lower(), d.item.lower(), str(d.due_date), d.cycle_group)
        for d in db.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    }
    existing_tasks = {
        t.title.lower()
        for t in db.scalars(select(Task).where(Task.student_id == student.id)).all()
    }
    existing_milestones = db.scalars(
        select(Milestone).where(Milestone.student_id == student.id)
    ).all()
    existing_milestone_names = {m.name.lower() for m in existing_milestones}

    today_d = date.today()
    preview_items: list[AddToTrackerPreviewItem] = []
    col_dup = payload.canonical_name.strip().lower() in existing_colleges
    preview_items.append(
        AddToTrackerPreviewItem(
            kind="college",
            title=payload.canonical_name,
            detail=f"{payload.program or 'General'} ({payload.country})",
            is_duplicate=col_dup,
        )
    )

    valid_deadlines: list[dict] = []
    for d in payload.deadlines:
        item_name = str(d.get("label") or d.get("item") or "").strip()
        off_str = str(d.get("official_date") or "").strip().replace("\u2011", "-")
        exp_str = str(d.get("expected_date") or "").strip().replace("\u2011", "-")
        due_str = str(d.get("due_date") or off_str or exp_str).strip().replace("\u2011", "-")
        if not item_name or not due_str:
            continue
        try:
            due_d = date.fromisoformat(due_str)
        except ValueError:
            continue
        off_d: date | None = None
        exp_d: date | None = None
        if off_str:
            try:
                off_d = date.fromisoformat(off_str)
            except ValueError:
                off_d = None
        if exp_str:
            try:
                exp_d = date.fromisoformat(exp_str)
            except ValueError:
                exp_d = None

        is_est = bool(d.get("is_estimated", False))
        src_tag = str(
            d.get("source_tag")
            or ("Expected (estimated from last year)" if is_est else "Official")
        )
        if off_d is None and exp_d is None:
            if is_est or "Unofficial" in src_tag:
                exp_d = due_d
            else:
                off_d = due_d

        c_group = str(d.get("cycle_group") or "")
        if c_group not in ("passed", "current", "next_cycle"):
            c_group = "next_cycle" if is_est else ("passed" if due_d < today_d else "current")
        is_dup = (
            payload.canonical_name.lower(),
            item_name.lower(),
            str(due_d),
            c_group,
        ) in existing_deadlines
        est_tag = f" [{src_tag}]"
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="deadline",
                title=f"{payload.canonical_name}: {item_name}",
                detail=f"{due_d} ({c_group}){est_tag}",
                is_duplicate=is_dup,
            )
        )
        valid_deadlines.append(
            {
                **d,
                "_item": item_name,
                "_due_date": due_d,
                "_official_date": off_d,
                "_expected_date": exp_d,
                "_source_tag": src_tag,
                "_is_estimated": is_est,
                "_estimate_basis": str(d.get("estimate_basis") or ""),
                "_cycle_group": c_group,
                "_dup": is_dup,
            }
        )

    # Only use official (or user-confirmed estimated) deadlines for Milestones & Task due dates
    actionable_deadlines = [
        vd for vd in valid_deadlines if not vd["_is_estimated"] or payload.confirm_estimated
    ]

    def _match_deadline_info(text: str) -> tuple[date | None, bool]:
        if not actionable_deadlines:
            return None, False
        upcoming_official = [
            vd for vd in actionable_deadlines if vd["_due_date"] >= today_d and not vd["_is_estimated"]
        ]
        upcoming_est = [
            vd for vd in actionable_deadlines if vd["_due_date"] >= today_d and vd["_is_estimated"]
        ]
        pool = upcoming_official or upcoming_est or actionable_deadlines
        low = text.lower()
        for kw_group in (
            ("portfolio", "supplement", "audition", "slideroom", "film"),
            ("fafsa", "css", "aid", "scholarship", "financial"),
            ("regular", "early", "ucas", "application", "submit", "portal", "document", "fee"),
        ):
            if any(kw in low for kw in kw_group):
                for vd in pool:
                    if any(kw in vd["_item"].lower() for kw in kw_group):
                        return vd["_due_date"], bool(vd["_is_estimated"])
        return pool[0]["_due_date"], bool(pool[0]["_is_estimated"])

    def _compute_task_dates(
        official_d: date | None, is_estimated: bool = False
    ) -> tuple[date | None, str, str]:
        """Return (internal_due_date, target_label, task_status)."""
        if official_d is None:
            return None, "Internal target", "Not started"
        if official_d < today_d:
            return official_d, "Closed for this cycle", "Closed for this cycle"
        internal = official_d - timedelta(days=payload.internal_lead_days)
        if internal < today_d:
            internal = today_d
        label = "Expected target" if is_estimated else "Internal target"
        return internal, label, "Not started"

    upcoming_official_first = [
        vd for vd in actionable_deadlines if vd["_due_date"] >= today_d and not vd["_is_estimated"]
    ] + [
        vd for vd in actionable_deadlines if vd["_due_date"] >= today_d and vd["_is_estimated"]
    ]
    primary_deadline_date: date | None = (
        upcoming_official_first[0]["_due_date"]
        if upcoming_official_first
        else (actionable_deadlines[0]["_due_date"] if actionable_deadlines else None)
    )

    # Auto-build Milestones from current official or confirmed-estimated upcoming deadlines
    short_label = payload.short_name.strip() or payload.canonical_name.strip()
    candidate_milestones: list[dict] = list(payload.milestones)
    if not candidate_milestones:
        if payload.generate_full_milestones:
            anchor = primary_deadline_date or (today_d + timedelta(days=90))
            if anchor < today_d:
                anchor = today_d + timedelta(days=90)
            template = [
                ("Research done", "Research", True, -60),
                ("Shortlist confirmed", "Planning", True, -52),
                ("Test scores ready", "Tests", False, -42),
                ("Documents collected", "Documents", False, -35),
                ("LORs requested", "Recommendations", False, -30),
                ("SOP / essay drafted", "Essays", False, -21),
                ("Application form filled", "Application", False, -14),
                ("Fee paid / waiver", "Application", False, -7),
                ("Submitted", "Application", True, 0),
                ("Verification / decision", "Decision", False, 30),
                ("Financial aid", "Financial Aid", False, 14),
                ("Enrollment deposit", "Enrollment", False, 60),
            ]
            for m_title, m_phase, m_gate, offset_d in template:
                t_d = anchor + timedelta(days=offset_d)
                if offset_d <= 0 and t_d < today_d:
                    t_d = today_d
                candidate_milestones.append(
                    {
                        "name": f"{short_label}: {m_title}",
                        "phase": m_phase,
                        "is_gate": m_gate,
                        "target_date": t_d,
                        "pass_criteria": f"{m_title} completed for {payload.canonical_name}",
                    }
                )
        else:
            for vd in upcoming_official_first[:3]:
                est_prefix = "Expected (Next Cycle)" if vd["_is_estimated"] else "Official"
                candidate_milestones.append(
                    {
                        "name": f"{short_label}: {vd['_item']}",
                        "phase": "Application" if "aid" not in vd["_item"].lower() else "Financial Aid",
                        "is_gate": True,
                        "target_date": vd["_due_date"],
                        "pass_criteria": f"{est_prefix} submission before {vd['_due_date']}",
                    }
                )

    valid_milestones: list[dict] = []
    for m in candidate_milestones:
        m_name = str(m.get("name") or "").strip()
        if not m_name:
            continue
        t_date = m.get("target_date")
        if isinstance(t_date, str) and t_date.strip():
            try:
                t_date = date.fromisoformat(t_date.strip().replace("\u2011", "-"))
            except ValueError:
                t_date, _ = _match_deadline_info(m_name)
        elif not isinstance(t_date, date):
            t_date, _ = _match_deadline_info(m_name)
        is_dup = m_name.lower() in existing_milestone_names
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="milestone",
                title=m_name,
                detail=f"Target: {t_date}" if t_date else "No date found",
                is_duplicate=is_dup,
            )
        )
        valid_milestones.append(
            {
                "name": m_name,
                "phase": str(m.get("phase") or "Application"),
                "is_gate": bool(m.get("is_gate", True)),
                "target_date": t_date,
                "pass_criteria": str(m.get("pass_criteria") or ""),
                "_dup": is_dup,
            }
        )

    valid_tasks: list[dict] = []
    for idx, t in enumerate(payload.tasks, start=1):
        title = str(t.get("title") or t.get("label") or "").strip()
        if not title:
            continue
        official_d: date | None = None
        is_est_task = False
        raw_due = str(t.get("due_date") or "").strip().replace("\u2011", "-")
        if raw_due:
            try:
                official_d = date.fromisoformat(raw_due)
            except ValueError:
                official_d = None
        if official_d is None:
            official_d, is_est_task = _match_deadline_info(f"{title} {t.get('detail', '')}")

        internal_due, t_label, t_status = _compute_task_dates(official_d, is_est_task)
        is_dup = title.lower() in existing_tasks
        detail_str = (
            f"{t_label}: {internal_due} ({'Expected' if is_est_task else 'Official'}: {official_d})"
            if official_d
            else str(t.get("detail") or "")
        )
        preview_items.append(
            AddToTrackerPreviewItem(
                kind="task",
                title=title,
                detail=detail_str,
                is_duplicate=is_dup,
            )
        )
        valid_tasks.append(
            {
                "title": title,
                "idx": idx,
                "official_deadline": None if is_est_task else official_d,
                "due_date": internal_due,
                "target_label": t_label,
                "status": t_status,
                "effort_hours": (
                    3.0
                    if any(k in title.lower() for k in ("essay", "sop", "portfolio", "lor"))
                    else (1.5 if any(k in title.lower() for k in ("fee", "pay", "score")) else 2.0)
                ),
                "dependencies": (
                    f"{short_label}: Fill form"
                    if any(k in title.lower() for k in ("submit", "upload", "fee"))
                    and idx > 1
                    else ""
                ),
                "_dup": is_dup,
            }
        )

    if payload.preview_only:
        return AddToTrackerResponse(preview_only=True, items=preview_items)

    created_college = False
    created_milestones = 0
    created_deadlines = 0
    created_tasks = 0
    skipped = 0

    college_obj = db.scalar(
        select(College).where(
            College.student_id == student.id,
            College.canonical_name == payload.canonical_name.strip(),
        )
    )
    if not col_dup and college_obj is None:
        college_obj = College(
            student_id=student.id,
            canonical_name=payload.canonical_name.strip(),
            short_name=payload.short_name.strip(),
            country=payload.country.strip() or "USA",
            official_domain=payload.official_domain.strip(),
            program=payload.program.strip(),
            deadline_date=primary_deadline_date,
            cost=payload.cost_year_one,
        )
        db.add(college_obj)
        db.flush()
        created_college = True
    else:
        if (
            college_obj is not None
            and primary_deadline_date is not None
            and primary_deadline_date >= today_d
            and (college_obj.deadline_date is None or college_obj.deadline_date < today_d)
        ):
            college_obj.deadline_date = primary_deadline_date
        skipped += 1

    m_count = len(existing_milestones)
    created_milestone_ids: list[str] = []
    for m in valid_milestones:
        if m["_dup"]:
            skipped += 1
            continue
        m_count += 1
        m_obj = Milestone(
            student_id=student.id,
            college_id=college_obj.id if college_obj else None,
            cycle="target",
            code=f"M{m_count}",
            name=m["name"],
            phase=m["phase"],
            is_gate=m["is_gate"],
            target_date=m["target_date"],
            pass_criteria=m["pass_criteria"],
            owner_code=payload.owner_code or "S",
            status="Not started",
        )
        db.add(m_obj)
        db.flush()
        created_milestone_ids.append(m_obj.id)
        created_milestones += 1

    for d in valid_deadlines:
        if d["_dup"]:
            skipped += 1
            continue
        is_est = d["_is_estimated"]
        is_opening = any(
            k in d["_item"].lower()
            for k in ("open", "opens", "start date", "application start", "launch")
        )
        db.add(
            Deadline(
                student_id=student.id,
                college_id=college_obj.id if college_obj else None,
                school_name=payload.canonical_name.strip(),
                item=d["_item"],
                due_date=d["_due_date"],
                official_date=d["_official_date"],
                expected_date=d["_expected_date"],
                source_tag=d["_source_tag"],
                due_time=d.get("due_time"),
                source_timezone=d.get("source_timezone"),
                deadline_type=("Opening" if is_opening else ("Official" if not is_est else "Internal target")),
                # Estimated dates are NEVER marked verified
                is_verified=(False if is_est else d.get("verification_status") == "Verified"),
                is_estimated=is_est,
                estimate_basis=d["_estimate_basis"],
                cycle_group=d["_cycle_group"],
                cycle=("previous" if d["_cycle_group"] == "passed" else "target"),
                source_url=str(d.get("source_url") or ""),
                source_title=str(d.get("source_title") or ""),
                confidence=d.get("confidence"),
                # Do not create reminders for opening dates, Unverified dates, or unconfirmed estimated dates
                reminders_enabled=(
                    False
                    if (is_opening or d["_source_tag"] == "Unverified")
                    else (payload.confirm_estimated if is_est else True)
                ),
            )
        )
        created_deadlines += 1

    college_wbs_idx = len(existing_colleges) + (1 if created_college else 0)
    if college_wbs_idx < 1:
        college_wbs_idx = 1
    first_milestone_id = created_milestone_ids[0] if created_milestone_ids else None
    for t_seq, t in enumerate(valid_tasks, start=1):
        if t["_dup"]:
            skipped += 1
            continue
        is_prev_task = t["status"] == "Closed for this cycle"
        db.add(
            Task(
                student_id=student.id,
                college_id=college_obj.id if college_obj else None,
                milestone_id=first_milestone_id,
                cycle=("previous" if is_prev_task else "target"),
                is_archived=is_prev_task,
                number=f"{college_wbs_idx}.{t_seq}",
                title=t["title"],
                owner_code=payload.owner_code or "S",
                start_date=today_d if (t["due_date"] and not is_prev_task) else None,
                due_date=t["due_date"],
                official_deadline=t["official_deadline"],
                target_label=t["target_label"],
                dependencies=t.get("dependencies", ""),
                effort_hours=t.get("effort_hours"),
                status=t["status"],
            )
        )
        created_tasks += 1

    db.commit()
    return AddToTrackerResponse(
        preview_only=False,
        college_id=college_obj.id if college_obj else None,
        items=preview_items,
        created_college=created_college,
        created_milestones=created_milestones,
        created_deadlines=created_deadlines,
        created_tasks=created_tasks,
        skipped_duplicates=skipped,
    )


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
