from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Permission, require_student_permission
from app.api.routes.tracker import _apply_college_filter, _validate_college_id
from app.db.session import get_db
from app.models.models import Deadline, Notification, StudentFile, StudentProfile, User
from app.services.calculations import compute_deadline_timing
from app.services.excel_service import (
    commit_excel_import,
    export_student_workbook,
    parse_and_validate_workbook,
)
from app.services.storage_service import (
    delete_stored_file,
    download_file_bytes,
    upload_file_bytes,
)

router = APIRouter(prefix="/api/students/{student_id}", tags=["excel-reminders"])


class NotificationResponse(BaseModel):
    id: str
    student_id: str
    deadline_id: str
    threshold_days: int
    message: str
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class StudentFileResponse(BaseModel):
    id: str
    student_id: str
    uploaded_by_user_id: str
    filename: str
    content_type: str
    size_bytes: int
    storage_backend: str
    category: str
    created_at: datetime

    model_config = {"from_attributes": True}


@router.post("/excel/preview")
async def preview_excel(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.IMPORT_EXCEL)),
) -> dict:
    student, _, _ = ctx
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported")
    content = await file.read()
    result = parse_and_validate_workbook(content, student, db)
    return {
        "errors": result["errors"],
        "duplicates": result["duplicates"],
        "counts": result["counts"],
        "year_one_net_price_target": result["year_one_net_price_target"],
        "can_commit": len(result["errors"]) == 0,
    }


@router.post("/excel/commit")
async def commit_excel(
    file: UploadFile = File(...),
    duplicate_strategy: str = Form("skip"),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.IMPORT_EXCEL)),
) -> dict:
    student, current_user, _ = ctx
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported")
    if duplicate_strategy not in ("skip", "update"):
        raise HTTPException(status_code=400, detail="duplicate_strategy must be 'skip' or 'update'")
    content = await file.read()
    try:
        result = commit_excel_import(content, student, db, duplicate_strategy=duplicate_strategy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Archive imported workbook to Supabase Storage (or local fallback)
    backend_name, storage_path, safe_name = upload_file_bytes(
        student.id,
        file.filename or "import.xlsx",
        content,
        file.content_type or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        category="excel_import",
    )
    db.add(
        StudentFile(
            student_id=student.id,
            uploaded_by_user_id=current_user.id,
            filename=safe_name,
            content_type=file.content_type or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size_bytes=len(content),
            storage_backend=backend_name,
            storage_path=storage_path,
            category="excel_import",
        )
    )
    db.commit()
    return result


@router.get("/excel/export")
def export_excel(
    college_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EXPORT_EXCEL)),
) -> Response:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    xlsx_bytes = export_student_workbook(student, db, college_id=cid)
    filename = f"tracker_{student.full_name.replace(' ', '_').lower()}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reminders", response_model=list[NotificationResponse])
def list_reminders(
    college_id: str | None = Query(default=None),
    as_of: date | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[NotificationResponse]:
    student, _, _ = ctx
    cid = _validate_college_id(student.id, college_id, db)
    from app.services.calculations import IST_ZONE
    from app.services.tracker_builder import is_notification_due

    ref_today = as_of or datetime.now(IST_ZONE).date()
    now_utc = datetime.combine(ref_today, datetime.min.time(), tzinfo=timezone.utc)
    deadlines = db.scalars(
        _apply_college_filter(
            select(Deadline).where(
                Deadline.student_id == student.id,
                Deadline.reminders_enabled.is_(True),
                Deadline.submission_status == "Not yet",
                Deadline.cycle != "previous",
                Deadline.cycle_group != "passed",
            ),
            Deadline.college_id,
            cid,
        )
    ).all()

    existing_keys = {
        (n.deadline_id, n.threshold_days)
        for n in db.scalars(select(Notification).where(Notification.student_id == student.id)).all()
    }

    created_any = False
    deadlines_with_notifs = {n_dl_id for (n_dl_id, _) in existing_keys}
    for d in deadlines:
        if d.id in deadlines_with_notifs:
            continue
        _, _, days_left = compute_deadline_timing(d.due_date, d.due_time, d.source_timezone, now_utc)
        for threshold in (30, 14, 7, 2):
            if 0 <= days_left <= threshold and (d.id, threshold) not in existing_keys:
                db.add(
                    Notification(
                        student_id=student.id,
                        deadline_id=d.id,
                        threshold_days=threshold,
                        message=f"{d.school_name}: {d.item} due in {days_left} day(s) ({threshold}-day reminder)",
                    )
                )
                existing_keys.add((d.id, threshold))
                created_any = True

    if created_any:
        db.commit()

    all_student_deadlines = {
        d.id: d for d in db.scalars(select(Deadline).where(Deadline.student_id == student.id)).all()
    }
    allowed_deadline_ids = {d.id for d in deadlines} if cid is not None else None
    rows = db.scalars(
        select(Notification)
        .where(Notification.student_id == student.id)
        .order_by(Notification.is_read, Notification.created_at.desc())
    ).all()
    if allowed_deadline_ids is not None:
        rows = [r for r in rows if r.deadline_id in allowed_deadline_ids]
    rows = [r for r in rows if is_notification_due(r, all_student_deadlines.get(r.deadline_id), ref_today)]
    return [NotificationResponse.model_validate(r) for r in rows]


@router.get("/reminders/unread-count")
def get_unread_reminder_count(
    college_id: str | None = Query(default=None),
    as_of: date | None = Query(default=None),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> dict[str, int]:
    due_rows = list_reminders(college_id=college_id, as_of=as_of, db=db, ctx=ctx)
    return {"unread_count": sum(1 for r in due_rows if not r.is_read)}


@router.post("/reminders/{notification_id}/read", response_model=NotificationResponse)
def mark_reminder_read(
    notification_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> NotificationResponse:
    student, _, _ = ctx
    notif = db.get(Notification, notification_id)
    if not notif or notif.student_id != student.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return NotificationResponse.model_validate(notif)


# --- Files / Documents (Supabase Storage or local fallback) ---
@router.get("/files", response_model=list[StudentFileResponse])
def list_files(
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[StudentFileResponse]:
    student, _, _ = ctx
    rows = db.scalars(
        select(StudentFile).where(StudentFile.student_id == student.id).order_by(StudentFile.created_at.desc())
    ).all()
    return [StudentFileResponse.model_validate(r) for r in rows]


@router.post("/files", response_model=StudentFileResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    category: str = Form("document"),
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> StudentFileResponse:
    student, current_user, _ = ctx
    content = await file.read()
    try:
        backend_name, storage_path, safe_name = upload_file_bytes(
            student.id,
            file.filename or "document",
            content,
            file.content_type or "application/octet-stream",
            category=category,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    row = StudentFile(
        student_id=student.id,
        uploaded_by_user_id=current_user.id,
        filename=safe_name,
        content_type=file.content_type or "application/octet-stream",
        size_bytes=len(content),
        storage_backend=backend_name,
        storage_path=storage_path,
        category=category,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return StudentFileResponse.model_validate(row)


@router.get("/files/{file_id}/download")
def download_file(
    file_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> Response:
    student, _, _ = ctx
    row = db.get(StudentFile, file_id)
    if not row or row.student_id != student.id:
        raise HTTPException(status_code=404, detail="File not found")
    data = download_file_bytes(row.storage_backend, row.storage_path)
    return Response(
        content=data,
        media_type=row.content_type,
        headers={"Content-Disposition": f'attachment; filename="{row.filename}"'},
    )


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.EDIT_COLLAB)),
) -> None:
    student, _, _ = ctx
    row = db.get(StudentFile, file_id)
    if not row or row.student_id != student.id:
        raise HTTPException(status_code=404, detail="File not found")
    delete_stored_file(row.storage_backend, row.storage_path)
    db.delete(row)
    db.commit()
