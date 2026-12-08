import io

from fastapi.testclient import TestClient
from openpyxl import Workbook


def test_excel_commit_is_transactional_on_error(client: TestClient):
    r = client.post(
        "/api/auth/register",
        json={
            "email": "tx@example.com",
            "password": "Password123!",
            "full_name": "Tx User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "Tx User"}, headers=h).json()["id"]

    wb = Workbook()
    ws_m = wb.active
    assert ws_m is not None
    ws_m.title = "Milestones"
    ws_m.append(["ID", "Name", "Status"])
    ws_m.append(["M1", "Valid Milestone", "Done"])

    ws_t = wb.create_sheet("Tasks (WBS)")
    ws_t.append(["Number", "Task", "Status"])
    ws_t.append(["1.1", "Bad Task", "INVALID_STATUS"])

    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    prev = client.post(
        f"/api/students/{sid}/excel/preview",
        files={"file": ("bad.xlsx", xlsx_bytes, mime)},
        headers=h,
    )
    assert prev.status_code == 200
    assert prev.json()["can_commit"] is False
    assert len(prev.json()["errors"]) == 1

    commit = client.post(
        f"/api/students/{sid}/excel/commit",
        files={"file": ("bad.xlsx", xlsx_bytes, mime)},
        data={"duplicate_strategy": "skip"},
        headers=h,
    )
    assert commit.status_code == 400

    # Verify M1 was NOT persisted
    milestones = client.get(f"/api/students/{sid}/milestones", headers=h).json()
    assert milestones == []
