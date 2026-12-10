"""Uploaded documents (clerk / manager). One file per request, raw bytes in the body.

POST /documents?name=&hint=   validate, store, hash, extract (PyMuPDF -> OCR) (201)
GET  /documents/{id}/file     download the original
GET  /samples, /samples/{f}   sample documents (none bundled)
"""
import copy
import hashlib
import re
import time
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from .. import audit
from ..config import settings
from ..deps import DB, STAFF, CurrentUser, require_roles
from ..errors import ApiError
from ..db import SessionLocal
from ..extraction import _to_iso, read_document
from ..llm_tasks import suggest_fields
from ..domain.actions import make_ctx
from ..domain.documents import register_upload
from ..models import Document, User, now_iso
from ..ocr import get_ocr_engine
from ..scanner import ScanError, get_scanner
from ..storage import get_storage
from .. import workspace_store as store
from .workspace import get_ws

router = APIRouter(tags=["documents"])
MIME = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
SIGNATURE = {"pdf": (b"%PDF-",), "png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",)}


def _doc_seq(doc_id: str) -> int:
    m = re.fullmatch(r"DOC-(\d+)", doc_id)
    if not m:
        raise ApiError(404, "File not found")
    return int(m[1])


@router.post("/documents", status_code=201)
async def upload_document(
    request: Request,
    db: DB,
    user: Annotated[User, require_roles("clerk", "manager")],
    name: Annotated[str, Query(max_length=300)] = "",
    hint: str | None = None,
):
    name = re.sub(r'[\\/:*?"<>|]', "_", name)[:200]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if not name or ext not in MIME:
        raise ApiError(400, f"{name or 'File'}: only PDF, PNG or JPG files are accepted")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > settings.max_upload_bytes:
            raise ApiError(413, f"{name}: larger than 20 MB")
    data = bytes(body)
    if not data:
        raise ApiError(400, f"{name}: file is empty")
    if not data.startswith(SIGNATURE[ext]):  # extension AND file signature must agree
        raise ApiError(400, f"{name}: not a valid {ext.upper()} file")

    try:
        threat = await run_in_threadpool(get_scanner().scan, data)
    except ScanError:
        raise ApiError(503, f"{name}: the file could not be checked for malware, so it was not accepted. Try again shortly.", "scanner_unavailable")
    if threat:
        audit.log(db, actor_id=user.id, actor_name=user.name, action="upload_rejected", entity_type="document", entity_id=name, detail=f"malware detected: {threat}")
        db.commit()
        raise ApiError(422, f"{name}: rejected, malware detected ({threat}).", "malware")
    hint = hint if hint in ("invoice", "po", "grn") else None
    sha = hashlib.sha256(data).hexdigest()
    dup = db.scalar(select(Document).where(Document.sha256 == sha).order_by(Document.seq))
    if dup and dup.extraction and not hint:  # identical file already read: reuse (OCR is slow)
        extraction, page_count = dup.extraction, dup.page_count
    else:
        vendor_rows = store.vendors(db)
        vendors = [v["name"] for v in vendor_rows]
        currencies = {v["name"]: v["currency"] for v in vendor_rows}
        def gap(text: str, dtype: str | None) -> dict:
            with SessionLocal() as llm_db:  # its own session: this runs in a worker thread
                return suggest_fields(llm_db, text, dtype, f"upload:{name}", _to_iso)

        extraction = await run_in_threadpool(read_document, data, ext, vendors, hint, get_ocr_engine(), gap, currencies)
        page_count = len(extraction.get("pages", [])) or (1 if ext != "pdf" else 0)

    doc = Document(name=name, mime=MIME[ext], size=len(data), sha256=sha, uploaded_by=user.name, page_count=page_count, extraction=extraction)
    db.add(doc)
    db.flush()  # assigns the DOC number
    doc.storage_key = f"documents/{doc.id}"
    try:
        get_storage().put(doc.storage_key, data, doc.mime)
    except Exception:
        db.rollback()
        raise ApiError(503, "The file could not be stored. Try again.")
    audit.log(db, actor_id=user.id, actor_name=user.name, action="document_upload", entity_type="document", entity_id=doc.id, detail=f"{name} ({len(data)} bytes)")
    # Register the file in the shared workspace's review list (atomically with the document row).
    ws = get_ws(db, lock=True)
    wdata = copy.deepcopy(ws.data)
    ctx = make_ctx(wdata, user.name, user.role)
    kind = hint or extraction.get("detectedType") or "invoice"
    now = int(time.time() * 1000)
    record = register_upload(ctx, doc.id, {"fileName": name, "mime": doc.mime, "size": doc.size, "sha256": sha}, kind, extraction, dup.id if dup else None, now)
    store.save(db, ws, wdata)
    db.commit()
    return {"id": doc.id, "fileName": name, "mime": doc.mime, "size": doc.size, "sha256": sha, "duplicateOf": dup.id if dup else None, "extraction": extraction,
            "document": record, "version": ws.version, "data": wdata, "toasts": ctx["toasts"]}


@router.get("/documents/{doc_id}/file")
def download_document(doc_id: str, db: DB, _u: CurrentUser, _staff=STAFF):
    doc = db.get(Document, _doc_seq(doc_id))
    data = get_storage().get(doc.storage_key) if doc else None
    if not doc or data is None:
        raise ApiError(404, "File not found")
    safe = doc.name.replace('"', "")
    # sandbox: a malicious PDF/image opened in the browser cannot run scripts against this origin
    return Response(data, media_type=doc.mime, headers={"Content-Disposition": f'inline; filename="{safe}"', "Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"})


@router.get("/samples")
def list_samples(_u: CurrentUser):
    return []


@router.get("/samples/{file}")
def get_sample(file: str, _u: CurrentUser):
    raise ApiError(404, "No sample documents are bundled")
