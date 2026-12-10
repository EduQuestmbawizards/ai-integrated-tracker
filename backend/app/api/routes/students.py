from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Permission, get_current_user, require_student_permission
from app.core.config import get_settings
from app.core.security import generate_invite_token, hash_token
from app.db.session import get_db
from app.models.models import StudentAccess, StudentProfile, User
from app.schemas.student import (
    InviteAcceptRequest,
    InviteCreateRequest,
    InviteCreateResponse,
    MemberResponse,
    StudentProfileCreate,
    StudentProfileResponse,
    StudentProfileUpdate,
)

router = APIRouter(prefix="/api", tags=["students"])


def _serialize_student(student: StudentProfile, role: str) -> StudentProfileResponse:
    resp = StudentProfileResponse.model_validate(student)
    resp.my_role = role
    return resp


@router.get("/students", response_model=list[StudentProfileResponse])
def list_students(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[StudentProfileResponse]:
    owned = db.scalars(
        select(StudentProfile).where(StudentProfile.owner_user_id == current_user.id)
    ).all()
    results: dict[str, StudentProfileResponse] = {
        s.id: _serialize_student(s, "Student") for s in owned
    }

    accesses = db.scalars(
        select(StudentAccess).where(
            StudentAccess.user_id == current_user.id,
            StudentAccess.status == "Active",
        )
    ).all()
    for acc in accesses:
        if acc.student_id not in results and acc.student:
            owner = db.get(User, acc.student.owner_user_id)
            if owner and owner.is_active and owner.approval_status == "approved":
                results[acc.student_id] = _serialize_student(acc.student, acc.role)

    return list(results.values())


@router.post("/students", response_model=StudentProfileResponse, status_code=status.HTTP_201_CREATED)
def create_student(
    payload: StudentProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StudentProfileResponse:
    student = StudentProfile(
        owner_user_id=current_user.id,
        full_name=payload.full_name.strip(),
        target_country=payload.target_country.strip(),
        target_course=payload.target_course.strip(),
        degree_level=payload.degree_level.strip(),
        intake=payload.intake.strip(),
        curriculum=payload.curriculum.strip(),
        grades_summary=payload.grades_summary,
        test_scores=payload.test_scores,
        english_score=payload.english_score,
        citizenship=payload.citizenship.strip(),
        budget_amount=payload.budget_amount,
        budget_currency=payload.budget_currency.strip(),
        year_one_net_price_target=payload.year_one_net_price_target,
        aid_needed=payload.aid_needed,
        custom_owner_codes=[c.model_dump() for c in payload.custom_owner_codes],
    )
    db.add(student)
    db.commit()
    db.refresh(student)
    return _serialize_student(student, "Student")


@router.get("/students/{student_id}", response_model=StudentProfileResponse)
def get_student(
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> StudentProfileResponse:
    student, _, role = ctx
    return _serialize_student(student, role)


@router.patch("/students/{student_id}", response_model=StudentProfileResponse)
def update_student(
    payload: StudentProfileUpdate,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(
        require_student_permission(Permission.MANAGE_ACCESS)
    ),
) -> StudentProfileResponse:
    student, _, role = ctx
    data = payload.model_dump(exclude_unset=True)
    if "custom_owner_codes" in data and data["custom_owner_codes"] is not None:
        data["custom_owner_codes"] = [
            c.model_dump() if hasattr(c, "model_dump") else c for c in data["custom_owner_codes"]
        ]
    for k, v in data.items():
        setattr(student, k, v)
    db.commit()
    db.refresh(student)
    return _serialize_student(student, role)


@router.post(
    "/students/{student_id}/invites",
    response_model=InviteCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invite(
    payload: InviteCreateRequest,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(
        require_student_permission(Permission.MANAGE_ACCESS)
    ),
) -> InviteCreateResponse:
    student, _, _ = ctx
    settings = get_settings()
    email_norm = payload.invited_email.lower().strip()
    raw_token, token_hash = generate_invite_token()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.invite_token_expire_hours)

    existing = db.scalar(
        select(StudentAccess).where(
            StudentAccess.student_id == student.id,
            StudentAccess.invited_email == email_norm,
        )
    )
    if existing:
        existing.role = payload.role
        existing.owner_code = payload.owner_code
        existing.token_hash = token_hash
        existing.expires_at = expires_at
        existing.used_at = None
        existing.status = "Pending"
        existing.user_id = None
        access = existing
    else:
        access = StudentAccess(
            student_id=student.id,
            invited_email=email_norm,
            role=payload.role,
            owner_code=payload.owner_code,
            token_hash=token_hash,
            expires_at=expires_at,
            status="Pending",
        )
        db.add(access)

    db.commit()
    db.refresh(access)
    return InviteCreateResponse(
        id=access.id,
        student_id=access.student_id,
        invited_email=access.invited_email,
        role=access.role,
        owner_code=access.owner_code,
        status=access.status,
        expires_at=expires_at,
        invite_token=raw_token,
    )


@router.post("/invites/accept", response_model=MemberResponse)
def accept_invite(
    payload: InviteAcceptRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MemberResponse:
    token_hash = hash_token(payload.token)
    access = db.scalar(select(StudentAccess).where(StudentAccess.token_hash == token_hash))
    if not access:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or already used invite token",
        )

    if access.status != "Pending" or access.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invite token has already been used",
        )

    now = datetime.now(timezone.utc)
    expires_at = access.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invite token has expired",
            )

    if current_user.email.lower() != access.invited_email.lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invite is bound to a different email address",
        )

    access.user_id = current_user.id
    access.used_at = now
    access.status = "Active"
    access.token_hash = None  # Single-use
    db.commit()
    db.refresh(access)
    return MemberResponse.model_validate(access)


@router.get("/students/{student_id}/members", response_model=list[MemberResponse])
def list_members(
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(require_student_permission(Permission.READ_ALL)),
) -> list[MemberResponse]:
    student, _, _ = ctx
    members = db.scalars(
        select(StudentAccess).where(StudentAccess.student_id == student.id)
    ).all()
    return [MemberResponse.model_validate(m) for m in members]


@router.delete("/students/{student_id}/members/{access_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_member(
    access_id: str,
    db: Session = Depends(get_db),
    ctx: tuple[StudentProfile, User, str] = Depends(
        require_student_permission(Permission.MANAGE_ACCESS)
    ),
) -> None:
    student, _, _ = ctx
    access = db.get(StudentAccess, access_id)
    if not access or access.student_id != student.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    access.status = "Revoked"
    access.token_hash = None
    db.commit()
