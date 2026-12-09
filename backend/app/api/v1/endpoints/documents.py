"""Documents: upload a PDF or image, review what was read, confirm it (creating the PO, goods receipt or invoice),
or discard it. Plus the stored files and the sample documents for testing.

Upload reads the file at once (text layer, then OCR if set up) and creates a document awaiting review; nothing else
is created until a person confirms the review form. Every step is audited under the document's id (DOC-0001).
"""

import hashlib
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.api.commands import IdempotencyKey, notice, send, signature
from app.api.deps import APStaff, NowDep, SessionDep
from app.core.config import get_settings
from app.documents.ocr import OcrEngine, make_engine
from app.documents.reader import read_document
from app.engine import documents as docs
from app.engine.state import AppState, DocRecord
from app.schemas.documents import (
    DiscardRequest,
    DocumentConfirmResult,
    DocumentDiscardResult,
    DocumentReview,
    ReaderInfo,
    SampleSet,
)
from app.services import commands, files, workspace
from app.services.invoices import invoice_detail

router = APIRouter()

DocStatus = Literal["needs_review", "waiting", "linked", "discarded"]
DocType = Literal["invoice", "po", "grn"]


@lru_cache
def _engine(mode: str, python: str | None, lang: str, timeout: int) -> OcrEngine | None:
    return make_engine(mode, python, lang, timeout)


def get_ocr() -> OcrEngine | None:
    """The OCR engine for scans and photos (None when OCR is off or not installed). Overridden in tests."""
    s = get_settings()
    return _engine(s.ocr_engine, s.ocr_python, s.ocr_lang, s.ocr_timeout_seconds)


OcrDep = Annotated[OcrEngine | None, Depends(get_ocr)]


def _doc(state: AppState, doc_id: str) -> DocRecord:
    return next(d for d in state.documents if d.id == doc_id)


def _review(state: AppState, doc: DocRecord, now: float, doc_type: str | None = None) -> DocumentReview:
    form = docs.initial_form(state, doc, now, doc_type)
    return DocumentReview(document=doc, form=form, checks=docs.check_form(state, doc, form))


# ---- reading ---------------------------------------------------------------------------------------------------------


@router.get("/documents", response_model=list[DocRecord], summary="List uploaded documents (newest first)")
def list_documents(
    session: SessionDep,
    _: APStaff,
    status: DocStatus | None = None,
    doc_type: Annotated[DocType | None, Query(alias="type")] = None,
) -> list[DocRecord]:
    return workspace.list_documents(session, status, doc_type)


@router.get("/documents/reader", response_model=ReaderInfo, summary="How the server reads documents (OCR on or off)")
def reader_info(ocr: OcrDep, _: APStaff) -> ReaderInfo:
    readers = ["PDF text layer (built-in)", "PDF text layer (pypdf)"]
    if ocr:
        readers.append(f"OCR ({ocr.name})")
    return ReaderInfo(
        readers=[*readers, "manual entry"],
        ocr=ocr is not None,
        ocr_engine=ocr.name if ocr else None,
        max_upload_mb=get_settings().max_upload_mb,
        accepted=["application/pdf", "image/png", "image/jpeg"],
    )


@router.get("/documents/{doc_id}", response_model=DocRecord, summary="Get one uploaded document")
def read_document_record(doc_id: str, session: SessionDep, _: APStaff) -> DocRecord:
    doc = workspace.get_document(session, doc_id)
    if doc is None:
        raise HTTPException(404, f"Document {doc_id} not found")
    return doc


@router.get("/documents/{doc_id}/file", summary="The stored file (PDF or image), for preview and download")
def read_document_file(doc_id: str, session: SessionDep, _: APStaff) -> FileResponse:
    doc = workspace.get_document(session, doc_id)
    found = files.resolve(doc.file_id) if doc else None
    if found is None:
        raise HTTPException(404, f"File of document {doc_id} not found")
    path, mime = found
    return FileResponse(
        path,
        media_type=mime,
        content_disposition_type="inline",
        filename=doc.file_name,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/documents/{doc_id}/review",
    response_model=DocumentReview,
    summary="The review form, pre-filled from what was read, with its checks",
)
def review(
    doc_id: str,
    session: SessionDep,
    now: NowDep,
    _: APStaff,
    doc_type: Annotated[DocType | None, Query(alias="type", description="Review it as another type")] = None,
) -> DocumentReview:
    state = workspace.load_workspace(session)
    doc = next((d for d in state.documents if d.id == doc_id), None)
    if doc is None:
        raise HTTPException(404, f"Document {doc_id} not found")
    return _review(state, doc, now, doc_type)


@router.post(
    "/documents/{doc_id}/checks",
    response_model=list[docs.Check],
    summary="Check a review form as it is being edited (errors block confirming); changes nothing",
)
def check(doc_id: str, form: docs.DocForm, session: SessionDep, _: APStaff) -> list[docs.Check]:
    state = workspace.load_workspace(session)
    doc = next((d for d in state.documents if d.id == doc_id), None)
    if doc is None:
        raise HTTPException(404, f"Document {doc_id} not found")
    return docs.check_form(state, doc, form)


# ---- commands --------------------------------------------------------------------------------------------------------


@router.post(
    "/documents",
    status_code=201,
    response_model=DocumentReview,
    summary="Upload a PDF, PNG or JPG: stored, read, and recorded as a document awaiting review",
)
def upload(
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
    ocr: OcrDep,
    file: Annotated[UploadFile, File(description="The document (PDF, PNG or JPG)")],
    doc_type: Annotated[DocType | None, Form(alias="type", description="Leave empty to detect it")] = None,
) -> JSONResponse:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    sig = {
        **signature(request, None),
        "sha256": hashlib.sha256(data).hexdigest(),
        "name": file.filename,
        "type": doc_type,
    }
    if replay := commands.find_replay(session, user.role, key, sig):
        return send(replay)
    try:
        stored = files.store_upload(data, file.filename)
    except files.FileProblem as e:
        raise HTTPException(e.status, e.message) from None
    extraction = read_document(data, now, ocr)  # outside the write lock: OCR can take seconds

    def act(s: AppState) -> str:
        return docs.new_doc_record(
            s,
            file_id=stored.file_id,
            file_name=stored.file_name,
            mime=stored.mime,
            size=stored.size,
            extraction=extraction,
            role=user.role,
            now=now,
            doc_type=doc_type,
        ).id

    def respond(_s: Session, state: AppState, doc_id: str) -> DocumentReview:
        return _review(state, _doc(state, doc_id), now)

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=sig,
            action=act,
            respond=respond,
            status=201,
        )
    )


@router.post(
    "/documents/{doc_id}/confirmation",
    response_model=DocumentConfirmResult,
    summary="Confirm the reviewed form: creates the PO, goods receipt or invoice (the agent decides on an invoice "
    "at once) and re-checks invoices waiting for it",
)
def confirm(
    doc_id: str,
    form: docs.DocForm,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
) -> JSONResponse:
    def respond(s: Session, state: AppState, o) -> DocumentConfirmResult:
        invoice_id = o.extra["invoiceId"]
        return DocumentConfirmResult(
            notice=notice(o),
            document=_doc(state, doc_id),
            summary=o.extra["summary"],
            rechecked=o.extra["rechecked"],
            invoice=invoice_detail(s, invoice_id, user.role, now) if invoice_id else None,
        )

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, form),
            action=lambda s: docs.confirm_document(s, doc_id, form, user.role, now),
            respond=respond,
        )
    )


@router.post("/documents/{doc_id}/discard", response_model=DocumentDiscardResult, summary="Discard a document")
def discard(
    doc_id: str,
    request: Request,
    session: SessionDep,
    now: NowDep,
    user: APStaff,
    key: IdempotencyKey,
    body: DiscardRequest | None = None,
) -> JSONResponse:
    reason = body.reason if body else ""

    def respond(_s: Session, state: AppState, o) -> DocumentDiscardResult:
        return DocumentDiscardResult(notice=notice(o), document=_doc(state, doc_id))

    return send(
        commands.run_command(
            session,
            role=user.role,
            now=now,
            idempotency_key=key,
            signature=signature(request, body),
            action=lambda s: docs.discard_document(s, doc_id, user.role, now, reason),
            respond=respond,
        )
    )


# ---- samples ---------------------------------------------------------------------------------------------------------


@router.get("/samples", response_model=list[SampleSet], summary="Sample documents for testing uploads, by scenario")
def list_samples(_: APStaff) -> list[SampleSet]:
    return [SampleSet.model_validate(s) for s in files.sample_manifest()]


@router.get("/samples/{file_name}", summary="Download one sample document")
def download_sample(file_name: str, _: APStaff) -> FileResponse:
    found = files.resolve(f"sample:{file_name}")
    if found is None:
        raise HTTPException(404, f"Sample {file_name} not found")
    path, mime = found
    return FileResponse(path, media_type=mime, filename=file_name, headers={"X-Content-Type-Options": "nosniff"})
