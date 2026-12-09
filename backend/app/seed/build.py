"""Seed builder: turns the demo data into the initial workspace state, running the real agent on every invoice
so seeded history and live actions agree. Ported from frontend/tests/support/buildSeed.ts; proven identical by
tests/test_seed_parity.py.
"""

import copy

from app.engine.agent import (
    AGENT,
    AP_MAILBOX,
    AP_SENDER,
    USERS,
    add_feed,
    build_lines,
    compute_kpis,
    log_audit,
    net_days,
    notify,
    now_ms,
    requester_actor,
    run_agent,
    supplier_actor,
    totals,
    uid,
    user_actor,
)
from app.engine.defaults import PEOPLE, default_settings
from app.engine.format import DAY, HOUR, fmt_money
from app.engine.models import CreditNote, GoodsReceipt, GRNLine, Invoice, POLine, PurchaseOrder, Vendor
from app.engine.numbers import js_str
from app.engine.state import (
    AppState,
    Catalog,
    Counters,
    DocRecord,
    Extraction,
    History,
    KpiSnapshot,
    Message,
    NewInvoiceTemplate,
    Thread,
    VendorMeta,
)
from app.seed.data import (
    COUNTERS,
    HISTORY,
    INVOICE_SPECS,
    NEW_INVOICE_TEMPLATES,
    SEEDED_UPLOADS,
    VENDOR_META,
    VENDORS,
)

MIN = 60_000


def ref_for(prefix: str, n: int) -> str:
    return f"{prefix}{40000 + (n * 7919) % 9000}"


def _seed_doc(s: AppState, file: str, uploaded_at: float, by: str, source: str, doc_type: str) -> DocRecord:
    sample = SEEDED_UPLOADS[file]
    doc = DocRecord(
        id=f"DOC-{s.counters.doc:04d}",
        type=doc_type,
        file_id=f"sample:{file}",
        file_name=file,
        mime="application/pdf" if file.endswith(".pdf") else "image/png",
        size=sample["size"],
        source=source,
        uploaded_by=by,
        uploaded_at=uploaded_at,
        status="needs_review",
        extraction=Extraction.model_validate(copy.deepcopy(sample["extraction"])),
    )
    s.counters.doc += 1
    s.documents.append(doc)
    return doc


def _empty_state() -> AppState:
    return AppState(
        vendors={v["id"]: Vendor.model_validate(v) for v in VENDORS},
        catalog=Catalog(
            vendor_meta={k: VendorMeta.model_validate(m) for k, m in VENDOR_META.items()},
            new_invoice_templates=[NewInvoiceTemplate.model_validate(copy.deepcopy(t)) for t in NEW_INVOICE_TEMPLATES],
        ),
        invoices={},
        pos={},
        grns={},
        threads=[],
        documents=[],
        audit=[],
        feed=[],
        notifications=[],
        settings=default_settings(),
        history=History.model_validate(copy.deepcopy(HISTORY)),
        yesterday=KpiSnapshot(auto_matched_pct=0, open_exceptions=0, avg_days=0, duplicates=0),
        counters=Counters.model_validate(COUNTERS),
    )


def build_initial_state(now: float | None = None) -> AppState:
    now = now_ms() if now is None else now
    s = _empty_state()

    # --- POs and GRNs ---------------------------------------------------------------------------------------
    grn_count = sum(1 for sp in INVOICE_SPECS if not sp.no_po and not sp.no_grn and not sp.same_po_as)
    grn_no = 5530 - grn_count
    po_no = 7741
    po_of: dict[int, str] = {}
    for sp in INVOICE_SPECS:
        if sp.no_po:
            continue
        if sp.same_po_as:
            po_of[sp.n] = po_of[sp.same_po_as]
            continue
        received_at = now - sp.h * HOUR
        meta = VENDOR_META[sp.v]
        po = PurchaseOrder(
            no=f"PO-{po_no}",
            vendor_id=sp.v,
            requester=sp.req or meta["requester"],
            created_at=received_at - 14 * DAY,
            lines=[
                POLine(description=ln[0], qty=ln[1], unit_price=ln[3] if _at(ln, 3) is not None else ln[2])
                for ln in sp.lines
            ],
        )
        po_no += 1
        s.pos[po.no] = po
        po_of[sp.n] = po.no
        if not sp.no_grn:
            s.grns[po.no] = GoodsReceipt(
                no=f"GRN-{grn_no}",
                po_no=po.no,
                received_at=received_at - 20 * HOUR,
                posted_by="Warehouse (SAP MIGO)",
                lines=[
                    GRNLine(description=ln[0], qty_received=ln[4] if _at(ln, 4) is not None else ln[1])
                    for ln in sp.lines
                ],
            )
            grn_no += 1

    # --- Invoices -----------------------------------------------------------------------------------------
    inv_date_of: dict[int, float] = {}
    for sp in INVOICE_SPECS:
        v = s.vendors[sp.v]
        meta = VENDOR_META[sp.v]
        inv_id = f"INV-{sp.n}"
        received_at = now - sp.h * HOUR
        lines = build_lines(inv_id, sp.lines)
        t = totals(lines, meta["tax"])
        if sp.inv_date_as:
            invoice_date = inv_date_of[sp.inv_date_as]
        else:
            invoice_date = received_at - (sp.inv_days if sp.inv_days is not None else (sp.n % 3) + 1) * DAY
        inv_date_of[sp.n] = invoice_date
        inv = Invoice(
            id=inv_id,
            vendor_id=sp.v,
            vendor_ref=sp.ref or ref_for(v.ref_prefix, sp.n),
            currency=v.currency,
            invoice_date=invoice_date,
            received_at=received_at,
            due_date=invoice_date + net_days(meta["terms"]) * DAY,
            terms=meta["terms"],
            po_no=None if sp.no_po else po_of[sp.n],
            requester=sp.req or meta["requester"],
            lines=lines,
            tax_rate=meta["tax"],
            subtotal=t["subtotal"],
            tax=t["tax"],
            total=t["total"],
            extraction_confidence=sp.ocr if sp.ocr is not None else 94 + sp.n % 5,
            status="Processing",
            approval=None,
            exception_type=None,
            had_exception=False,
            escalated=False,
            awaiting_reply=False,
            manual_review=False,
            human_locked=False,
            draft=None,
            cls=None,
            milestones={"received": received_at},
        )
        s.invoices[inv_id] = inv
        log_audit(s, inv_id, AGENT, "Invoice received", f"PDF received via {AP_MAILBOX} from {v.email}", received_at)
        if sp.processing:
            continue

        plural = "s" if len(lines) > 1 else ""
        log_audit(
            s,
            inv_id,
            AGENT,
            f"Extracted {len(lines)} line item{plural}",
            f"OCR confidence {js_str(inv.extraction_confidence)}%; "
            "header fields, PO reference, totals and terms captured",
            received_at + 2 * MIN,
        )
        # Before Auto-act was switched on (7 days ago) the agent ran in Suggest-only mode.
        s.settings.autonomy = "suggest" if sp.h > 168 else "auto"
        run_agent(s, inv, received_at + 3 * MIN, quiet=sp.h > 30)
        s.settings.autonomy = "auto"

        # Historical closure of plain matched invoices older than a day
        if inv.status == "Matched" and inv.approval is None and sp.h > 24:
            role = "manager" if inv.escalated else "clerk"
            ts = received_at + (6 if role == "manager" else 2) * HOUR
            inv.approval = role
            inv.approved_at = ts
            inv.approved_by = USERS[role]["name"]
            inv.milestones["resolved"] = ts
            action = (
                "Approved by manager: approved for payment release"
                if role == "manager"
                else "Approved for payment release"
            )
            log_audit(s, inv_id, user_actor(role), action, "Agent recommendation accepted", ts, "accepted")

    _scripted_histories(s, now)
    _seeded_uploads(s, now)

    s.feed.sort(key=lambda f: -f.ts)
    del s.feed[16:]
    s.notifications.sort(key=lambda n: -n.ts)
    for idx, n in enumerate(s.notifications):
        n.read = idx > 3
    s.audit.sort(key=lambda a: a.timestamp)

    k = compute_kpis(s, now)
    before = [i for i in s.invoices.values() if i.received_at < now - DAY and i.status != "Processing"]
    pct_before = sum(1 for i in before if not i.had_exception) / max(1, len(before)) * 100
    s.yesterday = KpiSnapshot(
        auto_matched_pct=pct_before,
        open_exceptions=k["openExceptions"] + 2,
        avg_days=k["avgDays"] + 0.3,
        duplicates=k["duplicates"],
    )
    return s


def _at(spec_line: list, i: int):
    return spec_line[i] if len(spec_line) > i else None


def _scripted_histories(s: AppState, now: float) -> None:
    """Hand-written histories that make the demo feel lived in (threads, replies, overrides, holds)."""

    def inv(n: int) -> Invoice:
        return s.invoices[f"INV-{n}"]

    def at(n: int, hours_after: float) -> float:
        return inv(n).received_at + hours_after * HOUR

    priya = user_actor("clerk")
    daniel = user_actor("manager")

    def send_thread(n: int, ts: float, actor=priya) -> Thread:
        i = inv(n)
        d = i.draft
        msg = Message(
            id=uid("msg"),
            direction="out",
            from_name=AP_SENDER,
            from_email=AP_MAILBOX,
            to_name=d.to_name,
            to_email=d.to,
            cc=d.cc,
            ts=ts,
            subject=d.subject,
            body=d.body,
            drafted_by_agent=True,
            approved_by=actor.name.split(" ")[0],
            kind="query",
        )
        t = Thread(
            id=uid("th"),
            invoice_id=i.id,
            counterpart_name=d.to_name,
            counterpart_email=d.to,
            counterpart_type=d.recipient_type,
            subject=d.subject,
            status="Awaiting reply",
            messages=[msg],
            unread=False,
            last_outbound_at=ts,
        )
        s.threads.append(t)
        i.awaiting_reply = True
        i.human_locked = True
        i.milestones["email"] = ts
        log_audit(s, i.id, actor, "Recommendation approved", i.cls.recommended_action, ts - MIN, "accepted")
        log_audit(s, i.id, actor, f"Email sent to {d.to_name}", d.subject, ts)
        return t

    def reply(t: Thread, ts: float, from_name: str, from_email: str, body: str) -> None:
        t.messages.append(
            Message(
                id=uid("msg"),
                direction="in",
                from_name=from_name,
                from_email=from_email,
                to_name="Accounts Payable",
                to_email=AP_MAILBOX,
                ts=ts,
                subject=f"RE: {t.subject}",
                body=body,
                kind="reply",
            )
        )
        t.status = "Replied"

    # INV-2186: price variance resolved with a credit note (thread: Replied)
    i = inv(2186)
    v = s.vendors[i.vendor_id]
    t = send_thread(2186, at(2186, 1.5))
    rts = at(2186, 40)
    reply(
        t,
        rts,
        v.contact,
        v.email,
        "Dear Accounts Payable,\n\nApologies, our system applied the new Q4 list price to your order. We will honour "
        "the PO price of €620.00 and have issued credit note CN-0897 for €105.00.\n\nBest regards,\n"
        f"{v.contact}\n{v.name}",
    )
    log_audit(s, i.id, supplier_actor(v), "Reply received", "Supplier agreed to issue credit note CN-0897", rts)
    i.credit_note = CreditNote(no="CN-0897", amount=105, recorded_at=rts + 10 * MIN)
    log_audit(
        s, i.id, AGENT, "Credit note recorded", f"CN-0897 for {fmt_money(105, 'EUR')} matched to {i.id}", rts + 10 * MIN
    )
    i.status = "Resolved"
    i.resolution = "Credit note CN-0897"
    i.resolved_at = rts + 11 * MIN
    i.awaiting_reply = False
    i.milestones["reply"] = rts
    i.milestones["resolved"] = i.resolved_at
    log_audit(
        s,
        i.id,
        AGENT,
        "Resolved",
        "Invoice net of credit note matches PO; released for payment approval",
        i.resolved_at,
    )

    # INV-2188: qty mismatch, overridden by manager (approve as is)
    i = inv(2188)
    ts = at(2188, 20)
    log_audit(
        s,
        i.id,
        daniel,
        "Override: approve as is",
        "Remaining 2 sheets arrived after the GRN cut-off; warehouse confirmed by phone",
        ts,
        "overridden",
    )
    i.status = "Resolved"
    i.resolution = "Overridden: approved as is"
    i.approval = "manager"
    i.approved_at = ts
    i.approved_by = "Daniel Weber"
    i.resolved_at = ts
    i.human_locked = True
    i.milestones["resolved"] = ts

    # INV-2189: price query sent, follow-up sent 30h ago (thread: Follow-up sent)
    i = inv(2189)
    t = send_thread(2189, at(2189, 2))
    fts = now - 30 * HOUR
    v = s.vendors[i.vendor_id]
    t.messages.append(
        Message(
            id=uid("msg"),
            direction="out",
            from_name=AP_SENDER,
            from_email=AP_MAILBOX,
            to_name=v.contact,
            to_email=v.email,
            ts=fts,
            subject=f"Follow-up: {t.subject}",
            body=f"Dear {v.contact},\n\nA gentle reminder about our price query on invoice {i.vendor_ref}. We are "
            "holding the invoice until we receive a credit note or a corrected invoice.\n\nKind regards,\n"
            "Accounts Payable\nNorthwind Manufacturing",
            drafted_by_agent=True,
            approved_by="Priya",
            kind="followup",
        )
    )
    t.status = "Follow-up sent"
    t.last_outbound_at = fts
    log_audit(
        s, i.id, priya, "Follow-up sent", f"Drafted by Agent: no reply after {js_str(s.settings.follow_up_hours)}h", fts
    )

    # INV-2191: exact duplicate of INV-2183, confirmed by Priya
    i = inv(2191)
    ts = at(2191, 3)
    log_audit(
        s,
        i.id,
        priya,
        "Duplicate confirmed",
        f"Same supplier invoice number as {i.duplicate_of}; agent recommendation accepted",
        ts,
        "accepted",
    )
    i.status = "Rejected"
    i.resolution = f"Duplicate of {i.duplicate_of}"
    i.resolved_at = ts
    i.human_locked = True
    i.milestones["resolved"] = ts
    v = s.vendors[i.vendor_id]
    d = i.draft
    s.threads.append(
        Thread(
            id=uid("th"),
            invoice_id=i.id,
            counterpart_name=v.contact,
            counterpart_email=v.email,
            counterpart_type="supplier",
            subject=d.subject,
            status="Closed",
            unread=False,
            last_outbound_at=ts,
            messages=[
                Message(
                    id=uid("msg"),
                    direction="out",
                    from_name=AP_SENDER,
                    from_email=AP_MAILBOX,
                    to_name=v.contact,
                    to_email=v.email,
                    ts=ts,
                    subject=d.subject,
                    body=d.body,
                    drafted_by_agent=True,
                    approved_by="Priya",
                    kind="notice",
                )
            ],
        )
    )
    i.milestones["email"] = ts
    log_audit(s, i.id, priya, f"Duplicate notice sent to {v.contact}", d.subject, ts + MIN)

    # INV-2194: qty query sent ~6.6 days ago, still awaiting reply
    send_thread(2194, at(2194, 1))

    # INV-2200: recommendation rejected, put on hold by Priya
    i = inv(2200)
    ts = at(2200, 3)
    log_audit(
        s,
        i.id,
        priya,
        "Agent recommendation rejected",
        "Hours dispute needs a contract review with IT, not a supplier query",
        ts,
        "rejected",
    )
    log_audit(s, i.id, priya, "Put on hold", "Disputed service hours: awaiting contract review with IT", ts + MIN)
    i.status = "On hold"
    i.hold_reason = "Disputed service hours: awaiting contract review with IT"
    i.held_by = "Priya Sharma"
    i.human_locked = True

    # INV-2217: PO request sent to Marcus, partial reply (thread: Replied, unread)
    i = inv(2217)
    t = send_thread(2217, at(2217, 0.6))
    rts = at(2217, 3.2)
    p = PEOPLE["Marcus Lee"]
    reply(
        t,
        rts,
        p.name,
        p.email,
        "Hi,\n\nThanks for flagging. This was the emergency repair on the Line 3 washroom. I'm raising the PO in Coupa "
        "now; it should be approved by tomorrow and I'll send you the number.\n\nMarcus\nFacilities",
    )
    t.unread = True
    i.milestones["reply"] = rts
    log_audit(
        s, i.id, requester_actor(p.name), "Reply received", "Buyer is raising a PO; expected within 1 business day", rts
    )
    add_feed(s, "email", f"Priya sent PO request to Marcus Lee for {i.id}", i.id, "Priya Sharma", t.last_outbound_at)
    add_feed(s, "reply", f"Marcus Lee replied on {i.id}: PO being raised", i.id, "Marcus Lee", rts)
    notify(
        s,
        "reply",
        f"Reply from Marcus Lee on {i.id}",
        "PO being raised in Coupa; expected tomorrow",
        "/communications",
        rts,
    )

    # INV-2202: delivery confirmation request that Sophie answered (her mailbox shows it as Answered)
    i = inv(2202)
    p = PEOPLE["Sophie Martin"]
    t = send_thread(2202, at(2202, 1))
    rts = at(2202, 20)
    reply(
        t,
        rts,
        p.name,
        p.email,
        "Hi,\n\nYes, confirmed: all 300 pairs of cut-resistant gloves and the 20 boxes of ear plugs arrived in good "
        "condition. Please go ahead.\n\nThanks,\nSophie\nOperations",
    )
    i.milestones["reply"] = rts
    log_audit(s, i.id, requester_actor(p.name), "Reply received", "Delivery confirmed in full", rts)
    s.grns[i.po_no] = GoodsReceipt(
        no="GRN-5480",
        po_no=i.po_no,
        received_at=rts,
        posted_by=f"Agent (confirmed by {p.name})",
        lines=[GRNLine(description=line.description, qty_received=line.qty) for line in i.lines],
    )
    log_audit(
        s,
        i.id,
        AGENT,
        "GRN-5480 posted",
        f"Delivery confirmed by {p.name} (Requester); goods receipt posted against {i.po_no}",
        rts + MIN,
    )
    i.awaiting_reply = False
    i.human_locked = False
    run_agent(s, i, rts + 2 * MIN, quiet=True)

    # INV-2216: delivery confirmation request sent to Sophie this morning, still waiting for her
    t = send_thread(2216, at(2216, 1.5))
    add_feed(
        s,
        "email",
        "Priya sent delivery confirmation request to Sophie Martin for INV-2216",
        "INV-2216",
        "Priya Sharma",
        t.last_outbound_at,
    )

    # Extra historical feed entries (older user activity)
    add_feed(
        s,
        "email",
        "Priya sent follow-up to Meridian Chemicals BV for INV-2189",
        "INV-2189",
        "Priya Sharma",
        now - 30 * HOUR,
    )
    notify(s, "auto", "Overnight run complete", "Auto-approved 9 invoices within tolerance", "/inbox", now - 9.5 * HOUR)


def _seeded_uploads(s: AppState, now: float) -> None:
    priya = user_actor("clerk")

    # DOC-0001: the warehouse's goods receipt for PO-8106 arrived before the PO (sample set S5): it waits.
    g = _seed_doc(s, "s5-nordic-grn-8506.pdf", now - 3 * HOUR, priya.name, "Warehouse", "grn")
    received_by = g.extraction.fields.received_by or "Warehouse"
    s.grns["PO-8106"] = GoodsReceipt(
        no="GRN-8506",
        po_no="PO-8106",
        received_at=now - 2 * DAY,
        posted_by=f"{received_by} · uploaded by {priya.name}",
        lines=[GRNLine(description=line.description, qty_received=line.qty) for line in g.extraction.lines],
    )
    g.status = "waiting"
    g.number = "GRN-8506"
    g.po_no = "PO-8106"
    g.vendor_id = "nordic"
    g.record_ref = "GRN-8506"
    g.confirmed_by = priya.name
    g.confirmed_at = now - 3 * HOUR + 4 * MIN
    g.note = "Waiting for PO-8106"
    confidence = js_str(g.extraction.confidence)
    log_audit(
        s,
        g.id,
        priya,
        "Document uploaded",
        f"{g.file_name} (goods receipt, detected automatically); read automatically, confidence {confidence}%",
        now - 3 * HOUR,
    )
    log_audit(
        s,
        g.id,
        priya,
        "GRN-8506 recorded from upload",
        "Goods receipt against PO-8106; source: Warehouse; PO-8106 not in the system yet, waiting",
        now - 3 * HOUR + 4 * MIN,
    )
    add_feed(
        s,
        "receive",
        "Priya uploaded goods receipt GRN-8506 for PO-8106 (waiting for the PO)",
        None,
        priya.name,
        now - 3 * HOUR + 4 * MIN,
    )

    # DOC-0002: an invoice without a PO number, uploaded and waiting for review (sample set S6).
    d2 = _seed_doc(s, "s6-pinecrest-invoice-PF-91007.pdf", now - 25 * MIN, priya.name, "Supplier email", "invoice")
    log_audit(
        s,
        d2.id,
        priya,
        "Document uploaded",
        f"{d2.file_name} (invoice, detected automatically); read automatically, "
        f"confidence {js_str(d2.extraction.confidence)}%",
        now - 25 * MIN,
    )
    s.documents.sort(key=lambda doc: -doc.uploaded_at)
