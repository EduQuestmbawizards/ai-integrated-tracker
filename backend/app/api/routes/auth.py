from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_csrf_token,
    hash_password,
    login_rate_limiter,
    verify_password,
)
from app.db.session import get_db
from app.models.models import User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserResponse
from app.services.email_service import resolve_request_app_url, send_and_log_email

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_auth_cookies(response: Response, token: str, csrf_token: str) -> None:
    settings = get_settings()
    max_age = settings.access_token_expire_minutes * 60
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=max_age,
        path="/",
    )


@router.get("/csrf")
def get_csrf(response: Response) -> dict[str, str]:
    settings = get_settings()
    csrf = generate_csrf_token()
    response.set_cookie(
        key="csrf_token",
        value=csrf,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    return {"csrf_token": csrf}


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = login_rate_limiter.check_and_record(
        f"signup:ip:{client_ip}",
        max_attempts=settings.signup_rate_limit_max_attempts,
        window_seconds=settings.signup_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many signup attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    email_norm = payload.email.lower().strip()
    existing = db.scalar(select(User).where(User.email == email_norm))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=email_norm,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        phone=payload.phone,
        approval_status="pending",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    app_origin = resolve_request_app_url(request)
    send_and_log_email(db, "signup_welcome", user, app_url_override=app_origin)
    send_and_log_email(db, "admin_new_signup", user, app_url_override=app_origin)

    return AuthResponse(
        user=UserResponse.model_validate(user),
        csrf_token="",
        message="Welcome! Our admin will contact you shortly regarding access.",
    )


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    email_norm = payload.email.lower().strip()
    client_ip = request.client.host if request.client else "unknown"

    for key in (f"login:ip:{client_ip}", f"login:email:{email_norm}"):
        allowed, retry_after = login_rate_limiter.check_and_record(
            key,
            max_attempts=settings.login_rate_limit_max_attempts,
            window_seconds=settings.login_rate_limit_window_seconds,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    user = db.scalar(select(User).where(User.email == email_norm))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active or user.approval_status == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your access has been revoked. Please contact the administrator.",
        )

    if user.approval_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Welcome! Our admin will contact you shortly regarding access.",
        )

    login_rate_limiter.reset(f"login:email:{email_norm}")
    token = create_access_token(user.id, user.email, user.role)
    csrf = generate_csrf_token()
    _set_auth_cookies(response, token, csrf)
    return AuthResponse(user=UserResponse.model_validate(user), csrf_token=csrf)


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("csrf_token", path="/")
    return {"status": "ok"}


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)
