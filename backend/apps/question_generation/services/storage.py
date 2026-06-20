"""Upload/download material files to GCS or local MEDIA_ROOT fallback."""

from __future__ import annotations

import contextlib
import re
import uuid
from pathlib import Path
from typing import Any, BinaryIO, cast

from django.conf import settings


def _use_gcs() -> bool:
    return bool(getattr(settings, "GCS_BUCKET_NAME", ""))


def _gcs_client() -> Any:
    from google.cloud import storage

    project = (getattr(settings, "GOOGLE_CLOUD_PROJECT", "") or "").strip()
    if project:
        return storage.Client(project=project)
    return storage.Client()


def safe_upload_basename(filename: str) -> str:
    base = Path(str(filename)).name.strip()
    if not base or base in {".", ".."}:
        return "upload"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned or "upload"


def resolve_local_storage_path(storage_key: str) -> Path:
    if not storage_key or not str(storage_key).strip():
        raise ValueError("Invalid storage key")

    root = Path(settings.MEDIA_ROOT).resolve()
    rel = Path(storage_key)
    if rel.is_absolute():
        raise ValueError("Invalid storage key")
    if any(part == ".." for part in rel.parts):
        raise ValueError("Invalid storage key")

    full = (root / rel).resolve()
    try:
        full.relative_to(root)
    except ValueError as exc:
        raise ValueError("Invalid storage key") from exc
    return full


def upload_material_file(
    *,
    course_id: str,
    file_obj: BinaryIO,
    filename: str,
    content_type: str,
) -> tuple[str, int]:
    data = file_obj.read()
    size = len(data)
    safe_name = safe_upload_basename(filename)
    key = f"question_generation_materials/{course_id}/{uuid.uuid4().hex}_{safe_name}"

    if _use_gcs():
        client = _gcs_client()
        bucket = client.bucket(settings.GCS_BUCKET_NAME)
        blob = bucket.blob(key)
        blob.upload_from_string(data, content_type=content_type or "application/octet-stream")
        return key, size

    dest = resolve_local_storage_path(key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return key, size


def read_material_file(storage_key: str) -> bytes:
    if _use_gcs():
        client = _gcs_client()
        bucket = client.bucket(settings.GCS_BUCKET_NAME)
        blob = bucket.blob(storage_key)
        return cast("bytes", blob.download_as_bytes())

    path = resolve_local_storage_path(storage_key)
    return path.read_bytes()


def delete_material_file(storage_key: str) -> None:
    if _use_gcs():
        from google.api_core import exceptions as gcloud_exceptions

        client = _gcs_client()
        bucket = client.bucket(settings.GCS_BUCKET_NAME)
        blob = bucket.blob(storage_key)
        # Idempotent delete: object may be absent if upload never reached GCS.
        with contextlib.suppress(gcloud_exceptions.NotFound):
            blob.delete()
        return

    path = resolve_local_storage_path(storage_key)
    if path.is_file():
        path.unlink()
