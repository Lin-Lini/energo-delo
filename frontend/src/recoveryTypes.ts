import type { QueueDocument, LegalTask } from "./legalTypes";
export const MATTER_ROLES = {
  creditor: "Взыскатель",
  debtor: "Должник",
  other: "Иная сторона",
};
export const MATTER_STATUSES = {
  active: "В работе",
  on_hold: "Ожидание",
  closed: "Закрыто",
};
export const ACTION_STATUSES = {
  open: "Новое",
  in_progress: "В работе",
  waiting: "Ожидание",
  completed: "Завершено",
  cancelled: "Отменено",
};
export interface Matter {
  id: string;
  title: string;
  company: string;
  company_role: keyof typeof MATTER_ROLES;
  counterparty: string;
  account: string;
  contract: string;
  owner: string;
  status: keyof typeof MATTER_STATUSES;
  notes: string;
  revision: number;
  created_by: string;
  created_at: string;
  updated_at: string;
  summary: {
    documents: number;
    court: number;
    enforcement: number;
    open_actions: number;
    overdue: number;
    next_due_at: string | null;
  };
}
export interface Proceeding {
  id: string;
  kind: "court" | "enforcement";
  number: string;
  authority: string;
  stage: string;
  status: "active" | "closed";
  parent_id: string | null;
  source_document_id: string | null;
  source_document_revision: number | null;
  source_changed: boolean;
}
export interface MatterDocument {
  document: QueueDocument & { revision: number };
  proceeding_id: string | null;
  confirmed_by: string;
  confirmed_at: string;
  source_changed: boolean;
}
export interface MatterAction {
  id: string;
  title: string;
  assignee: string;
  status: keyof typeof ACTION_STATUSES;
  due_at: string | null;
  due_note: string;
  proceeding_id: string | null;
  comment: string;
  resolution: string;
  created_at: string;
  updated_at: string;
}
export interface MatterDetail extends Matter {
  proceedings: Proceeding[];
  documents: MatterDocument[];
  tasks: LegalTask[];
  actions: MatterAction[];
  deadlines: {
    id: string;
    origin: "task" | "action";
    title: string;
    document_id: string | null;
    due_at: string;
    due_note: string;
    assignee: string;
    status: string;
    deadline_calculation: LegalTask["deadline_calculation"];
  }[];
  audit: {
    id: number;
    actor: string;
    action: string;
    payload: unknown;
    created_at: string;
  }[];
  audit_truncated: boolean;
}
export interface MatterPage {
  items: Matter[];
  total: number;
  page: number;
  page_size: number;
}
export type DocumentChoice = {
  id: string;
  revision: number;
  filename: string;
  document_type: string;
  status: string;
};
export function documentChoice(value: DocumentChoice): DocumentChoice {
  return {
    id: value.id,
    revision: value.revision,
    filename: value.filename,
    document_type: value.document_type,
    status: value.status,
  };
}
