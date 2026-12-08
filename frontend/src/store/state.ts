import type {
  AppNotification,
  Catalog,
  DocRecord,
  AuditEntry,
  FeedItem,
  GRN,
  History,
  Invoice,
  KpiSnapshot,
  PO,
  ProcessingState,
  ReplyProcessingState,
  Role,
  Settings,
  Thread,
  Toast,
  Vendor,
} from '../types';

export type Speed = 1 | 2 | 4;

export interface AppData {
  epoch: number;
  vendors: Record<string, Vendor>;
  /** Reference data for creating new invoices (served by the backend). */
  catalog: Catalog;
  invoices: Record<string, Invoice>;
  pos: Record<string, PO>;
  /** GRNs keyed by PO number */
  grns: Record<string, GRN>;
  threads: Thread[];
  /** Uploaded documents (Upload page): files, what was read from them, and what they became */
  documents: DocRecord[];
  audit: AuditEntry[];
  feed: FeedItem[];
  notifications: AppNotification[];
  toasts: Toast[];
  settings: Settings;
  role: Role;
  speed: Speed;
  processing: ProcessingState | null;
  replyProcessing: ReplyProcessingState | null;
  history: History;
  yesterday: KpiSnapshot;
  counters: { invoice: number; po: number; grn: number; cn: number; newTpl: number; doc: number };
}
