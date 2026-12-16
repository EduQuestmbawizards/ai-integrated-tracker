from __future__ import annotations

import smtplib
from datetime import date, datetime, timezone
from email.message import EmailMessage
from urllib.parse import urlparse

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.models import EmailLog, User
from app.services.calculations import IST_ZONE


def _send_smtp_raw(recipient: str, subject: str, body: str) -> None:
    cfg = get_settings()
    if not cfg.smtp_host.strip():
        raise RuntimeError("SMTP_HOST is not configured")
    sender = cfg.smtp_from.strip() or cfg.smtp_user.strip() or cfg.admin_email.strip()
    if not sender:
        raise RuntimeError("SMTP_FROM is not configured")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    if cfg.smtp_port == 465:
        with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=10) as server:
            if cfg.smtp_user and cfg.smtp_password:
                server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as server:
            server.ehlo()
            if cfg.smtp_port in (587, 25):
                try:
                    server.starttls()
                    server.ehlo()
                except smtplib.SMTPNotSupportedError:
                    pass
            if cfg.smtp_user and cfg.smtp_password:
                server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)


def _format_ist(dt: datetime) -> str:
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(IST_ZONE).strftime("%Y-%m-%d %H:%M IST")


def resolve_request_app_url(request: Request | None) -> str:
    """Derive frontend base URL from Origin/Referer/X-Forwarded-Host for multi-subdomain deploys."""
    cfg = get_settings()
    if request is not None:
        origin = (request.headers.get("origin") or "").strip().rstrip("/")
        if origin.startswith(("http://", "https://")):
            return origin
        referer = (request.headers.get("referer") or "").strip()
        if referer.startswith(("http://", "https://")):
            parsed = urlparse(referer)
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
        fwd_host = (request.headers.get("x-forwarded-host") or "").strip()
        if fwd_host:
            proto = (request.headers.get("x-forwarded-proto") or "https").strip()
            return f"{proto}://{fwd_host.split(',')[0].strip()}".rstrip("/")
    return cfg.app_url.strip().rstrip("/")


def _build_email_content(email_type: str, user: User, app_url_override: str = "") -> tuple[str, str, str]:
    """Return (recipient_email, subject, body) — never includes passwords or tokens."""
    cfg = get_settings()
    app_url = (app_url_override or cfg.app_url).strip().rstrip("/")

    if email_type == "signup_welcome":
        return (
            user.email,
            "Welcome to UniTracker",
            f"Hi {user.full_name},\n\nWelcome! Our admin will contact you shortly regarding access.\n",
        )
    if email_type == "admin_new_signup":
        admin_to = cfg.admin_email.strip()
        ist_time = _format_ist(user.created_at)
        admin_link = f"{app_url}/admin" if app_url else "/admin"
        return (
            admin_to,
            "New tracker signup",
            (
                "A new user has signed up on UniTracker:\n\n"
                f"Name: {user.full_name}\n"
                f"Email: {user.email}\n"
                f"Phone: {user.phone or 'Not provided'}\n"
                f"Role: {user.role}\n"
                f"Signup Date/Time (IST): {ist_time}\n\n"
                f"Review in Admin Dashboard: {admin_link}\n"
            ),
        )
    if email_type == "access_granted":
        login_line = f"Sign in here: {app_url}/login\n" if app_url else "You can now sign in to your account.\n"
        return (
            user.email,
            "UniTracker Access Granted",
            (f"Hi {user.full_name},\n\nYour access to UniTracker has been granted.\n{login_line}"),
        )
    if email_type == "access_revoked":
        return (
            user.email,
            "UniTracker Access Removed",
            (
                f"Hi {user.full_name},\n\n"
                "Your access to UniTracker has been removed. "
                "Please contact the administrator if you have any questions.\n"
            ),
        )
    raise ValueError(f"Unsupported email_type: {email_type}")


def send_and_log_email(db: Session, email_type: str, user: User, app_url_override: str = "") -> EmailLog:
    recipient, subject, body = _build_email_content(email_type, user, app_url_override=app_url_override)
    now = datetime.now(timezone.utc)
    log = EmailLog(
        recipient_email=recipient or "(missing-recipient)",
        email_type=email_type,
        subject=subject,
        target_user_id=user.id,
        status="failed",
        error_message="",
        created_at=now,
    )
    if not recipient:
        log.error_message = "Recipient email is not configured"
        db.add(log)
        db.commit()
        db.refresh(log)
        return log

    try:
        _send_smtp_raw(recipient, subject, body)
        log.status = "sent"
        log.sent_at = datetime.now(timezone.utc)
    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)[:500]
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def resend_email_log(db: Session, log: EmailLog) -> EmailLog:
    if not log.target_user_id:
        log.error_message = "Target user no longer exists"
        db.commit()
        db.refresh(log)
        return log
    user = db.get(User, log.target_user_id)
    if not user:
        log.error_message = "Target user no longer exists"
        db.commit()
        db.refresh(log)
        return log

    recipient, subject, body = _build_email_content(log.email_type, user)
    log.recipient_email = recipient or log.recipient_email
    log.subject = subject
    try:
        if not recipient:
            raise RuntimeError("Recipient email is not configured")
        _send_smtp_raw(recipient, subject, body)
        log.status = "sent"
        log.error_message = ""
        log.sent_at = datetime.now(timezone.utc)
    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)[:500]
    db.commit()
    db.refresh(log)
    return log


def dispatch_due_reminder_emails(db: Session, ref_today: date | None = None) -> list[EmailLog]:
    """
    Send reminder emails ONLY for notifications whose scheduled date has arrived,
    skipping any notification already logged as sent (never emailed twice).
    Note: No background cron/scheduler automatically invokes this yet.
    """
    from sqlalchemy import select

    from app.models.models import Deadline, Notification, StudentProfile
    from app.services.calculations import IST_ZONE
    from app.services.tracker_builder import is_notification_due

    today_d = ref_today or datetime.now(IST_ZONE).date()
    notifs = db.scalars(select(Notification)).all()
    sent_types = set(db.scalars(select(EmailLog.email_type).where(EmailLog.status == "sent")).all())
    created_logs: list[EmailLog] = []
    for n in notifs:
        dl = db.get(Deadline, n.deadline_id)
        if not is_notification_due(n, dl, today_d):
            continue
        etype = f"reminder:{n.id}"
        if etype in sent_types:
            continue
        student = db.get(StudentProfile, n.student_id)
        if not student:
            continue
        user = db.get(User, student.owner_user_id)
        if not user or not user.email or user.approval_status != "approved":
            continue
        subject = f"UniTracker Reminder: {dl.school_name if dl else 'Deadline'}"
        body = f"Hello {user.full_name},\n\n{n.message}\n"
        now = datetime.now(timezone.utc)
        log = EmailLog(
            recipient_email=user.email,
            email_type=etype,
            subject=subject,
            target_user_id=user.id,
            status="failed",
            error_message="",
            created_at=now,
        )
        try:
            _send_smtp_raw(user.email, subject, body)
            log.status = "sent"
            log.sent_at = datetime.now(timezone.utc)
            sent_types.add(etype)
        except Exception as exc:
            log.status = "failed"
            log.error_message = str(exc)[:500]
        db.add(log)
        created_logs.append(log)
    if created_logs:
        db.commit()
    return created_logs
