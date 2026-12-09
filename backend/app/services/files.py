"""Stored files: uploaded documents and the sample documents.

- Uploads are kept under ``AP_UPLOAD_DIR`` (default backend/data/uploads, git-ignored) as ``F-<random>.<ext>``.
  The type comes from the file's first bytes, never from its name or the browser: only PDF, PNG and JPEG are kept.
- File ids are checked against a strict pattern before any path is built, so no request can reach another file.
- Sample documents (``sample:<name>``) are served read-only from ``AP_SAMPLES_DIR``.
"""

import json
import re
import secrets
import shutil
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.core.config import get_settings
from app.documents.reader import MIME, sniff

EXT = {"pdf": "pdf", "png": "png", "jpeg": "jpg"}
_UPLOAD_ID = re.compile(r"F-[0-9a-f]{20}\.(pdf|png|jpg)")
_SAMPLE_ID = re.compile(r"sample:([A-Za-z0-9][A-Za-z0-9-]*\.(pdf|png))")  # and it must be in the manifest
MANIFEST = Path(__file__).resolve().parents[1] / "seed" / "sample_manifest.json"


class FileProblem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


@dataclass
class StoredFile:
    file_id: str
    file_name: str
    mime: str
    size: int


def clean_name(name: str | None) -> str:
    """A display name without folders or control characters."""
    name = re.split(r"[\\/]", name or "")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:160] or "upload"


def store_upload(data: bytes, file_name: str | None) -> StoredFile:
    settings = get_settings()
    if not data:
        raise FileProblem(400, "The file is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise FileProblem(413, f"The file is larger than {settings.max_upload_mb} MB")
    kind = sniff(data)
    if kind is None:
        raise FileProblem(415, "Only PDF, PNG or JPG files can be uploaded")
    folder = settings.upload_dir
    folder.mkdir(parents=True, exist_ok=True)
    file_id = f"F-{secrets.token_hex(10)}.{EXT[kind]}"
    tmp = folder / f"{file_id}.tmp"
    tmp.write_bytes(data)
    tmp.replace(folder / file_id)
    return StoredFile(file_id=file_id, file_name=clean_name(file_name), mime=MIME[kind], size=len(data))


def resolve(file_id: str) -> tuple[Path, str] | None:
    """Path and content type of an uploaded or sample file, or None (unknown id, missing file)."""
    settings = get_settings()
    if _UPLOAD_ID.fullmatch(file_id):
        path = settings.upload_dir / file_id
    elif m := _SAMPLE_ID.fullmatch(file_id):
        if m[1] not in sample_files():
            return None
        path = settings.samples_dir / m[1]
    else:
        return None
    if not path.is_file():
        return None
    kind = sniff(path.read_bytes()[:8])
    return (path, MIME[kind]) if kind else None


def clear_uploads() -> None:
    """Delete every uploaded file (the demo reset: the documents that referred to them are gone)."""
    shutil.rmtree(get_settings().upload_dir, ignore_errors=True)


@cache
def sample_manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def sample_files() -> set[str]:
    return {f["file"] for s in sample_manifest() for f in s["files"]}
