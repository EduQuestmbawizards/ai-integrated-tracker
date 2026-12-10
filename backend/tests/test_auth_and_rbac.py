from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import login_rate_limiter
from app.models.models import StudentAccess, User


def _register_and_csrf(client: TestClient, email: str, password: str, name: str, role: str = "Student"):
    res = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "phone": "+15551234567",
            "password": password,
            "full_name": name,
            "role": role,
        },
    )
    return res


def _approve_and_login(
    client: TestClient, db_session: Session, email: str, password: str, name: str, role: str = "Student"
):
    reg = _register_and_csrf(client, email, password, name, role=role)
    assert reg.status_code == 201, reg.text
    user = db_session.scalar(select(User).where(User.email == email.lower()))
    assert user is not None
    user.approval_status = "approved"
    db_session.commit()
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_register_rejects_admin_role(client: TestClient):
    res = _register_and_csrf(client, "admin@example.com", "Password123!", "Bad Admin", role="Admin")
    assert res.status_code == 422


def test_register_login_csrf_and_me(client: TestClient, db_session: Session):
    res = _approve_and_login(client, db_session, "student1@example.com", "Password123!", "Student One")
    assert res.status_code == 200
    csrf = res.json()["csrf_token"]
    assert res.json()["user"]["role"] == "Student"

    # GET /me works with cookie
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "student1@example.com"

    # State-changing POST without X-CSRF-Token fails with 403
    no_csrf = client.post("/api/students", json={"full_name": "Student One"})
    assert no_csrf.status_code == 403

    # With X-CSRF-Token it succeeds
    created = client.post(
        "/api/students",
        json={"full_name": "Student One", "year_one_net_price_target": 45000},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    assert created.json()["year_one_net_price_target"] == 45000


def test_login_rate_limit(client: TestClient, db_session: Session):
    _approve_and_login(client, db_session, "ratelimit@example.com", "Password123!", "Rate User")
    client.post("/api/auth/logout")
    login_rate_limiter.clear_all()

    for _ in range(5):
        r = client.post(
            "/api/auth/login",
            json={"email": "ratelimit@example.com", "password": "WrongPassword!"},
        )
        assert r.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"email": "ratelimit@example.com", "password": "Password123!"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_cross_student_isolation_and_invite_flow(client: TestClient, db_session: Session):
    # Student 1 creates profile
    r1 = _approve_and_login(client, db_session, "s1@example.com", "Password123!", "S1")
    csrf1 = r1.json()["csrf_token"]
    s1 = client.post(
        "/api/students",
        json={"full_name": "S1 Profile"},
        headers={"X-CSRF-Token": csrf1},
    ).json()
    student_id = s1["id"]

    # Student 1 invites parent@example.com
    inv = client.post(
        f"/api/students/{student_id}/invites",
        json={"invited_email": "parent@example.com", "role": "Parent", "owner_code": "M"},
        headers={"X-CSRF-Token": csrf1},
    )
    assert inv.status_code == 201
    raw_token = inv.json()["invite_token"]

    # Token is hashed in DB, not stored raw
    acc = db_session.scalar(select(StudentAccess).where(StudentAccess.id == inv.json()["id"]))
    assert acc is not None
    assert acc.token_hash is not None
    assert acc.token_hash != raw_token

    # Stranger cannot read S1's profile
    client.post("/api/auth/logout")
    r_stranger = _approve_and_login(client, db_session, "stranger@example.com", "Password123!", "Stranger")
    csrf_stranger = r_stranger.json()["csrf_token"]
    assert client.get(f"/api/students/{student_id}").status_code == 403

    # Stranger cannot accept parent's invite token (email-bound)
    bad_accept = client.post(
        "/api/invites/accept",
        json={"token": raw_token},
        headers={"X-CSRF-Token": csrf_stranger},
    )
    assert bad_accept.status_code == 403

    # Parent registers and accepts invite
    client.post("/api/auth/logout")
    r_parent = _approve_and_login(
        client, db_session, "parent@example.com", "Password123!", "Parent", role="Parent"
    )
    csrf_parent = r_parent.json()["csrf_token"]
    ok_accept = client.post(
        "/api/invites/accept",
        json={"token": raw_token},
        headers={"X-CSRF-Token": csrf_parent},
    )
    assert ok_accept.status_code == 200
    assert ok_accept.json()["status"] == "Active"

    # Single-use: reusing token fails
    reuse = client.post(
        "/api/invites/accept",
        json={"token": raw_token},
        headers={"X-CSRF-Token": csrf_parent},
    )
    assert reuse.status_code == 404

    # Parent can read student profile, but cannot PATCH student profile (MANAGE_ACCESS)
    assert client.get(f"/api/students/{student_id}").status_code == 200
    patch_res = client.patch(
        f"/api/students/{student_id}",
        json={"full_name": "Hacked"},
        headers={"X-CSRF-Token": csrf_parent},
    )
    assert patch_res.status_code == 403


def test_expired_invite_rejected(client: TestClient, db_session: Session):
    r1 = _approve_and_login(client, db_session, "s2@example.com", "Password123!", "S2")
    csrf1 = r1.json()["csrf_token"]
    s2 = client.post(
        "/api/students", json={"full_name": "S2"}, headers={"X-CSRF-Token": csrf1}
    ).json()
    inv = client.post(
        f"/api/students/{s2['id']}/invites",
        json={"invited_email": "c@example.com", "role": "Counselor", "owner_code": "C"},
        headers={"X-CSRF-Token": csrf1},
    ).json()

    acc = db_session.scalar(select(StudentAccess).where(StudentAccess.id == inv["id"]))
    assert acc is not None
    acc.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()

    client.post("/api/auth/logout")
    rc = _approve_and_login(client, db_session, "c@example.com", "Password123!", "Counselor", role="Counselor")
    res = client.post(
        "/api/invites/accept",
        json={"token": inv["invite_token"]},
        headers={"X-CSRF-Token": rc.json()["csrf_token"]},
    )
    assert res.status_code == 400
    assert "expired" in res.json()["detail"].lower()
