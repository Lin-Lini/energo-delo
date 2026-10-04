import { vi } from "vitest";
import type {
  DocumentDetail,
  DocumentSummary,
  MailItem,
  Overview,
} from "../types";

type Route = unknown | ((request: { url: URL; init?: RequestInit }) => unknown);

/**
 * Подменяет fetch: ключ маршрута — «МЕТОД /путь» без префикса /api и без query.
 * Значение — тело ответа или функция, которая его возвращает.
 */
export function mockApi(routes: Record<string, Route>) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const key = `${init?.method || "GET"} ${url.pathname.replace(/^\/api/, "")}`;
      if (!(key in routes))
        return Response.json(
          { detail: `Нет мока для ${key}` },
          { status: 404 },
        );
      const route = routes[key];
      const body = typeof route === "function" ? route({ url, init }) : route;
      return Response.json(body);
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** Все вызовы fetch к указанному пути. */
export function callsTo(fetchMock: ReturnType<typeof mockApi>, path: string) {
  return fetchMock.mock.calls
    .map(([input, init]) => ({
      url: new URL(String(input), "http://localhost"),
      init,
    }))
    .filter(({ url }) => url.pathname === `/api${path}`);
}

export function makeDocument(
  overrides: Partial<DocumentSummary> = {},
): DocumentSummary {
  return {
    id: "doc-1",
    revision: 1,
    filename: "ocr/orders_scan/ocr_001.pdf",
    document_type: "court_order",
    status: "ready",
    needs_lawyer: false,
    pages_count: 2,
    field_count: 18,
    missing_count: 2,
    issue_count: 0,
    created_at: "2026-10-04T10:00:00Z",
    batch_id: "batch-1",
    recipient_status: null,
    ...overrides,
  };
}

export function makeDetail(
  overrides: Partial<DocumentDetail> = {},
): DocumentDetail {
  return {
    ...makeDocument(),
    result: {
      document_type: "court_order",
      table: "ocr",
      fields: {
        фамилия: {
          value: "Иванова",
          confidence: 0.9,
          status: "uncertain",
          evidence: { page: 2, quote: "должник Иванова", method: "ocr" },
        },
        дело_номер: {
          value: "2-1/2020",
          confidence: 1,
          status: "ok",
          evidence: { page: 1, quote: "Дело № 2-1/2020", method: "rule" },
        },
        инн: { value: null, confidence: 0, status: "missing", evidence: null },
      },
      issues: [],
      markers: [],
      needs_lawyer: false,
      pages: [
        { number: 1, text: "Судебный приказ", method: "text", confidence: 1 },
        { number: 2, text: "должник Иванова", method: "ocr", confidence: 0.8 },
      ],
      engine: "local-rules",
    },
    reviewed: false,
    audit: [],
    sha256: "abc123",
    ...overrides,
  };
}

export function makeOverview(overrides: Partial<Overview> = {}): Overview {
  return {
    total: 2,
    processed: 2,
    review: 1,
    lawyer: 1,
    pending_lawyer: 1,
    errors: 0,
    pages: 4,
    ocr_pages: 1,
    by_type: { court_order: 1, legal_act: 1 },
    model: {
      provider: "local",
      name: "Tesseract + правила",
      available: true,
      profile: "local",
      configured: true,
      check: null,
    },
    mail_mode: "local",
    processing: false,
    ...overrides,
  };
}

export function makeMail(overrides: Partial<MailItem> = {}): MailItem {
  return {
    id: "mail-1",
    document_id: "doc-2",
    filename: "legal_acts/Акт_01.pdf",
    to: "lawyer@demo.local",
    subject: "Требуется проверка юриста: Акт_01.pdf",
    status: "local",
    created_at: "2026-10-04T10:00:00Z",
    attachments: ["Акт_01.pdf"],
    ...overrides,
  };
}
