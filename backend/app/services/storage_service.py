from __future__ import annotations

import re
import uuid
from pathlib import Path

import httpx

from app.core.config import get_settings

LOCAL_UPLOAD_ROOT = Path("uploads")
MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB


def _safe_filename(name: str) -> str:
    base = Path(name or "file").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned or "file"


def is_supabase_storage_configured() -> bool:
    settings = get_settings()
    return bool(settings.supabase_url.strip() and settings.supabase_service_role_key.strip())


def upload_file_bytes(
    student_id: str,
    filename: str,
    content: bytes,
    content_type: str,
    category: str = "document",
) -> tuple[str, str, str]:
    """
    Upload bytes to Supabase Storage if configured, else local disk.
    Returns (storage_backend, storage_path, safe_filename).
    """
    if len(content) > MAX_FILE_BYTES:
        raise ValueError("File exceeds maximum size of 15 MB")

    safe_name = _safe_filename(filename)
    object_path = f"{student_id}/{category}/{uuid.uuid4().hex}_{safe_name}"
    settings = get_settings()

    if is_supabase_storage_configured():
        base_url = settings.supabase_url.rstrip("/")
        bucket = settings.supabase_storage_bucket
        url = f"{base_url}/storage/v1/object/{bucket}/{object_path}"
        headers = {
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "apikey": settings.supabase_service_role_key,
            "Content-Type": content_type or "application/octet-stream",
            "x-upsert": "true",
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, content=content, headers=headers)
            resp.raise_for_status()
        return "supabase", object_path, safe_name

    target = LOCAL_UPLOAD_ROOT / object_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return "local", object_path, safe_name


def download_file_bytes(storage_backend: str, storage_path: str) -> bytes:
    settings = get_settings()
    if storage_backend == "supabase":
        base_url = settings.supabase_url.rstrip("/")
        bucket = settings.supabase_storage_bucket
        url = f"{base_url}/storage/v1/object/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "apikey": settings.supabase_service_role_key,
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            return resp.content

    target = (LOCAL_UPLOAD_ROOT / storage_path).resolve()
    root = LOCAL_UPLOAD_ROOT.resolve()
    if root not in target.parents and target != root:
        raise ValueError("Invalid local storage path")
    return target.read_bytes()


def delete_stored_file(storage_backend: str, storage_path: str) -> None:
    settings = get_settings()
    if storage_backend == "supabase":
        base_url = settings.supabase_url.rstrip("/")
        bucket = settings.supabase_storage_bucket
        url = f"{base_url}/storage/v1/object/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "apikey": settings.supabase_service_role_key,
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.delete(url, headers=headers)
            if resp.status_code not in (200, 204, 404):
                resp.raise_for_status()
        return

    target = (LOCAL_UPLOAD_ROOT / storage_path).resolve()
    root = LOCAL_UPLOAD_ROOT.resolve()
    if root in target.parents and target.exists():
        target.unlink()
