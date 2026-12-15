export type PageName =
  "registry" | "mail" | "quality" | "settings" | "copilot" | "legal";
export type DocumentType =
  | "court_order"
  | "execution_writ"
  | "writ"
  | "fssp"
  | "legal_act"
  | "unknown"
  | string;
export type DocumentStatus =
  "queued" | "processing" | "ready" | "review" | "error";

export interface DocumentSummary {
  revision: number;
  id: string;
  filename: string;
  document_type: DocumentType;
  status: DocumentStatus;
  needs_lawyer: boolean;
  pages_count: number;
  field_count: number;
  missing_count: number;
  issue_count: number;
  created_at: string;
  batch_id: string;
  recipient_status:
    "pending" | "sent" | "local" | "failed" | "uncertain" | "sending" | null;
}

export interface Field {
  value: string | number | boolean | null;
  confidence: number;
  status: string;
  evidence?: {
    page?: number;
    quote?: string;
    locator?: string;
    method?: string;
  } | null;
}

export interface DocumentDetail extends DocumentSummary {
  result: {
    document_type: DocumentType;
    table: string;
    fields: Record<string, Field>;
    issues: {
      code: string;
      message: string;
      field?: string;
      severity: string;
    }[];
    markers: {
      marker_id: number;
      phrase: string;
      quote: string;
      page?: number;
      confidence: number;
      context?: string;
    }[];
    needs_lawyer: boolean;
    pages: {
      number: number;
      text: string;
      method: string;
      confidence: number | null;
    }[];
    engine: string;
  } | null;
  reviewed: boolean;
  audit: {
    action?: string;
    created_at?: string;
    timestamp?: string;
    detail?: unknown;
    [key: string]: unknown;
  }[];
  sha256: string;
  error?: string;
}

export interface Overview {
  total: number;
  processed: number;
  review: number;
  lawyer: number;
  pending_lawyer: number;
  errors: number;
  pages: number;
  ocr_pages: number;
  by_type: Record<string, number>;
  model: {
    provider: string;
    name: string;
    available: boolean | null;
    profile: string;
    configured: boolean;
    check: { available: boolean; message: string; status: string } | null;
  };
  mail_mode: string;
  processing: boolean;
}

export interface Batch {
  id: string;
  status: string;
  total: number;
  done: number;
  created_at: string;
}

export interface MailItem {
  id: string;
  document_id: string;
  filename: string;
  to: string;
  subject: string;
  status: string;
  created_at: string;
  error?: string;
  attachments: string[];
}

export interface Evaluation {
  available?: boolean;
  [key: string]: unknown;
}

/** Python source offsets count Unicode code points, including characters outside the BMP. */
export interface SourceTarget {
  page: number;
  quote: string;
  revision?: number;
  start?: number | null;
  end?: number | null;
  page_text_sha256?: string | null;
}

export interface SourceMatch extends SourceTarget {
  start: number;
  end: number;
  snippet: { text: string; start: number; end: number };
  boxes?: [number, number, number, number][];
}
