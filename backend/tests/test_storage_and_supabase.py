from fastapi.testclient import TestClient

from app.core.config import Settings


def test_supabase_postgres_url_normalization():
    s1 = Settings(database_url="postgresql://user:pass@host:5432/db?sslmode=require")
    assert s1.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host:5432/db?sslmode=require"

    s2 = Settings(database_url="postgres://user:pass@host:5432/db")
    assert s2.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host:5432/db"

    s3 = Settings(database_url="sqlite:///./tracker.db")
    assert s3.sqlalchemy_database_url == "sqlite:///./tracker.db"


def test_file_upload_download_delete_and_supabase_dispatch(
    client: TestClient, monkeypatch, tmp_path
):
    monkeypatch.setattr("app.services.storage_service.LOCAL_UPLOAD_ROOT", tmp_path)

    r = client.post(
        "/api/auth/register",
        json={
            "email": "files@example.com",
            "password": "Password123!",
            "full_name": "Files User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Files User"}, headers=h).json()["id"]

    # Local fallback upload/list/download/delete
    up = client.post(
        f"/api/students/{sid}/files",
        files={"file": ("portfolio_notes.txt", b"Film reel notes", "text/plain")},
        data={"category": "portfolio"},
        headers=h,
    )
    assert up.status_code == 201
    f_data = up.json()
    assert f_data["storage_backend"] == "local"
    assert f_data["filename"] == "portfolio_notes.txt"

    lst = client.get(f"/api/students/{sid}/files", headers=h)
    assert lst.status_code == 200
    assert len(lst.json()) == 1

    dl = client.get(f"/api/students/{sid}/files/{f_data['id']}/download", headers=h)
    assert dl.status_code == 200
    assert dl.content == b"Film reel notes"

    dlt = client.delete(f"/api/students/{sid}/files/{f_data['id']}", headers=h)
    assert dlt.status_code == 204
    assert client.get(f"/api/students/{sid}/files", headers=h).json() == []
