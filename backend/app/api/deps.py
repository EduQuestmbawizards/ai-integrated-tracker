from enum import Enum
from typing import Annotated

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.models import StudentAccess, StudentProfile, User


class Permission(str, Enum):
    READ_ALL = "read_all"
    EDIT_TRACKER = "edit_tracker"
    EDIT_COLLAB = "edit_collab"
    RUN_AI = "run_ai"
    APPROVE_AI = "approve_ai"
    IMPORT_EXCEL = "import_excel"
    EXPORT_EXCEL = "export_excel"
    MANAGE_ACCESS = "manage_access"


ROLE_PERMISSIONS: dict[str, set[Permission]] = {
    "Student": set(Permission),
    "Admin": set(Permission),
    "Counselor": {
        Permission.READ_ALL,
        Permission.EDIT_TRACKER,
        Permission.EDIT_COLLAB,
        Permission.RUN_AI,
        Permission.APPROVE_AI,
        Permission.IMPORT_EXCEL,
        Permission.EXPORT_EXCEL,
    },
    "Parent": {
        Permission.READ_ALL,
        Permission.EDIT_COLLAB,
        Permission.EXPORT_EXCEL,
    },
}


def verify_csrf_if_cookie_auth(
    request: Request,
    access_token_cookie: Annotated[str | None, Cookie(alias="access_token")] = None,
    csrf_cookie: Annotated[str | None, Cookie(alias="csrf_token")] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    """Enforce double-submit CSRF token on state-changing requests authenticated via cookie."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    # If caller explicitly authenticates via Bearer header (non-browser API client), skip cookie CSRF
    if authorization and authorization.lower().startswith("bearer "):
        return
    if access_token_cookie:
        if not csrf_cookie or not x_csrf_token or csrf_cookie != x_csrf_token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token missing or invalid",
            )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    access_token_cookie: Annotated[str | None, Cookie(alias="access_token")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    _: None = Depends(verify_csrf_if_cookie_auth),
) -> User:
    token: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    elif access_token_cookie:
        token = access_token_cookie

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    try:
        payload = decode_access_token(token)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc

    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not user.is_active or user.approval_status == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your access has been revoked.",
        )
    if user.approval_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is pending admin approval.",
        )
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "Admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


def get_student_access(
    student_id: str,
    user: User,
    db: Session,
) -> tuple[StudentProfile, str]:
    """Return (StudentProfile, effective_role_for_student) or raise 403/404."""
    student = db.get(StudentProfile, student_id)
    if not student:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

    owner = db.get(User, student.owner_user_id)
    if not owner or not owner.is_active or owner.approval_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student access is pending or revoked",
        )

    if student.owner_user_id == user.id:
        return student, "Student"

    access = db.scalar(
        select(StudentAccess).where(
            StudentAccess.student_id == student_id,
            StudentAccess.user_id == user.id,
            StudentAccess.status == "Active",
        )
    )
    if not access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this student's data",
        )
    return student, access.role


def require_student_permission(permission: Permission):
    def _dep(
        student_id: str,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> tuple[StudentProfile, User, str]:
        student, role = get_student_access(student_id, current_user, db)
        allowed = ROLE_PERMISSIONS.get(role, set())
        if permission not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' lacks permission '{permission.value}'",
            )
        return student, current_user, role

    return _dep
