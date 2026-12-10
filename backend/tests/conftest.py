import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("AUTH_SECRET", "test-secret-key-at-least-32-characters-long")
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "AdminPass123!"
os.environ["SMTP_HOST"] = ""

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password, login_rate_limiter  # noqa: E402

get_settings.cache_clear()
from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.models import User  # noqa: E402


def register_and_login(
    client: TestClient,
    db_session: Session,
    email: str,
    password: str,
    full_name: str,
    role: str = "Student",
    phone: str = "+15551234567",
) -> dict:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "phone": phone,
            "password": password,
            "full_name": full_name,
            "role": role,
        },
    )
    assert reg.status_code == 201, reg.text
    user = db_session.query(User).filter(User.email == email.lower()).first()
    assert user is not None
    user.approval_status = "approved"
    db_session.commit()
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    return login.json()


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    db.add(
        User(
            email="admin@example.com",
            password_hash=hash_password("AdminPass123!"),
            full_name="Tracker Admin",
            phone="",
            role="Admin",
            approval_status="approved",
            is_active=True,
        )
    )
    db.commit()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    login_rate_limiter.clear_all()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    login_rate_limiter.clear_all()
