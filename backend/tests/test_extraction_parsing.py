"""Field parsing and OCR row reconstruction: the problems the synthetic OCR evaluation (tools/ocr_eval.py) uncovered.
No OCR engine needed: these run on plain text and hand-made text boxes."""
import math

import pytest

from app.extraction import _num, parse_fields
from app.ocr import rows_from_boxes


@pytest.mark.parametrize("text,value", [
    ("1,234.56", 1234.56), ("1.234,56", 1234.56), ("1234,56", 1234.56), ("1234.56", 1234.56), ("1 234,56", 1234.56), ("2.499,00", 2499.0),
    ("744.00", 744.0), ("12.50", 12.5), ("1,234", 1234.0), ("1.234.567,89", 1234567.89), ("1,234,567.89", 1234567.89),
])
def test_amounts_are_read_in_either_convention(text, value):
    assert _num(text) == value


@pytest.mark.parametrize("garbage", ["2145.523.00", "12.", "abc", "", "1,2,3", "12.345,6"])
def test_a_garbled_amount_is_none_never_an_exception(garbage):
    assert _num(garbage) is None


def test_european_totals_lines_and_currency_after_the_amount():
    text = "Tax Invoice\nInvoice No: RE-20001\nInvoice Date: 05.03.2026\nPO-7741\nCorrugated boxes   2000   1,20   2.400,00\nPacking tape   240   3,10   744,00\nTotal Due   3.144,00 €"
    r = parse_fields(text, [])
    f = r["fields"]
    assert f["total"] == 3144.0 and f["currency"] == "EUR" and f["date"] == "2026-03-05" and f["number"] == "RE-20001"
    assert r["lines"] == [{"description": "Corrugated boxes", "qty": 2000.0, "unitPrice": 1.2}, {"description": "Packing tape", "qty": 240.0, "unitPrice": 3.1}]
    assert r["conf"]["lines"] == 95  # qty x unit = amount on every row


@pytest.mark.parametrize("label", ["Total Due", "Grand Total", "Amount Due", "Balance Due", "Total Amount", "Total (EUR)", "TOTAL"])
def test_total_wordings(label):
    assert parse_fields(f"Subtotal 100.00\nVAT 19% 19.00\n{label} 119.00", [])["fields"]["total"] == 119.0


def test_subtotal_is_never_taken_for_the_total():
    assert parse_fields("Subtotal 100.00", [])["fields"].get("total") is None


def test_ocr_noise_in_front_of_an_amount_is_tolerated_and_a_bad_row_is_skipped_not_fatal():
    # OCR often renders the euro sign as a dot, a dash or nothing; one amount here is garbled beyond repair
    text = "Invoice No: INV-1234\nWidget one   2   5.00   10.00\nWidget two   3   4.00   2145.523.00\nTotal Due   \u00b7 1.176,90"
    r = parse_fields(text, [])
    assert r["fields"]["total"] == 1176.9
    assert [l["description"] for l in r["lines"]] == ["Widget one"]  # the unreadable row is left out, not guessed


def test_the_invoice_number_label_must_end_at_a_word_boundary():
    # "Invoice" at the end of one line followed by "Nordic..." must not read as the label "No" + value "rdic"
    assert "number" not in parse_fields("Tax Invoice\nNordic Office Supplies AB", [])["fields"]
    assert parse_fields("Tax Invoice\nNordic Office Supplies AB\nInvoice No: AF-70001", [])["fields"]["number"] == "AF-70001"


def test_a_garbled_label_is_recovered_at_lower_confidence_but_other_numbers_are_not_taken():
    r = parse_fields("Tnivoice No: KIT-49499", [])
    assert r["fields"]["number"] == "KIT-49499" and r["conf"]["number"] == 75 < 85  # shown as "check"
    for text in ("Order No: PO-7741", "Purchase No: AB-12345", "Phone No: 12345678", "Tnivoice No: PO-7741"):
        assert "number" not in parse_fields(text, [])["fields"], text


def test_a_near_match_supplier_is_found_only_when_unambiguous():
    names = ["Brightline Packaging", "Meridian Chemicals BV"]
    assert parse_fields("Brightine Packaging", names, fuzzy=True)["fields"]["supplier"] == "Brightline Packaging"
    assert "supplier" not in parse_fields("Brightine Packaging", names)["fields"]  # text-layer parsing stays exact


def box(x, y, text, h=24, angle=0.0, score=0.95):
    return (x, y, h, text, score, angle)


def test_table_cells_become_one_row_each_left_to_right():
    cells = [box(60, 100, "Description"), box(330, 100, "Qty"), box(390, 100, "Unit"), box(455, 100, "Amount"),
             box(60, 130, "Packing tape 48mm"), box(330, 132, "240"), box(390, 129, "3.10"), box(455, 131, "744.00")]
    assert [t for t, _ in rows_from_boxes(cells)] == ["Description   Qty   Unit   Amount", "Packing tape 48mm   240   3.10   744.00"]


def test_a_skewed_page_still_groups_rows():
    theta = math.radians(2.5)  # the whole page is rotated: a row's boxes drift down to the right
    def tilted(x, y, text):
        return box(x * math.cos(theta) - y * math.sin(theta), x * math.sin(theta) + y * math.cos(theta), text, angle=theta)
    cells = [tilted(60, 100, "Invoice No:"), tilted(500, 100, "INV-1"), tilted(60, 135, "Date:"), tilted(500, 135, "2026-03-05")]
    assert [t for t, _ in rows_from_boxes(cells)] == ["Invoice No:   INV-1", "Date:   2026-03-05"]  # without deskew these would split or merge


def test_row_score_is_the_weakest_box_and_blank_boxes_are_dropped():
    rows = rows_from_boxes([box(10, 50, "Total", score=0.99), box(200, 50, "1.00", score=0.60), box(300, 50, "   "), box(10, 90, "x", score=0.9)])
    assert rows == [("Total   1.00", 0.60), ("x", 0.9)] and rows_from_boxes([]) == []
