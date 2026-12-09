import io

import pymupdf
import pytest
from PIL import Image

from app import ocr, storage

INVOICE = ["Tax Invoice", "Invoice No: INV-2999", "Invoice Date: 2026-03-05", "PO-7741", "Total Due: $1,234.50"]


def text_pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "\n".join(lines), fontsize=11)
    out = doc.tobytes()
    doc.close()
    return out


def png(color=(255, 255, 255), size=(300, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def scan_pdf() -> bytes:
    """A PDF page that is only a picture (no text layer)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png(size=(600, 800)))
    out = doc.tobytes()
    doc.close()
    return out


def mixed_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 60), "\n".join(INVOICE[:3] + ["Some more readable text to pass the text threshold"]), fontsize=11)
    doc.new_page().insert_image(doc[0].rect, stream=png(size=(600, 800)))
    out = doc.tobytes()
    doc.close()
    return out


class FakeOcr:
    def __init__(self, lines):
        self.lines, self.calls = lines, 0

    def read(self, image_png: bytes):
        self.calls += 1
        return self.lines


def post(client, headers, name, data, **q):
    return client.post("/api/v1/documents", params={"name": name, **q}, content=data, headers={**headers, "Content-Type": "application/octet-stream"})


def test_text_pdf_uses_text_layer_only(client, clerk):
    fake = FakeOcr([("should not be used", 0.9)])
    ocr.set_ocr_engine(fake)
    pdf = text_pdf(INVOICE)
    r = post(client, clerk, "inv.pdf", pdf)
    assert r.status_code == 201, r.text
    b = r.json()
    e = b["extraction"]
    assert b["id"] == "DOC-0001" and e["ok"] and b["duplicateOf"] is None
    f = e["fields"]
    assert f["number"] == "INV-2999" and f["poNo"] == "PO-7741" and f["total"] == 1234.5 and f["date"] == "2026-03-05"
    assert e["detectedType"] == "invoice" and e["pages"] == [{"page": 1, "method": "text_layer", "ocrScore": None}]
    assert set(e["fieldMethods"].values()) == {"text_layer"} and e["needsReview"] is False and fake.calls == 0
    assert client.get(f"/api/v1/documents/{b['id']}/file", headers=clerk).content == pdf


def test_scanned_pdf_uses_ocr_and_flags_every_field(client, clerk):
    ocr.set_ocr_engine(FakeOcr([("Tax Invoice", 0.97), ("Invoice No: AF-70001", 0.93), ("PO-9001", 0.95), ("Total Due: EUR 2,499.00", 0.91)]))
    e = post(client, clerk, "scan.pdf", scan_pdf()).json()["extraction"]
    assert e["ok"] and e["pages"] == [{"page": 1, "method": "ocr_rapidocr", "ocrScore": 0.91}]
    assert e["fields"]["number"] == "AF-70001" and e["fields"]["total"] == 2499.0 and e["fields"]["currency"] == "EUR"
    assert set(e["fieldMethods"].values()) == {"ocr_rapidocr"} and e["needsReview"] is True
    assert all(c < 85 for c in e["fieldConfidence"].values())  # always shown as "check" in the review screen
    assert "read with OCR" in e["message"]


def test_mixed_pdf_decides_per_page(client, clerk):
    ocr.set_ocr_engine(FakeOcr([("Total Due: $2,499.00", 0.88)]))
    e = post(client, clerk, "mixed.pdf", mixed_pdf()).json()["extraction"]
    assert [p["method"] for p in e["pages"]] == ["text_layer", "ocr_rapidocr"]
    assert e["fieldMethods"]["number"] == "text_layer" and e["fieldMethods"]["total"] == "ocr_rapidocr"
    assert e["fieldConfidence"]["total"] <= 80 and e["fieldConfidence"]["number"] >= 85


def test_image_goes_straight_to_ocr(client, clerk):
    ocr.set_ocr_engine(FakeOcr([("Invoice No: INV-5", 0.9), ("Total 10.00", 0.9)]))
    e = post(client, clerk, "photo.png", png()).json()["extraction"]
    assert e["pages"][0]["method"] == "ocr_rapidocr" and e["fields"]["number"] == "INV-5"


def test_scan_without_ocr_engine_falls_back_to_manual_entry(client, clerk):
    e = post(client, clerk, "scan.png", png()).json()["extraction"]
    assert e["ok"] is False and "no OCR engine" in e["message"] and e["fields"] == {}
    e = post(client, clerk, "scan2.pdf", scan_pdf()).json()["extraction"]
    assert e["ok"] is False and e["pages"][0]["method"] == "none"


def test_ocr_that_reads_nothing_is_manual(client, clerk):
    ocr.set_ocr_engine(FakeOcr([]))
    e = post(client, clerk, "blank.png", png()).json()["extraction"]
    assert e["ok"] is False and "could not read any text" in e["message"]


def test_identical_file_is_flagged_and_reuses_the_ocr_result(client, clerk):
    fake = FakeOcr([("Invoice No: INV-7", 0.9), ("Total 10.00", 0.9)])
    ocr.set_ocr_engine(fake)
    img = png()
    first = post(client, clerk, "a.png", img).json()
    second = post(client, clerk, "b.png", img).json()
    assert second["duplicateOf"] == first["id"] and second["extraction"] == first["extraction"] and fake.calls == 1


def test_validation_and_roles(client, clerk, buyer):
    assert post(client, buyer, "x.pdf", b"%PDF-1").status_code == 403
    assert post(client, clerk, "x.txt", b"hi").status_code == 400
    assert post(client, clerk, "x.pdf", b"not a pdf").status_code == 400
    assert post(client, clerk, "x.png", b"%PDF-1.4 hello").status_code == 400  # extension and signature must agree
    assert post(client, clerk, "x.pdf", b"").status_code == 400
    assert client.get("/api/v1/documents/DOC-9999/file", headers=clerk).status_code == 404
    assert client.get("/api/v1/documents/nope/file", headers=clerk).status_code == 404


def test_corrupt_pdf_is_manual_not_an_error(client, clerk):
    r = post(client, clerk, "broken.pdf", b"%PDF-1.4 this is not really a pdf")
    assert r.status_code == 201 and r.json()["extraction"]["ok"] is False


def test_upload_is_audited(client, clerk, manager):
    post(client, clerk, "inv.pdf", text_pdf(INVOICE))
    log = client.get("/api/v1/audit-log?action=document_upload", headers=manager).json()
    assert log and log[0]["entityId"] == "DOC-0001" and log[0]["actor"] == "Priya Sharma"


def test_s3_storage_backend_roundtrip(client, clerk):
    class FakeS3:
        class exceptions:
            class NoSuchKey(Exception): ...

        def __init__(self):
            self.objs = {}

        def put_object(self, Bucket, Key, Body, ContentType):
            self.objs[(Bucket, Key)] = Body

        def get_object(self, Bucket, Key):
            if (Bucket, Key) not in self.objs:
                raise self.exceptions.NoSuchKey()
            return {"Body": io.BytesIO(self.objs[(Bucket, Key)])}

    s3 = FakeS3()
    storage.set_storage(storage.S3Storage(s3, "bkt"))
    pdf = text_pdf(INVOICE)
    doc_id = post(client, clerk, "inv.pdf", pdf).json()["id"]
    assert ("bkt", f"documents/{doc_id}") in s3.objs
    assert client.get(f"/api/v1/documents/{doc_id}/file", headers=clerk).content == pdf


def ws(client, h):
    return client.get("/api/v1/workspace", headers=h).json()


def upload(client, h, name, lines):
    return post(client, h, name, text_pdf(lines)).json()


def form(**o):
    return {"type": "invoice", "vendorId": "", "number": "", "poNo": "", "date": "2026-03-05", "currency": "USD", "terms": "Net 30", "taxRate": 0,
            "requester": "", "source": "Manual upload", "lines": [], "edited": [], **o}


def test_upload_registers_the_document_in_the_workspace(client, clerk):
    before = ws(client, clerk)
    r = upload(client, clerk, "inv.pdf", INVOICE)
    assert r["document"]["status"] == "needs_review" and r["document"]["type"] == "invoice" and r["document"]["uploadedBy"] == "Priya Sharma"
    assert r["version"] == before["version"] + 1 and r["data"]["documents"][0]["id"] == r["id"]
    after = ws(client, clerk)["data"]
    assert after["documents"][0]["extraction"]["fields"]["number"] == "INV-2999"
    assert any(a["invoiceId"] == r["id"] and a["action"] == "Document uploaded" and a["actor"] == "Priya Sharma" for a in after["audit"])
    same = text_pdf(INVOICE)
    first = post(client, clerk, "one.pdf", same).json()
    dup = post(client, clerk, "two.pdf", same).json()
    assert dup["duplicateOf"] == first["id"] and dup["toasts"][0]["title"] == "Duplicate file"
    assert post(client, clerk, "g.pdf", text_pdf(["Goods Receipt Note", "GRN-5001", "PO-7741"]), hint="grn").json()["document"]["type"] == "grn"


def test_confirming_an_invoice_creates_it_and_runs_the_agent(client, clerk):
    data = ws(client, clerk)["data"]
    po = next(p for p in data["pos"].values() if p["no"] in data["grns"])
    doc = upload(client, clerk, "inv.pdf", INVOICE)["id"]
    lines = [{"description": l["description"], "qty": g["qtyReceived"], "unitPrice": l["unitPrice"]} for l in po["lines"] for g in data["grns"][po["no"]]["lines"] if g["description"] == l["description"]]
    r = client.post(f"/api/v1/documents/{doc}/confirmations", json=form(vendorId=po["vendorId"], number="NEW-1", poNo=po["no"], requester=po["requester"], lines=lines), headers=clerk)
    assert r.status_code == 201, r.text
    body = r.json()
    inv = body["data"]["invoices"][body["invoiceId"]]
    assert inv["vendorRef"] == "NEW-1" and inv["status"] == "Matched" and inv["cls"] is not None
    d = next(x for x in body["data"]["documents"] if x["id"] == doc)
    assert d["status"] == "linked" and d["recordRef"] == body["invoiceId"] and d["confirmedBy"] == "Priya Sharma"
    assert ws(client, clerk)["data"]["invoices"][body["invoiceId"]]["id"] == body["invoiceId"]  # stored
    assert client.post(f"/api/v1/documents/{doc}/confirmations", json=form(vendorId=po["vendorId"], number="NEW-1", lines=lines), headers=clerk).status_code == 409


def test_late_po_links_the_waiting_receipt_and_rechecks_the_invoice(client, clerk):
    data = ws(client, clerk)["data"]
    inv = next(i for i in data["invoices"].values() if i["status"] == "Exception" and i.get("poNo") and not i.get("humanLocked") and not i.get("awaitingReply") and i["poNo"] in data["grns"])
    po = data["pos"][inv["poNo"]]
    grn_doc, po_doc = upload(client, clerk, "g.pdf", ["Goods Receipt Note", "GRN-5002"])["id"], upload(client, clerk, "p.pdf", ["Purchase Order", "PO No: X"])["id"]
    glines = [{"description": l["description"], "qty": 1, "unitPrice": 0} for l in po["lines"]]
    other = "PO-9876"
    r = client.post(f"/api/v1/documents/{grn_doc}/confirmations", json=form(type="grn", number="GRN-5002", poNo=other, lines=glines), headers=clerk)
    assert next(d for d in r.json()["data"]["documents"] if d["id"] == grn_doc)["status"] == "waiting"
    r = client.post(f"/api/v1/documents/{po_doc}/confirmations", json=form(type="po", vendorId=po["vendorId"], number=other, requester=po["requester"],
                                                                         lines=[{"description": l["description"], "qty": l["qty"], "unitPrice": l["unitPrice"]} for l in po["lines"]]), headers=clerk)
    docs = {d["id"]: d for d in r.json()["data"]["documents"]}
    assert r.status_code == 201 and docs[grn_doc]["status"] == "linked" and docs[po_doc]["status"] == "linked" and other in r.json()["data"]["pos"]


def test_confirm_validation_discard_and_roles(client, clerk, buyer):
    doc = upload(client, clerk, "inv.pdf", INVOICE)["id"]
    r = client.post(f"/api/v1/documents/{doc}/confirmations", json=form(lines=[{"description": "x", "qty": 1, "unitPrice": 1}]), headers=clerk)
    assert r.status_code == 422 and "Enter the invoice number" in r.json()["error"]
    assert client.post(f"/api/v1/documents/{doc}/confirmations", json=form(date="03/05/2026", number="A", vendorId="acme", lines=[{"description": "x", "qty": 1, "unitPrice": 1}]), headers=clerk).status_code == 422
    assert client.post("/api/v1/documents/DOC-9999/confirmations", json=form(), headers=clerk).status_code in (404, 422)
    assert client.post(f"/api/v1/documents/{doc}/confirmations", json=form(), headers=buyer).status_code == 403
    assert client.post(f"/api/v1/documents/{doc}/discards", json={"reason": "no"}, headers=buyer).status_code == 403
    r = client.post(f"/api/v1/documents/{doc}/discards", json={"reason": "Wrong file"}, headers=clerk)
    d = next(x for x in r.json()["data"]["documents"] if x["id"] == doc)
    assert r.status_code == 201 and d["status"] == "discarded" and d["note"] == "Wrong file"
    assert client.post(f"/api/v1/documents/{doc}/discards", json={"reason": "again"}, headers=clerk).status_code == 409
