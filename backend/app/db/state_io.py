"""Write the whole workspace state into the tables, and read it back.

Used by the seed, the demo reset and the command endpoints (load the state, apply the action, save it in one
transaction), and by the round-trip test that proves the tables hold everything the app needs.
"""

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, selectinload

from app.db.base import Base
from app.db.convert import (
    audit_from_row,
    document_from_row,
    feed_from_row,
    grn_from_row,
    notification_from_row,
    po_from_row,
    settings_from_rows,
    thread_from_row,
    vendor_from_row,
)
from app.engine.models import Invoice, Settings
from app.engine.state import (
    AppState,
    Catalog,
    Counters,
    History,
    KpiSnapshot,
    NewInvoiceTemplate,
    VendorMeta,
)
from app.models import (
    AgentSettingsRow,
    AuditEntryRow,
    CounterRow,
    DemoInvoiceTemplateRow,
    DocumentRow,
    EmailTemplateRow,
    FeedItemRow,
    GoodsReceiptLineRow,
    GoodsReceiptRow,
    InvoiceLineRow,
    InvoiceRow,
    MessageRow,
    NotificationRow,
    PurchaseOrderLineRow,
    PurchaseOrderRow,
    ReportBaselineRow,
    ThreadRow,
    VendorRow,
)

COUNTER_NAMES = {"invoice": "invoice", "po": "po", "grn": "grn", "cn": "cn", "new_tpl": "newTpl", "doc": "doc"}


# Tables that are not part of the workspace state: saving the state leaves them alone.
NOT_STATE = {"idempotency_keys", "workspace_revision", "alembic_version"}


def clear_all(session: Session) -> None:
    """Delete every workspace row (children first) before the state is written again."""
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in NOT_STATE:
            session.execute(table.delete())


# ---- write -------------------------------------------------------------------------------------------------


def save_state(session: Session, s: AppState) -> None:
    """Replace the database content with ``s``. The caller commits."""
    clear_all(session)
    session.flush()
    for v in s.vendors.values():
        session.add(vendor_row(s, v))
    session.flush()  # vendors first: purchase orders, invoices and documents refer to them
    for i, t in enumerate(s.catalog.new_invoice_templates):
        session.add(DemoInvoiceTemplateRow(position=i, vendor_id=t.v, tax_rate=t.tax, requester=t.req, lines=t.lines))
    for po in s.pos.values():
        session.add(po_row(po))
    for po_no, grn in s.grns.items():
        session.add(grn_row(po_no, grn))
    for inv in s.invoices.values():
        session.add(invoice_row(inv))
    session.flush()  # invoices before threads
    for pos, t in enumerate(s.threads):
        session.add(thread_row(pos, t))
    for pos, d in enumerate(s.documents):
        session.add(document_row(pos, d))
    for pos, a in enumerate(s.audit):
        session.add(audit_row(pos, a))
    for pos, f in enumerate(s.feed):
        session.add(FeedItemRow(position=pos, **f.model_dump()))
    for pos, n in enumerate(s.notifications):
        session.add(NotificationRow(position=pos, **n.model_dump()))
    for row in settings_rows(s):
        session.add(row)
    session.flush()


def save_changes(session: Session, before: dict, s: AppState) -> None:
    """Write only what changed since ``before`` (``to_json()`` of the state as it was loaded). The caller commits.

    The same rows as ``save_state`` (tests/test_db.py checks that loading gives back exactly ``s``), but a command
    usually touches one invoice, a thread and a few log entries, so this writes a handful of rows instead of all of
    them. Changed rows are updated in place (``merge``: threads refer to invoices, so an invoice cannot be deleted and
    re-inserted); child lines and messages follow (delete-orphan). Suppliers and the demo catalog change rarely
    (a new supplier from an upload): then everything is written again.
    """
    after = s.to_json()
    if before["vendors"] != after["vendors"] or before["catalog"] != after["catalog"]:
        save_state(session, s)
        return

    def replace(model, k, row) -> None:
        # Child lines/messages have unique (parent, line_no) keys: delete the old ones before merge inserts new ones.
        old = session.get(model, k)
        for rel in inspect(model).relationships:
            if rel.cascade.delete_orphan:
                setattr(old, rel.key, [])
        session.flush()
        session.merge(row)

    def keyed(model, key: str, build) -> None:
        old, new = before[key], after[key]
        for k in old.keys() - new.keys():
            session.delete(session.get(model, k))
        for k, v in new.items():
            if k not in old:
                session.add(build(k))
            elif old[k] != v:
                replace(model, k, build(k))

    def listed(model, key: str, build) -> None:
        old = {x["id"]: (i, x) for i, x in enumerate(before[key])}
        new = {x["id"]: (i, x) for i, x in enumerate(after[key])}
        items = getattr(s, key)
        for k in old.keys() - new.keys():
            session.delete(session.get(model, k))
        for k, (i, x) in new.items():
            if k not in old:
                session.add(build(i, items[i]))
            elif old[k] != (i, x):
                replace(model, k, build(i, items[i]))

    keyed(PurchaseOrderRow, "pos", lambda k: po_row(s.pos[k]))
    keyed(GoodsReceiptRow, "grns", lambda k: grn_row(k, s.grns[k]))
    keyed(InvoiceRow, "invoices", lambda k: invoice_row(s.invoices[k]))
    session.flush()  # invoices before threads
    listed(ThreadRow, "threads", thread_row)
    listed(DocumentRow, "documents", document_row)
    listed(AuditEntryRow, "audit", audit_row)
    listed(FeedItemRow, "feed", lambda i, f: FeedItemRow(position=i, **f.model_dump()))
    listed(NotificationRow, "notifications", lambda i, n: NotificationRow(position=i, **n.model_dump()))
    if any(before[k] != after[k] for k in ("settings", "counters", "history", "yesterday")):
        for row in settings_rows(s):
            session.merge(row)
    session.flush()


# ---- rows ----------------------------------------------------------------------------------------------------


def vendor_row(s: AppState, v) -> VendorRow:
    meta = s.catalog.vendor_meta.get(v.id)
    return VendorRow(
        id=v.id,
        name=v.name,
        currency=v.currency,
        contact=v.contact,
        email=v.email,
        country=v.country,
        address=v.address,
        ref_prefix=v.ref_prefix,
        default_tax_rate=meta.tax if meta else None,
        default_terms=meta.terms if meta else None,
        default_requester=meta.requester if meta else None,
    )


def po_row(po) -> PurchaseOrderRow:
    return PurchaseOrderRow(
        no=po.no,
        vendor_id=po.vendor_id,
        requester=po.requester,
        created_at=po.created_at,
        lines=[
            PurchaseOrderLineRow(line_no=n, description=ln.description, qty=ln.qty, unit_price=ln.unit_price)
            for n, ln in enumerate(po.lines, 1)
        ],
    )


def grn_row(po_no: str, grn) -> GoodsReceiptRow:
    return GoodsReceiptRow(
        po_no=po_no,
        no=grn.no,
        received_at=grn.received_at,
        posted_by=grn.posted_by,
        lines=[
            GoodsReceiptLineRow(line_no=n, description=ln.description, qty_received=ln.qty_received)
            for n, ln in enumerate(grn.lines, 1)
        ],
    )


def thread_row(pos: int, t) -> ThreadRow:
    return ThreadRow(
        id=t.id,
        position=pos,
        invoice_id=t.invoice_id,
        counterpart_name=t.counterpart_name,
        counterpart_email=t.counterpart_email,
        counterpart_type=t.counterpart_type,
        subject=t.subject,
        status=t.status,
        unread=t.unread,
        last_outbound_at=t.last_outbound_at,
        messages=[MessageRow(position=n, **m.model_dump(exclude={"messages"})) for n, m in enumerate(t.messages)],
    )


def document_row(pos: int, d) -> DocumentRow:
    return DocumentRow(position=pos, extraction=d.extraction.to_json(), **d.model_dump(exclude={"extraction"}))


def audit_row(pos: int, a) -> AuditEntryRow:
    return AuditEntryRow(
        id=a.id,
        position=pos,
        subject_id=a.invoice_id,
        actor=a.actor,
        role=a.role,
        timestamp=a.timestamp,
        action=a.action,
        reason=a.reason,
        outcome=a.outcome,
    )


def settings_rows(s: AppState) -> list:
    """The single-row and small tables: agent settings, templates, counters, report baselines."""
    st = s.settings
    rows: list = [
        AgentSettingsRow(
            id=1,
            price_tol_pct=st.price_tol_pct,
            price_tol_amt=st.price_tol_amt,
            qty_tol_pct=st.qty_tol_pct,
            auto_approve_under=st.auto_approve_under,
            manager_threshold=st.manager_threshold,
            dup_sensitivity=st.dup_sensitivity,
            follow_up_hours=st.follow_up_hours,
            autonomy=st.autonomy,
        )
    ]
    rows += [
        EmailTemplateRow(key=key, name=tpl.name, subject=tpl.subject, body=tpl.body)
        for key, tpl in st.templates.items()
    ]
    rows += [CounterRow(name=name, value=getattr(s.counters, attr)) for attr, name in COUNTER_NAMES.items()]
    rows.append(ReportBaselineRow(key="history", value=s.history.to_json()))
    rows.append(ReportBaselineRow(key="yesterday", value=s.yesterday.to_json()))
    return rows


def invoice_row(inv: Invoice) -> InvoiceRow:
    cn = inv.credit_note
    return InvoiceRow(
        id=inv.id,
        vendor_id=inv.vendor_id,
        vendor_ref=inv.vendor_ref,
        currency=inv.currency,
        invoice_date=inv.invoice_date,
        received_at=inv.received_at,
        due_date=inv.due_date,
        terms=inv.terms,
        po_no=inv.po_no,
        requester=inv.requester,
        tax_rate=inv.tax_rate,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        extraction_confidence=inv.extraction_confidence,
        status=inv.status,
        approval=inv.approval,
        approved_at=inv.approved_at,
        approved_by=inv.approved_by,
        exception_type=inv.exception_type,
        had_exception=inv.had_exception,
        escalated=inv.escalated,
        escalated_by=inv.escalated_by,
        escalation_note=inv.escalation_note,
        awaiting_reply=inv.awaiting_reply,
        manual_review=inv.manual_review,
        hold_reason=inv.hold_reason,
        held_by=inv.held_by,
        duplicate_of=inv.duplicate_of,
        not_duplicate=inv.not_duplicate,
        human_locked=inv.human_locked,
        resolution=inv.resolution,
        resolved_at=inv.resolved_at,
        credit_note_no=cn.no if cn else None,
        credit_note_amount=cn.amount if cn else None,
        credit_note_recorded_at=cn.recorded_at if cn else None,
        draft=inv.draft.to_json() if inv.draft else None,
        # keep explicit nulls: the classification has required nullable fields (exceptionType, draftEmail)
        classification=inv.cls.model_dump(by_alias=True) if inv.cls else None,
        milestones=dict(inv.milestones),
        lines=[
            InvoiceLineRow(id=ln.id, line_no=n, description=ln.description, qty=ln.qty, unit_price=ln.unit_price)
            for n, ln in enumerate(inv.lines, 1)
        ],
    )


# ---- read --------------------------------------------------------------------------------------------------


def invoice_from_row(r: InvoiceRow) -> Invoice:
    credit_note = (
        {"no": r.credit_note_no, "amount": r.credit_note_amount, "recordedAt": r.credit_note_recorded_at}
        if r.credit_note_no
        else None
    )
    return Invoice(
        id=r.id,
        vendor_id=r.vendor_id,
        vendor_ref=r.vendor_ref,
        currency=r.currency,
        invoice_date=r.invoice_date,
        received_at=r.received_at,
        due_date=r.due_date,
        terms=r.terms,
        po_no=r.po_no,
        requester=r.requester,
        lines=[
            {"id": ln.id, "description": ln.description, "qty": ln.qty, "unitPrice": ln.unit_price} for ln in r.lines
        ],
        tax_rate=r.tax_rate,
        subtotal=r.subtotal,
        tax=r.tax,
        total=r.total,
        extraction_confidence=r.extraction_confidence,
        status=r.status,
        approval=r.approval,
        approved_at=r.approved_at,
        approved_by=r.approved_by,
        exception_type=r.exception_type,
        had_exception=r.had_exception,
        escalated=r.escalated,
        escalated_by=r.escalated_by,
        escalation_note=r.escalation_note,
        awaiting_reply=r.awaiting_reply,
        manual_review=r.manual_review,
        hold_reason=r.hold_reason,
        held_by=r.held_by,
        duplicate_of=r.duplicate_of,
        not_duplicate=r.not_duplicate,
        human_locked=r.human_locked,
        resolution=r.resolution,
        resolved_at=r.resolved_at,
        credit_note=credit_note,
        draft=r.draft,
        cls=r.classification,
        milestones=r.milestones or {},
    )


def load_catalog(session: Session) -> Catalog:
    """Reference data for creating invoices: supplier defaults and the demo "Process new invoice" templates."""
    vendor_meta = {
        v.id: VendorMeta(tax=v.default_tax_rate, terms=v.default_terms, requester=v.default_requester)
        for v in session.scalars(select(VendorRow).order_by(VendorRow.name))
        if v.default_terms is not None
    }
    templates = [
        NewInvoiceTemplate(v=t.vendor_id, lines=t.lines, tax=t.tax_rate, req=t.requester)
        for t in session.scalars(select(DemoInvoiceTemplateRow).order_by(DemoInvoiceTemplateRow.position))
    ]
    return Catalog(vendor_meta=vendor_meta, new_invoice_templates=templates)


def load_settings(session: Session) -> Settings:
    return settings_from_rows(session.get(AgentSettingsRow, 1), list(session.scalars(select(EmailTemplateRow))))


def load_state(session: Session) -> AppState:
    """Read the whole workspace state from the tables."""
    vendors = {v.id: vendor_from_row(v) for v in session.scalars(select(VendorRow).order_by(VendorRow.name))}
    pos = {
        p.no: po_from_row(p)
        for p in session.scalars(
            select(PurchaseOrderRow)
            .options(selectinload(PurchaseOrderRow.lines))
            .order_by(PurchaseOrderRow.created_at, PurchaseOrderRow.no)
        )
    }
    grns = {
        g.po_no: grn_from_row(g)
        for g in session.scalars(
            select(GoodsReceiptRow).options(selectinload(GoodsReceiptRow.lines)).order_by(GoodsReceiptRow.po_no)
        )
    }
    invoices = {
        r.id: invoice_from_row(r)
        for r in session.scalars(
            # Creation order (ids are sequential), as in the frontend state: some actions depend on it.
            select(InvoiceRow).options(selectinload(InvoiceRow.lines)).order_by(InvoiceRow.id)
        )
    }
    threads = [
        thread_from_row(t)
        for t in session.scalars(
            select(ThreadRow).options(selectinload(ThreadRow.messages)).order_by(ThreadRow.position)
        )
    ]
    documents = [document_from_row(d) for d in session.scalars(select(DocumentRow).order_by(DocumentRow.position))]
    audit = [audit_from_row(a) for a in session.scalars(select(AuditEntryRow).order_by(AuditEntryRow.position))]
    feed = [feed_from_row(f) for f in session.scalars(select(FeedItemRow).order_by(FeedItemRow.position))]
    notifications = [
        notification_from_row(n) for n in session.scalars(select(NotificationRow).order_by(NotificationRow.position))
    ]
    counter_rows = {c.name: c.value for c in session.scalars(select(CounterRow))}
    baselines = {b.key: b.value for b in session.scalars(select(ReportBaselineRow))}

    return AppState(
        vendors=vendors,
        catalog=load_catalog(session),
        invoices=invoices,
        pos=pos,
        grns=grns,
        threads=threads,
        documents=documents,
        audit=audit,
        feed=feed,
        notifications=notifications,
        settings=load_settings(session),
        history=History.model_validate(baselines["history"]),
        yesterday=KpiSnapshot.model_validate(baselines["yesterday"]),
        counters=Counters(**{attr: counter_rows[name] for attr, name in COUNTER_NAMES.items()}),
    )
