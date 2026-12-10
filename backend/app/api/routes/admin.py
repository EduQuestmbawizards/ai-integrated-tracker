from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.api.routes.tracker import (
    _college_cycle_dates_map,
    _empty_cycle_dates,
    _serialize_college,
    _serialize_deadline,
    _serialize_grade,
    _serialize_milestone,
    _serialize_task,
)
from app.db.session import get_db
from app.models.models import (
    AdminAuditLog,
    AIResearchRun,
    College,
    Deadline,
    EmailLog,
    Grade,
    Milestone,
    Notification,
    StudentAccess,
    StudentFile,
    StudentProfile,
    Task,
    User,
    WeeklyReview,
)
from app.schemas.student import StudentProfileResponse
from app.schemas.tracker import WeeklyReviewResponse
from app.services.email_service import (
    _format_ist,
    resend_email_log,
    resolve_request_app_url,
    send_and_log_email,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/students")
def list_admin_users(
    q: str = Query(default=""),
    status_filter: str = Query(default="", alias="status"),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> list[dict]:
    users = db.scalars(
        select(User).where(User.role != "Admin").order_by(User.created_at.desc())
    ).all()
    q_l = q.strip().lower()
    st_l = status_filter.strip().lower()

    out: list[dict] = []
    for u in users:
        if st_l and u.approval_status.lower() != st_l:
            continue
        if q_l and (
            q_l not in u.full_name.lower()
            and q_l not in u.email.lower()
            and q_l not in u.phone.lower()
        ):
            continue
        profiles = db.scalars(
            select(StudentProfile).where(StudentProfile.owner_user_id == u.id)
        ).all()
        col_count = sum(
            len(db.scalars(select(College).where(College.student_id == p.id)).all())
            for p in profiles
        )
        out.append(
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "phone": u.phone,
                "role": u.role,
                "approval_status": u.approval_status,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat(),
                "signup_ist": _format_ist(u.created_at),
                "student_profiles_count": len(profiles),
                "colleges_count": col_count,
            }
        )
    return out


@router.get("/students/{user_id}")
def get_admin_user_detail(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    u = db.get(User, user_id)
    if not u or u.role == "Admin":
        raise HTTPException(status_code=404, detail="User not found")

    profiles = db.scalars(
        select(StudentProfile).where(StudentProfile.owner_user_id == u.id)
    ).all()

    profile_bundles: list[dict] = []
    for p in profiles:
        cd_map = _college_cycle_dates_map(p, db)
        cols = db.scalars(
            select(College).where(College.student_id == p.id).order_by(College.canonical_name)
        ).all()
        ms = db.scalars(
            select(Milestone).where(Milestone.student_id == p.id).order_by(Milestone.sort_order)
        ).all()
        ts = db.scalars(
            select(Task).where(Task.student_id == p.id).order_by(Task.sort_order, Task.number)
        ).all()
        dls = db.scalars(
            select(Deadline).where(Deadline.student_id == p.id).order_by(Deadline.due_date)
        ).all()
        grs = db.scalars(
            select(Grade).where(Grade.student_id == p.id).order_by(Grade.sort_order, Grade.subject)
        ).all()
        wrs = db.scalars(
            select(WeeklyReview)
            .where(WeeklyReview.student_id == p.id)
            .order_by(WeeklyReview.week_start_date.desc())
        ).all()
        wr_out = []
        for w in wrs:
            wr_item = WeeklyReviewResponse.model_validate(w)
            wr_item.cycle_dates = cd_map.get(w.college_id) or _empty_cycle_dates(p)
            wr_out.append(wr_item.model_dump(mode="json"))
        profile_bundles.append(
            {
                "profile": StudentProfileResponse.model_validate(p).model_dump(mode="json"),
                "colleges": [_serialize_college(c, p, cd_map).model_dump(mode="json") for c in cols],
                "milestones": [_serialize_milestone(m, p, cd_map).model_dump(mode="json") for m in ms],
                "tasks": [_serialize_task(t, p, cd_map).model_dump(mode="json") for t in ts],
                "deadlines": [_serialize_deadline(d, p).model_dump(mode="json") for d in dls],
                "grades": [_serialize_grade(g).model_dump(mode="json") for g in grs],
                "weekly_reviews": wr_out,
            }
        )

    return {
        "user": {
            "id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "phone": u.phone,
            "role": u.role,
            "approval_status": u.approval_status,
            "is_active": u.is_active,
            "signup_ist": _format_ist(u.created_at),
        },
        "profiles": profile_bundles,
    }


@router.post("/students/{user_id}/grant")
def grant_student_access(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    u = db.get(User, user_id)
    if not u or u.role == "Admin":
        raise HTTPException(status_code=404, detail="User not found")

    u.approval_status = "approved"
    u.is_active = True
    db.add(AdminAuditLog(actor_user_id=admin.id, target_user_id=u.id, action="grant"))
    db.commit()
    db.refresh(u)

    email_log = send_and_log_email(
        db, "access_granted", u, app_url_override=resolve_request_app_url(request)
    )
    return {
        "id": u.id,
        "approval_status": u.approval_status,
        "email_status": email_log.status,
        "email_error": email_log.error_message,
    }


@router.post("/students/{user_id}/revoke")
def revoke_student_access(
    user_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    u = db.get(User, user_id)
    if not u or u.role == "Admin":
        raise HTTPException(status_code=404, detail="User not found")

    u.approval_status = "revoked"
    u.is_active = False
    db.add(AdminAuditLog(actor_user_id=admin.id, target_user_id=u.id, action="revoke"))
    db.commit()
    db.refresh(u)

    email_log = send_and_log_email(db, "access_revoked", u)
    return {
        "id": u.id,
        "approval_status": u.approval_status,
        "email_status": email_log.status,
        "email_error": email_log.error_message,
    }


@router.delete("/students/{user_id}")
def delete_student_and_user(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    u = db.get(User, user_id)
    if not u or u.role == "Admin":
        raise HTTPException(status_code=404, detail="User not found")

    deleted_email = u.email
    profiles = db.scalars(
        select(StudentProfile).where(StudentProfile.owner_user_id == u.id)
    ).all()
    for p in profiles:
        db.execute(delete(Notification).where(Notification.student_id == p.id))
        db.execute(delete(Task).where(Task.student_id == p.id))
        db.execute(delete(Deadline).where(Deadline.student_id == p.id))
        db.execute(delete(Milestone).where(Milestone.student_id == p.id))
        db.execute(delete(Grade).where(Grade.student_id == p.id))
        db.execute(delete(WeeklyReview).where(WeeklyReview.student_id == p.id))
        db.execute(delete(StudentFile).where(StudentFile.student_id == p.id))
        db.execute(delete(AIResearchRun).where(AIResearchRun.student_id == p.id))
        db.execute(delete(College).where(College.student_id == p.id))
        db.execute(delete(StudentAccess).where(StudentAccess.student_id == p.id))
        db.delete(p)

    db.execute(delete(StudentAccess).where(StudentAccess.user_id == u.id))
    db.execute(delete(AdminAuditLog).where(AdminAuditLog.target_user_id == u.id))
    db.delete(u)
    db.commit()
    return {"deleted": True, "id": user_id, "email": deleted_email}


@router.get("/audit-logs")
def list_audit_logs(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> list[dict]:
    logs = db.scalars(
        select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(100)
    ).all()
    users = {u.id: u for u in db.scalars(select(User)).all()}
    return [
        {
            "id": lg.id,
            "action": lg.action,
            "actor_email": users[lg.actor_user_id].email if lg.actor_user_id in users else "",
            "target_email": users[lg.target_user_id].email if lg.target_user_id in users else "",
            "target_name": users[lg.target_user_id].full_name if lg.target_user_id in users else "",
            "created_at_ist": _format_ist(lg.created_at),
        }
        for lg in logs
    ]


@router.get("/email-logs")
def list_email_logs(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> list[dict]:
    logs = db.scalars(
        select(EmailLog).order_by(EmailLog.created_at.desc()).limit(100)
    ).all()
    return [
        {
            "id": lg.id,
            "recipient_email": lg.recipient_email,
            "email_type": lg.email_type,
            "subject": lg.subject,
            "status": lg.status,
            "error_message": lg.error_message,
            "created_at_ist": _format_ist(lg.created_at),
            "sent_at_ist": _format_ist(lg.sent_at) if lg.sent_at else None,
        }
        for lg in logs
    ]


@router.post("/email-logs/{log_id}/resend")
def resend_failed_email(
    log_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    lg = db.get(EmailLog, log_id)
    if not lg:
        raise HTTPException(status_code=404, detail="Email log not found")
    updated = resend_email_log(db, lg)
    return {
        "id": updated.id,
        "status": updated.status,
        "error_message": updated.error_message,
        "sent_at_ist": _format_ist(updated.sent_at) if updated.sent_at else None,
    }
