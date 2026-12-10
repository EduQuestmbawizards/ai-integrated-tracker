from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import login_rate_limiter
from app.models.models import EmailLog, User


def test_signup_requires_phone_with_country_code(client: TestClient):
    missing_phone = client.post(
        "/api/auth/register",
        json={
            "email": "nophone@example.com",
            "password": "Password123!",
            "full_name": "No Phone",
            "role": "Student",
        },
    )
    assert missing_phone.status_code == 422

    bad_phone = client.post(
        "/api/auth/register",
        json={
            "email": "badphone@example.com",
            "phone": "9876543210",
            "password": "Password123!",
            "full_name": "Bad Phone",
            "role": "Student",
        },
    )
    assert bad_phone.status_code == 422


def test_pending_signup_emails_and_non_admin_blocked(
    client: TestClient, db_session: Session, monkeypatch
):
    sent_emails: list[dict[str, str]] = []

    def fake_smtp_send(to_email: str, subject: str, body: str) -> None:
        sent_emails.append({"to": to_email, "subject": subject, "body": body})

    monkeypatch.setattr("app.services.email_service._send_smtp_raw", fake_smtp_send)

    reg = client.post(
        "/api/auth/register",
        json={
            "email": "pending.student@example.com",
            "phone": "+919876543210",
            "password": "Password123!",
            "full_name": "Pending Student",
            "role": "Student",
        },
        headers={"Origin": "https://sub2.eduquest.in"},
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["message"] == "Welcome! Our admin will contact you shortly regarding access."
    assert body["user"]["approval_status"] == "pending"
    assert body["user"]["phone"] == "+919876543210"
    assert body["csrf_token"] == ""

    # Pending user cannot login or call protected endpoints
    login_pending = client.post(
        "/api/auth/login",
        json={"email": "pending.student@example.com", "password": "Password123!"},
    )
    assert login_pending.status_code == 403
    assert "welcome!" in login_pending.json()["detail"].lower()

    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/students").status_code == 401

    # Verify both signup emails fired without leaking passwords/tokens
    assert len(sent_emails) == 2
    by_to = {e["to"]: e for e in sent_emails}
    assert "pending.student@example.com" in by_to
    assert "admin@example.com" in by_to
    assert (
        "Welcome! Our admin will contact you shortly regarding access."
        in by_to["pending.student@example.com"]["body"]
    )
    assert "New tracker signup" in by_to["admin@example.com"]["subject"]
    assert "+919876543210" in by_to["admin@example.com"]["body"]
    assert "https://sub2.eduquest.in/admin" in by_to["admin@example.com"]["body"]
    assert "Password123!" not in by_to["pending.student@example.com"]["body"]
    assert "Password123!" not in by_to["admin@example.com"]["body"]

    # Non-admin approved student cannot access admin endpoints
    user = db_session.scalar(select(User).where(User.email == "pending.student@example.com"))
    assert user is not None
    user.approval_status = "approved"
    db_session.commit()

    ok_login = client.post(
        "/api/auth/login",
        json={"email": "pending.student@example.com", "password": "Password123!"},
    )
    assert ok_login.status_code == 200
    assert client.get("/api/admin/students").status_code == 403
    assert client.get("/api/admin/audit-logs").status_code == 403
    assert client.get("/api/admin/email-logs").status_code == 403
    assert (
        client.post(
            f"/api/admin/students/{user.id}/grant",
            headers={"X-CSRF-Token": ok_login.json()["csrf_token"]},
        ).status_code
        == 403
    )


def test_admin_grant_revoke_cascade_and_smtp_failure_resend(
    client: TestClient, db_session: Session, monkeypatch
):
    sent_emails: list[dict[str, str]] = []
    smtp_should_fail = {"flag": False}

    def fake_smtp_send(to_email: str, subject: str, body: str) -> None:
        if smtp_should_fail["flag"]:
            raise RuntimeError("SMTP connection refused")
        sent_emails.append({"to": to_email, "subject": subject, "body": body})

    monkeypatch.setattr("app.services.email_service._send_smtp_raw", fake_smtp_send)

    # 1. Student and Parent register (pending)
    reg_s = client.post(
        "/api/auth/register",
        json={
            "email": "student.flow@example.com",
            "phone": "+919811112222",
            "password": "Password123!",
            "full_name": "Flow Student",
            "role": "Student",
        },
    )
    assert reg_s.status_code == 201
    student_user_id = reg_s.json()["user"]["id"]

    reg_p = client.post(
        "/api/auth/register",
        json={
            "email": "parent.flow@example.com",
            "phone": "+919833334444",
            "password": "Password123!",
            "full_name": "Flow Parent",
            "role": "Parent",
        },
    )
    assert reg_p.status_code == 201
    parent_user_id = reg_p.json()["user"]["id"]

    # 2. Admin logs in using ADMIN_EMAIL / ADMIN_PASSWORD from env
    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123!"},
    )
    assert admin_login.status_code == 200
    assert admin_login.json()["user"]["role"] == "Admin"
    admin_headers = {"X-CSRF-Token": admin_login.json()["csrf_token"]}

    # Search & filter pending students
    pending_list = client.get("/api/admin/students?status=pending&q=Flow").json()
    assert len(pending_list) == 2

    # 3. Admin grants access to both Student and Parent
    grant_s = client.post(f"/api/admin/students/{student_user_id}/grant", headers=admin_headers)
    assert grant_s.status_code == 200
    assert grant_s.json()["approval_status"] == "approved"
    assert grant_s.json()["email_status"] == "sent"

    grant_p = client.post(f"/api/admin/students/{parent_user_id}/grant", headers=admin_headers)
    assert grant_p.status_code == 200
    assert grant_p.json()["approval_status"] == "approved"

    # 4. Student logs in, creates profile + college, invites Parent
    client.post("/api/auth/logout")
    s_login = client.post(
        "/api/auth/login",
        json={"email": "student.flow@example.com", "password": "Password123!"},
    )
    assert s_login.status_code == 200
    s_headers = {"X-CSRF-Token": s_login.json()["csrf_token"]}
    profile = client.post(
        "/api/students",
        json={"full_name": "Flow Student", "target_country": "USA", "target_course": "CS"},
        headers=s_headers,
    ).json()
    sid = profile["id"]
    client.post(
        f"/api/students/{sid}/colleges",
        json={"canonical_name": "USC", "short_name": "USC", "country": "USA", "official_domain": "usc.edu"},
        headers=s_headers,
    )
    inv = client.post(
        f"/api/students/{sid}/invites",
        json={"invited_email": "parent.flow@example.com", "role": "Parent", "owner_code": "M"},
        headers=s_headers,
    ).json()

    # Parent accepts invite and can view student profile
    client.post("/api/auth/logout")
    p_login = client.post(
        "/api/auth/login",
        json={"email": "parent.flow@example.com", "password": "Password123!"},
    )
    assert p_login.status_code == 200
    p_headers = {"X-CSRF-Token": p_login.json()["csrf_token"]}
    assert (
        client.post(
            "/api/invites/accept",
            json={"token": inv["invite_token"]},
            headers=p_headers,
        ).status_code
        == 200
    )
    assert client.get(f"/api/students/{sid}").status_code == 200

    # 5. Admin inspects read-only detail & revokes student while SMTP fails
    client.post("/api/auth/logout")
    admin_login2 = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123!"},
    )
    admin_headers2 = {"X-CSRF-Token": admin_login2.json()["csrf_token"]}

    detail = client.get(f"/api/admin/students/{student_user_id}").json()
    assert detail["user"]["email"] == "student.flow@example.com"
    assert len(detail["profiles"]) == 1
    assert detail["profiles"][0]["colleges"][0]["canonical_name"] == "USC"

    smtp_should_fail["flag"] = True
    revoke_s = client.post(f"/api/admin/students/{student_user_id}/revoke", headers=admin_headers2)
    assert revoke_s.status_code == 200
    assert revoke_s.json()["approval_status"] == "revoked"
    assert revoke_s.json()["email_status"] == "failed"
    assert "SMTP connection refused" in revoke_s.json()["email_error"]

    # Audit log has grant & revoke records
    audits = client.get("/api/admin/audit-logs").json()
    actions = {(a["action"], a["target_email"]) for a in audits}
    assert ("grant", "student.flow@example.com") in actions
    assert ("revoke", "student.flow@example.com") in actions

    # Failed email logged and can be resent once SMTP recovers
    failed_log = db_session.scalar(
        select(EmailLog).where(
            EmailLog.recipient_email == "student.flow@example.com",
            EmailLog.status == "failed",
        )
    )
    assert failed_log is not None
    smtp_should_fail["flag"] = False
    resend_res = client.post(
        f"/api/admin/email-logs/{failed_log.id}/resend", headers=admin_headers2
    )
    assert resend_res.status_code == 200
    assert resend_res.json()["status"] == "sent"

    # 6. Linked Parent loses access immediately when student is revoked
    client.post("/api/auth/logout")
    client.post(
        "/api/auth/login",
        json={"email": "parent.flow@example.com", "password": "Password123!"},
    )
    assert client.get(f"/api/students/{sid}").status_code == 403
    assert client.get("/api/students").json() == []

    # Revoked student cannot login
    client.post("/api/auth/logout")
    login_rate_limiter.clear_all()
    revoked_login = client.post(
        "/api/auth/login",
        json={"email": "student.flow@example.com", "password": "Password123!"},
    )
    assert revoked_login.status_code == 403

    # 7. Non-admin cannot delete a user; Admin can delete student & all tracker/signup data
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "parent.flow@example.com", "password": "Password123!"},
        ).status_code
        == 200
    )
    p_csrf = client.get("/api/auth/me")
    assert p_csrf.status_code == 200
    del_forbidden = client.delete(f"/api/admin/students/{student_user_id}")
    assert del_forbidden.status_code in (401, 403)

    client.post("/api/auth/logout")
    login_rate_limiter.clear_all()
    admin_login3 = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123!"},
    )
    assert admin_login3.status_code == 200
    admin_h3 = {"X-CSRF-Token": admin_login3.json()["csrf_token"]}

    del_res = client.delete(f"/api/admin/students/{student_user_id}", headers=admin_h3)
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert client.get(f"/api/admin/students/{student_user_id}").status_code == 404
    assert db_session.get(User, student_user_id) is None
