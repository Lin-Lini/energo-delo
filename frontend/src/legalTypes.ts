import type { Field, DocumentStatus } from "./types";

export type TaskStatus = "open" | "in_progress" | "waiting" | "completed";
export type TaskPriority = "low" | "normal" | "high" | "urgent";
export type TaskKind =
  "review" | "objection" | "claim" | "enforcement" | "other";
export interface ChecklistItem {
  id: string;
  label: string;
  done: boolean;
  required: boolean;
}
export interface DeadlineInput {
  rule_id: string;
  received_on: string;
  timezone: string;
  receipt_note: string;
  confirmed: boolean;
  additional_nonworking: { date: string; reason: string }[];
}
export interface DeadlineRule {
  id: string;
  label: string;
  days: number;
  basis: string;
  anchor_label: string;
  condition: string;
}
export interface DeadlineCalculation {
  input: DeadlineInput;
  rule: DeadlineRule;
  version: string;
  calendar_version: string;
  verified_on: string;
  starts_on: string;
  first_counted_on: string;
  due_date: string;
  due_at: string;
  counted_days: number;
  skipped_days: number;
  trace: {
    date: string;
    counted: boolean;
    number: number | null;
    reason: string;
  }[];
  sources: { title: string; url: string }[];
  limits: string[];
}
export interface DeadlineOptions {
  rules: DeadlineRule[];
  years: number[];
  timezones: Record<string, string>;
  version: string;
  sources: { title: string; url: string }[];
  limits: string[];
}
export interface LegalTask {
  id: string;
  document_id: string;
  revision: number;
  assignee: string;
  status: TaskStatus;
  priority: TaskPriority;
  kind: TaskKind;
  title: string;
  due_at: string | null;
  due_note: string;
  deadline_calculation?: DeadlineCalculation | null;
  tags: string[];
  checklist: ChecklistItem[];
  comment: string;
  resolution: string;
  reason: string;
  created_at: string;
  updated_at: string;
}
export interface QueueDocument {
  id: string;
  filename: string;
  status: DocumentStatus;
  reviewed: boolean;
  created_at: string;
  needs_lawyer: boolean;
  document_type: string;
  field_count: number;
  issue_count: number;
  facts: Record<string, Field>;
  issues: { code: string; message: string; field?: string; severity: string }[];
}
export interface QueueItem {
  document: QueueDocument;
  task: LegalTask | null;
}
export interface QueuePage {
  items: QueueItem[];
  total: number;
  page: number;
  page_size: number;
  summary: {
    total: number;
    unassigned: number;
    active: number;
    waiting: number;
    completed: number;
    overdue: number;
  };
}
export interface WorkspaceOptions {
  actor: string;
  role: "admin" | "lawyer" | "operator";
  assignees: string[] | null;
  priorities: Record<TaskPriority, string>;
  kinds: Record<TaskKind, string>;
  statuses: Record<TaskStatus, string>;
  checklists: { id: string; label: string; items: ChecklistItem[] }[];
}
export interface CaseView {
  documents: {
    id: string;
    filename: string;
    document_type: string;
    date: string | null;
    fields: Record<string, Field>;
  }[];
  differences: Record<
    string,
    { document_id: string; field: string; value: string | number }[]
  >;
  requires_review: boolean;
  truncated: boolean;
  note: string;
}
export interface RelatedDocuments {
  candidates: {
    document_id: string;
    filename: string;
    case_numbers: string[];
  }[];
  confirmed_links: {
    source_id: string;
    target_id: string;
    relation: "same_case" | "related";
    actor: string;
    created_at: string;
  }[];
}
