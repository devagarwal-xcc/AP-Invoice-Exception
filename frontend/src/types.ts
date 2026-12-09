export type Currency = 'USD' | 'EUR' | 'GBP';
export type Role = 'clerk' | 'manager' | 'requester';
export type ExceptionType = 'Price variance' | 'Qty mismatch' | 'Missing GRN' | 'Missing PO' | 'Duplicate';
export type InvoiceStatus = 'Processing' | 'Matched' | 'Exception' | 'On hold' | 'Resolved' | 'Rejected';
export type ConfidenceLevel = 'High' | 'Med' | 'Low';
export type ActionKind = 'send_email' | 'approve_release' | 'confirm_duplicate' | 'escalate';
export type Autonomy = 'suggest' | 'auto';
export type DupSensitivity = 'Low' | 'Medium' | 'High';
export type TemplateKey = 'price' | 'qty' | 'grn' | 'po' | 'duplicate';
export type AuditRole = 'Agent' | 'Clerk' | 'Manager' | 'Requester' | 'Supplier';
export type Milestone = 'received' | 'extracted' | 'matched' | 'exception' | 'email' | 'reply' | 'resolved';
export type Approval = 'auto' | 'clerk' | 'manager' | null;

export interface Vendor {
  id: string;
  name: string;
  currency: Currency;
  contact: string;
  email: string;
  country: string;
  address: string;
  refPrefix: string;
}

export interface Person {
  name: string;
  department: string;
  email: string;
}

export interface LineItem {
  id: string;
  description: string;
  qty: number;
  unitPrice: number;
}

export interface POLine {
  description: string;
  qty: number;
  unitPrice: number;
}

export interface PO {
  no: string;
  vendorId: string;
  requester: string;
  createdAt: number;
  lines: POLine[];
}

export interface GRNLine {
  description: string;
  qtyReceived: number;
}

export interface GRN {
  no: string;
  poNo: string;
  receivedAt: number;
  postedBy: string;
  lines: GRNLine[];
}

export interface DraftEmail {
  template: TemplateKey;
  recipientType: 'supplier' | 'requester';
  toName: string;
  to: string;
  cc: string;
  subject: string;
  body: string;
  edited: boolean;
  editedBy?: string;
}

export type LineStatus = 'match' | 'price' | 'qty' | 'price_qty' | 'no_grn' | 'no_po';

export interface MatchLine {
  lineId: string;
  description: string;
  qtyPO: number | null;
  qtyGRN: number | null;
  qtyInv: number;
  pricePO: number | null;
  priceInv: number;
  priceVariancePct: number | null;
  priceVarianceAmt: number | null;
  priceVarianceUSD: number;
  qtyVariance: number | null;
  priceOk: boolean;
  qtyOk: boolean;
  withinTolerance: boolean;
  status: LineStatus;
}

export interface Classification {
  status: 'Matched' | 'Exception' | 'Duplicate';
  exceptionType: ExceptionType | null;
  diagnosis: string;
  confidence: number;
  confidenceLevel: ConfidenceLevel;
  recommendedAction: string;
  actionKind: ActionKind;
  reasoningSteps: string[];
  requiresManager: boolean;
  isLowRisk: boolean;
  draftEmail: DraftEmail | null;
  matchLines: MatchLine[];
  toleranceNote: string;
  duplicateOf?: string;
  duplicateBasis?: string;
  amountUSD: number;
  maxVariancePct: number;
}

export interface CreditNote {
  no: string;
  amount: number;
  recordedAt: number;
}

export interface Invoice {
  id: string;
  vendorId: string;
  vendorRef: string;
  currency: Currency;
  invoiceDate: number;
  receivedAt: number;
  dueDate: number;
  terms: string;
  poNo: string | null;
  requester: string;
  lines: LineItem[];
  taxRate: number;
  subtotal: number;
  tax: number;
  total: number;
  extractionConfidence: number;

  status: InvoiceStatus;
  approval: Approval;
  approvedAt?: number;
  approvedBy?: string;
  exceptionType: ExceptionType | null;
  hadException: boolean;
  escalated: boolean;
  escalatedBy?: string;
  escalationNote?: string;
  awaitingReply: boolean;
  manualReview: boolean;
  holdReason?: string;
  heldBy?: string;
  duplicateOf?: string;
  notDuplicate?: boolean;
  humanLocked: boolean;
  resolution?: string;
  resolvedAt?: number;
  creditNote?: CreditNote;
  draft: DraftEmail | null;
  cls: Classification | null;
  milestones: Partial<Record<Milestone, number>>;
}

export interface AuditEntry {
  id: string;
  invoiceId: string;
  actor: string;
  role: AuditRole;
  timestamp: number;
  action: string;
  reason: string;
  outcome?: 'accepted' | 'overridden' | 'rejected';
}

export interface Message {
  id: string;
  direction: 'out' | 'in';
  fromName: string;
  fromEmail: string;
  toName: string;
  toEmail: string;
  cc?: string;
  ts: number;
  subject: string;
  body: string;
  draftedByAgent?: boolean;
  approvedBy?: string;
  kind: 'query' | 'followup' | 'reply' | 'notice';
}

export type ThreadStatus = 'Awaiting reply' | 'Replied' | 'Follow-up sent' | 'Closed';

export interface Thread {
  id: string;
  invoiceId: string;
  counterpartName: string;
  counterpartEmail: string;
  counterpartType: 'supplier' | 'requester';
  subject: string;
  status: ThreadStatus;
  messages: Message[];
  unread: boolean;
  lastOutboundAt: number;
}

export type FeedKind =
  | 'auto'
  | 'draft'
  | 'escalate'
  | 'email'
  | 'reply'
  | 'approve'
  | 'reject'
  | 'hold'
  | 'rules'
  | 'duplicate'
  | 'process'
  | 'override'
  | 'resolve'
  | 'receive';

export interface FeedItem {
  id: string;
  ts: number;
  kind: FeedKind;
  text: string;
  invoiceId?: string;
  actor: string;
}

export interface AppNotification {
  id: string;
  ts: number;
  kind: 'escalation' | 'reply' | 'auto' | 'approval' | 'rules';
  title: string;
  body: string;
  link: string;
  read: boolean;
}

export interface Toast {
  id: string;
  tone: 'success' | 'info' | 'warning' | 'error';
  title: string;
  message?: string;
}

/** What the FastAPI backend says happened after a command (shown as a toast). */
export type Notice = Omit<Toast, 'id' | 'message'> & { message?: string | null };

/** A request Accounts Payable sent to the requester (GET /api/v1/my-requests): items and quantities, never prices. */
export interface RequesterRequest {
  thread: Thread;
  invoiceId: string;
  vendorName: string;
  vendorRef: string;
  invoiceDate: number;
  poNo: string | null;
  kind: 'grn' | 'po';
  status: 'Action needed' | 'Answered';
  needsAnswer: boolean;
  items: { description: string; qty: number }[];
}

export interface EmailTemplate {
  name: string;
  subject: string;
  body: string;
}

export interface Settings {
  priceTolPct: number;
  priceTolAmt: number;
  qtyTolPct: number;
  autoApproveUnder: number;
  managerThreshold: number;
  dupSensitivity: DupSensitivity;
  followUpHours: number;
  autonomy: Autonomy;
  templates: Record<TemplateKey, EmailTemplate>;
}

export interface ProcessingState {
  invoiceId: string;
  step: number;
  done: boolean;
  result?: string;
  tone?: 'success' | 'warning';
}

export interface ReplyProcessingState {
  threadId: string;
  phase: 'waiting' | 'processing' | 'done';
  step: number;
}

export interface History {
  resolvedPerDayBase: number[]; // 14 entries, oldest first, today last
  weeklyResolutionDays: number[]; // 8 weeks, oldest first
  weeklySavings: { discounts: number; credits: number }[]; // 8 weeks
  vendorExceptionBase: Record<string, number>;
  resolvedBase: { n: number; totalDays: number };
}

export interface KpiSnapshot {
  autoMatchedPct: number;
  openExceptions: number;
  avgDays: number;
  duplicates: number;
}

/* ---- Seed / catalog shapes (shared by the server seed and the client) ---- */
export interface VendorMeta {
  tax: number;
  terms: string;
  requester: string;
}

/** [description, qty, invoiceUnitPrice, poUnitPrice?, grnQty?] */
export type LineSpec = [string, number, number, number?, number?];

/** Invoices created by "Process new invoice" (flow F1 first, then more variety). */
export interface NewInvoiceTemplate {
  v: string;
  lines: LineSpec[];
  tax?: number;
  req?: string;
}

/** Reference data the client needs to create new invoices; served by the backend with the state. */
export interface Catalog {
  vendorMeta: Record<string, VendorMeta>;
  newInvoiceTemplates: NewInvoiceTemplate[];
}

/* ---- Uploaded documents (Upload page) ---- */
export type DocType = 'invoice' | 'po' | 'grn';
/** needs_review: read, waiting for a person to confirm · waiting: confirmed GRN whose PO is not in the system yet · linked: became a record · discarded */
export type DocStatus = 'needs_review' | 'waiting' | 'linked' | 'discarded';

export interface ExtractedLine {
  description: string;
  qty: number;
  /** Invoice and PO only; GRNs carry received quantities */
  unitPrice?: number;
}

/** What the backend could read from an uploaded file. Every field is optional: the review form fills the gaps. */
export interface ExtractedFields {
  supplier?: string;
  /** Supplier invoice number, PO number or GRN number, depending on the type */
  number?: string;
  /** PO the document refers to (invoice, GRN) */
  poNo?: string;
  date?: string; // yyyy-mm-dd
  currency?: Currency;
  terms?: string;
  taxRate?: number; // percent
  requester?: string;
  receivedBy?: string;
  subtotal?: number;
  tax?: number;
  total?: number;
}

export interface Extraction {
  /** false: nothing could be read (image, scan, unsupported PDF) */
  ok: boolean;
  message: string;
  detectedType: DocType | null;
  /** 0–100 */
  confidence: number;
  fields: ExtractedFields;
  /** Per-field confidence 0–100, keyed by ExtractedFields key or 'lines' */
  fieldConfidence: Record<string, number>;
  lines: ExtractedLine[];
}

/** Response of POST /api/documents/upload */
export interface UploadResult {
  fileId: string;
  fileName: string;
  mime: string;
  size: number;
  extraction: Extraction;
}

export interface DocRecord {
  id: string; // DOC-0001
  type: DocType;
  fileId: string;
  fileName: string;
  mime: string;
  size: number;
  /** Where the document came from (Supplier email, Warehouse, ...); chosen at review */
  source: string;
  uploadedBy: string;
  uploadedAt: number;
  status: DocStatus;
  extraction: Extraction;
  /** Set once confirmed */
  number?: string;
  poNo?: string;
  vendorId?: string;
  /** The record it became: invoice id, PO number or GRN number */
  recordRef?: string;
  confirmedBy?: string;
  confirmedAt?: number;
  note?: string;
}
