from __future__ import annotations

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
    SearchSectionRequest,
    SearchSectionResponse,
)
from app.services.ai_provider import build_research_cache_key, get_ai_adapter
from app.services.search_report_service import build_simple_pdf, run_search_section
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
            f"ai:{current_user.id}",
            max_attempts=settings.ai_rate_limit_per_hour,
            window_seconds=3600,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="AI rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        try:
            adapter, _, _ = get_ai_adapter()
            candidates = adapter.resolve_unknown_university(payload.query, payload.country_hint)
        except ValueError:
            candidates = []
        except Exception as exc:
            msg = str(exc)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "insufficient_quota" in msg:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI provider (Groq/Gemini/OpenAI) quota exhausted or rate-limited.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"AI university lookup failed: {exc}",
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


@router.post("/search-report/section", response_model=SearchSectionResponse)
def search_report_section(
    payload: SearchSectionRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.RUN_AI)),
) -> SearchSectionResponse:
    _, current_user, _ = ctx
    settings = get_settings()
    allowed, retry_after = ai_rate_limiter.check_and_record(
        f"ai:{current_user.id}",
        max_attempts=settings.ai_rate_limit_per_hour * 8,
        window_seconds=3600,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        return run_search_section(payload, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Section research failed: {exc}") from exc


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
        due_str = str(d.get("due_date") or "").strip().replace("\u2011", "-")
        if not item_name or not due_str:
            continue
        try:
            due_d = date.fromisoformat(due_str)
        except ValueError:
            continue
        is_est = bool(d.get("is_estimated", False))
        c_group = str(d.get("cycle_group") or "")
        if c_group not in ("passed", "current", "next_cycle"):
            c_group = "next_cycle" if is_est else ("passed" if due_d < today_d else "current")
        is_dup = (
            payload.canonical_name.lower(),
            item_name.lower(),
            str(due_d),
            c_group,
        ) in existing_deadlines
        est_tag = " [Estimated, not official]" if is_est else ""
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

    def _match_official_deadline(text: str) -> date | None:
        if not actionable_deadlines:
            return None
        low = text.lower()
        for kw_group in (
            ("portfolio", "supplement", "audition", "slideroom", "film"),
            ("fafsa", "css", "aid", "scholarship", "financial"),
            ("regular", "early", "ucas", "application", "submit"),
        ):
            if any(kw in low for kw in kw_group):
                for vd in actionable_deadlines:
                    if any(kw in vd["_item"].lower() for kw in kw_group):
                        return vd["_due_date"]
        # Prefer current/future official deadline over passed if available
        upcoming = [vd for vd in actionable_deadlines if vd["_due_date"] >= today_d]
        return upcoming[0]["_due_date"] if upcoming else actionable_deadlines[0]["_due_date"]

    def _compute_task_dates(official_d: date | None) -> tuple[date | None, str, str]:
        """Return (internal_due_date, target_label, task_status)."""
        if official_d is None:
            return None, "Internal target", "Not started"
        if official_d < today_d:
            return official_d, "Closed for this cycle", "Closed for this cycle"
        internal = official_d - timedelta(days=payload.internal_lead_days)
        if internal < today_d:
            internal = today_d
        return internal, "Internal target", "Not started"

    primary_deadline_date: date | None = (
        actionable_deadlines[0]["_due_date"] if actionable_deadlines else None
    )

    # Auto-build Milestones only from non-estimated (or confirmed) deadlines
    short_label = payload.short_name.strip() or payload.canonical_name.strip()
    candidate_milestones: list[dict] = list(payload.milestones)
    if not candidate_milestones:
        for vd in actionable_deadlines[:3]:
            if vd["_cycle_group"] == "passed":
                continue
            candidate_milestones.append(
                {
                    "name": f"{short_label}: {vd['_item']}",
                    "phase": "Application" if "aid" not in vd["_item"].lower() else "Financial Aid",
                    "is_gate": True,
                    "target_date": vd["_due_date"],
                    "pass_criteria": f"Confirmed submission before {vd['_due_date']}",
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
                t_date = _match_official_deadline(m_name)
        elif not isinstance(t_date, date):
            t_date = _match_official_deadline(m_name)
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
        raw_due = str(t.get("due_date") or "").strip().replace("\u2011", "-")
        if raw_due:
            try:
                official_d = date.fromisoformat(raw_due)
            except ValueError:
                official_d = None
        if official_d is None:
            official_d = _match_official_deadline(f"{title} {t.get('detail', '')}")

        internal_due, t_label, t_status = _compute_task_dates(official_d)
        is_dup = title.lower() in existing_tasks
        detail_str = (
            f"{t_label}: {internal_due} (Official: {official_d})"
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
                "official_deadline": official_d,
                "due_date": internal_due,
                "target_label": t_label,
                "status": t_status,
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
        skipped += 1

    m_count = len(existing_milestones)
    for m in valid_milestones:
        if m["_dup"]:
            skipped += 1
            continue
        m_count += 1
        db.add(
            Milestone(
                student_id=student.id,
                code=f"M{m_count}",
                name=m["name"],
                phase=m["phase"],
                is_gate=m["is_gate"],
                target_date=m["target_date"],
                pass_criteria=m["pass_criteria"],
                owner_code="S",
                status="Not started",
            )
        )
        created_milestones += 1

    for d in valid_deadlines:
        if d["_dup"]:
            skipped += 1
            continue
        is_est = d["_is_estimated"]
        db.add(
            Deadline(
                student_id=student.id,
                college_id=college_obj.id if college_obj else None,
                school_name=payload.canonical_name.strip(),
                item=d["_item"],
                due_date=d["_due_date"],
                due_time=d.get("due_time"),
                source_timezone=d.get("source_timezone"),
                deadline_type="Official" if not is_est else "Internal target",
                # Estimated dates are NEVER marked verified
                is_verified=(False if is_est else d.get("verification_status") == "Verified"),
                is_estimated=is_est,
                estimate_basis=d["_estimate_basis"],
                cycle_group=d["_cycle_group"],
                # Do not create reminders for estimated dates unless confirmed
                reminders_enabled=(payload.confirm_estimated if is_est else True),
            )
        )
        created_deadlines += 1

    existing_task_count = len(existing_tasks)
    for t in valid_tasks:
        if t["_dup"]:
            skipped += 1
            continue
        existing_task_count += 1
        db.add(
            Task(
                student_id=student.id,
                number=f"S.{existing_task_count}",
                title=t["title"],
                owner_code="S",
                start_date=today_d if (t["due_date"] and t["status"] != "Closed for this cycle") else None,
                due_date=t["due_date"],
                official_deadline=t["official_deadline"],
                target_label=t["target_label"],
                status=t["status"],
            )
        )
        created_tasks += 1

    db.commit()
    return AddToTrackerResponse(
        preview_only=False,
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
