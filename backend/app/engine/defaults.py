"""Default reference data for the engine: requesters and the five email templates.

Mirrors frontend/src/data/people.ts and frontend/src/data/templates.ts. In a later phase these come from the
database (people from the directory, templates from the settings table).
"""

from app.engine.models import EmailTemplate, Person, Settings

PEOPLE: dict[str, Person] = {
    "Sophie Martin": Person(name="Sophie Martin", department="Operations", email="sophie.martin@northwind-mfg.com"),
    "Marcus Lee": Person(name="Marcus Lee", department="Facilities", email="marcus.lee@northwind-mfg.com"),
    "Elena Rossi": Person(name="Elena Rossi", department="Procurement", email="elena.rossi@northwind-mfg.com"),
    "James Carter": Person(name="James Carter", department="Engineering", email="james.carter@northwind-mfg.com"),
}

DEFAULT_TEMPLATES: dict[str, EmailTemplate] = {
    "price": EmailTemplate(
        name="Price variance query to supplier",
        subject="Price query: invoice {{vendor_ref}} ({{invoice_no}}) / {{po_no}}",
        body=(
            "Dear {{vendor_contact}},\n\n"
            "Thank you for invoice {{vendor_ref}}. While matching it against purchase order {{po_no}} "
            "we found a price difference:\n\n"
            "  • {{line_item}}: invoiced at {{invoice_price}} vs PO price {{po_price}} ({{variance_pct}})\n\n"
            "This is outside our agreed price tolerance. Could you please issue a credit note for the difference "
            "of {{variance_amount}}, or send us a corrected invoice?\n\n"
            "Kind regards,\nAccounts Payable\nNorthwind Manufacturing"
        ),
    ),
    "qty": EmailTemplate(
        name="Quantity mismatch query",
        subject="Quantity query: invoice {{vendor_ref}} ({{invoice_no}}) / {{po_no}}",
        body=(
            "Dear {{vendor_contact}},\n\n"
            "Thank you for invoice {{vendor_ref}}. Our goods receipt for purchase order {{po_no}} does not match "
            "the invoiced quantity:\n\n"
            "  • {{line_item}}: invoiced {{qty_invoiced}}, received {{qty_received}} ({{qty_short}} units short)\n\n"
            "Could you please confirm whether the balance is still to be delivered, or issue a partial credit note "
            "for the units not received?\n\n"
            "Kind regards,\nAccounts Payable\nNorthwind Manufacturing"
        ),
    ),
    "grn": EmailTemplate(
        name="Missing GRN confirmation request to requester",
        subject="Please confirm delivery: {{vendor}} / {{po_no}}",
        body=(
            "Hi {{requester_first}},\n\n"
            "We have received invoice {{invoice_no}} from {{vendor}} for {{amount}} against {{po_no}}, "
            "but no goods receipt (GRN) has been posted yet.\n\n"
            "Could you confirm that the goods were delivered in full and in good condition? Once you confirm, "
            "we will post the GRN and release the invoice for payment.\n\n"
            "Thanks,\nAccounts Payable"
        ),
    ),
    "po": EmailTemplate(
        name="Missing PO request to buyer",
        subject="PO needed for invoice {{invoice_no}} from {{vendor}}",
        body=(
            "Hi {{requester_first}},\n\n"
            "We have received invoice {{vendor_ref}} ({{invoice_no}}) from {{vendor}} for {{amount}}, naming you "
            "as the requester, but it does not reference a purchase order.\n\n"
            "Could you raise a PO for this spend (or send us the PO number if one exists) so we can complete the "
            "3-way match?\n\n"
            "Thanks,\nAccounts Payable"
        ),
    ),
    "duplicate": EmailTemplate(
        name="Duplicate notice to supplier",
        subject="Duplicate invoice notice: {{vendor_ref}} ({{invoice_no}})",
        body=(
            "Dear {{vendor_contact}},\n\n"
            "Invoice {{vendor_ref}} for {{amount}} appears to duplicate an invoice we have already processed "
            "({{duplicate_of}}, same amount and invoice date).\n\n"
            "We have not processed the duplicate. No action is needed unless you believe this is a separate charge. "
            "If so, please send supporting details.\n\n"
            "Kind regards,\nAccounts Payable\nNorthwind Manufacturing"
        ),
    ),
}

MERGE_FIELDS = [
    "vendor",
    "vendor_contact",
    "invoice_no",
    "vendor_ref",
    "po_no",
    "line_item",
    "invoice_price",
    "po_price",
    "variance_pct",
    "variance_amount",
    "qty_invoiced",
    "qty_received",
    "qty_short",
    "amount",
    "requester",
    "requester_first",
    "duplicate_of",
]


def default_settings() -> Settings:
    return Settings(
        price_tol_pct=2,
        price_tol_amt=50,
        qty_tol_pct=0,
        auto_approve_under=500,
        manager_threshold=5000,
        dup_sensitivity="Medium",
        follow_up_hours=48,
        autonomy="auto",
        templates={k: t.model_copy() for k, t in DEFAULT_TEMPLATES.items()},
    )
