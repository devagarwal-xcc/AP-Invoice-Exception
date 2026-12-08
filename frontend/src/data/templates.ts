import type { EmailTemplate, Settings, TemplateKey } from '../types';

export const DEFAULT_TEMPLATES: Record<TemplateKey, EmailTemplate> = {
  price: {
    name: 'Price variance query to supplier',
    subject: 'Price query: invoice {{vendor_ref}} ({{invoice_no}}) / {{po_no}}',
    body: `Dear {{vendor_contact}},

Thank you for invoice {{vendor_ref}}. While matching it against purchase order {{po_no}} we found a price difference:

  • {{line_item}}: invoiced at {{invoice_price}} vs PO price {{po_price}} ({{variance_pct}})

This is outside our agreed price tolerance. Could you please issue a credit note for the difference of {{variance_amount}}, or send us a corrected invoice?

Kind regards,
Accounts Payable
Northwind Manufacturing`,
  },
  qty: {
    name: 'Quantity mismatch query',
    subject: 'Quantity query: invoice {{vendor_ref}} ({{invoice_no}}) / {{po_no}}',
    body: `Dear {{vendor_contact}},

Thank you for invoice {{vendor_ref}}. Our goods receipt for purchase order {{po_no}} does not match the invoiced quantity:

  • {{line_item}}: invoiced {{qty_invoiced}}, received {{qty_received}} ({{qty_short}} units short)

Could you please confirm whether the balance is still to be delivered, or issue a partial credit note for the units not received?

Kind regards,
Accounts Payable
Northwind Manufacturing`,
  },
  grn: {
    name: 'Missing GRN confirmation request to requester',
    subject: 'Please confirm delivery: {{vendor}} / {{po_no}}',
    body: `Hi {{requester_first}},

We have received invoice {{invoice_no}} from {{vendor}} for {{amount}} against {{po_no}}, but no goods receipt (GRN) has been posted yet.

Could you confirm that the goods were delivered in full and in good condition? Once you confirm, we will post the GRN and release the invoice for payment.

Thanks,
Accounts Payable`,
  },
  po: {
    name: 'Missing PO request to buyer',
    subject: 'PO needed for invoice {{invoice_no}} from {{vendor}}',
    body: `Hi {{requester_first}},

We have received invoice {{vendor_ref}} ({{invoice_no}}) from {{vendor}} for {{amount}}, naming you as the requester, but it does not reference a purchase order.

Could you raise a PO for this spend (or send us the PO number if one exists) so we can complete the 3-way match?

Thanks,
Accounts Payable`,
  },
  duplicate: {
    name: 'Duplicate notice to supplier',
    subject: 'Duplicate invoice notice: {{vendor_ref}} ({{invoice_no}})',
    body: `Dear {{vendor_contact}},

Invoice {{vendor_ref}} for {{amount}} appears to duplicate an invoice we have already processed ({{duplicate_of}}, same amount and invoice date).

We have not processed the duplicate. No action is needed unless you believe this is a separate charge. If so, please send supporting details.

Kind regards,
Accounts Payable
Northwind Manufacturing`,
  },
};

export const MERGE_FIELDS = [
  'vendor',
  'vendor_contact',
  'invoice_no',
  'vendor_ref',
  'po_no',
  'line_item',
  'invoice_price',
  'po_price',
  'variance_pct',
  'variance_amount',
  'qty_invoiced',
  'qty_received',
  'qty_short',
  'amount',
  'requester',
  'requester_first',
  'duplicate_of',
];

export function defaultSettings(): Settings {
  return {
    priceTolPct: 2,
    priceTolAmt: 50,
    qtyTolPct: 0,
    autoApproveUnder: 500,
    managerThreshold: 5000,
    dupSensitivity: 'Medium',
    followUpHours: 48,
    autonomy: 'auto',
    templates: JSON.parse(JSON.stringify(DEFAULT_TEMPLATES)),
  };
}
