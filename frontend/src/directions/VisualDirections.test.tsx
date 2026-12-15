import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { mockApi, callsTo } from "../test/api";
import type { QueueItem, QueuePage } from "../legalTypes";
import VisualDirections from "./VisualDirections";

const document = (
  id: string,
  filename: string,
  caseNumber: string,
): QueueItem["document"] => ({
  id,
  filename,
  status: "ready",
  reviewed: false,
  created_at: "2026-10-15T00:00:00Z",
  needs_lawyer: true,
  document_type: "court_order",
  field_count: 1,
  issue_count: 0,
  issues: [],
  facts: {
    дело_номер: {
      value: caseNumber,
      confidence: 1,
      status: "extracted",
      evidence: { page: 1, quote: `Дело ${caseNumber}` },
    },
  },
});
const first: QueueItem = {
  document: document("doc-a", "Первый.pdf", "2-101/2026"),
  task: null,
};
const second: QueueItem = {
  document: document("doc-b", "Второй.pdf", "2-202/2026"),
  task: {
    id: "task-b",
    document_id: "doc-b",
    revision: 4,
    assignee: "Анна",
    status: "waiting",
    priority: "high",
    kind: "review",
    title: "Проверить второй документ",
    due_at: "2026-10-20T16:00:00+03:00",
    due_note: "",
    tags: [],
    checklist: [],
    comment: "",
    resolution: "",
    reason: "",
    created_at: "2026-10-15T00:00:00Z",
    updated_at: "2026-10-15T00:00:00Z",
  },
};
const queue: QueuePage = {
  items: [first, second],
  total: 2,
  page: 1,
  page_size: 100,
  summary: {
    total: 2,
    unassigned: 1,
    active: 1,
    waiting: 1,
    completed: 0,
    overdue: 0,
  },
};
beforeEach(() =>
  window.history.replaceState(null, "", "/visual-directions.html"),
);

it("keeps the selected document when changing composition and never writes to the API", async () => {
  const api = mockApi({ "GET /legal-workspace": queue });
  const user = userEvent.setup();
  render(<VisualDirections />);
  await user.click(
    await screen.findByRole("button", { name: "Выбрать документ: Второй.pdf" }),
  );
  await user.click(screen.getByRole("button", { name: "01 Маршрут" }));
  const inspector = within(
    screen.getByRole("complementary", { name: "Выбранный документ" }),
  );
  expect(inspector.getByRole("heading", { name: "2-202/2026" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "03 Картотека" }));
  expect(
    screen.getByRole("button", { name: "Раскрыть документ: Второй.pdf" }),
  ).toHaveAttribute("aria-expanded", "true");
  expect(callsTo(api, "/legal-workspace")).toHaveLength(1);
  expect(
    api.mock.calls.every(([, init]) => !init?.method || init.method === "GET"),
  ).toBe(true);
});

it("filters by known facts and assignee, handles an empty result, and does not make new requests", async () => {
  const api = mockApi({ "GET /legal-workspace": queue });
  const user = userEvent.setup();
  render(<VisualDirections />);
  await screen.findByRole("button", { name: "Выбрать документ: Второй.pdf" });
  const search = screen.getByRole("textbox", {
    name: "Найти документ в макете",
  });
  await user.type(search, "Анна");
  expect(
    screen.queryByRole("button", { name: "Выбрать документ: Первый.pdf" }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Без поручения" }));
  expect(screen.getByText(/По этим условиям документов нет/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Все" }));
  await user.clear(search);
  await user.type(search, "2-101");
  expect(
    screen.getByRole("button", { name: "Выбрать документ: Первый.pdf" }),
  ).toBeVisible();
  expect(callsTo(api, "/legal-workspace")).toHaveLength(1);
});

it("shows the selected field's actual source quote rather than inventing a document page", async () => {
  const withFields: QueueItem = {
    ...first,
    document: {
      ...first.document,
      facts: {
        ...first.document.facts,
        дз_осн: {
          value: 1200,
          confidence: 0.9,
          status: "extracted",
          evidence: { page: 2, quote: "Основной долг 1200 рублей" },
        },
      },
    },
  };
  mockApi({ "GET /legal-workspace": { ...queue, items: [withFields] } });
  render(<VisualDirections />);
  await userEvent.click(
    await screen.findByRole("button", { name: "Поле: Основной долг, ₽" }),
  );
  const source = within(
    screen.getByRole("region", { name: "Извлечённый фрагмент документа" }),
  );
  expect(source.getByText("Основной долг 1200 рублей")).toBeVisible();
  expect(source.getByText(/Не изображение оригинала/)).toBeVisible();
  expect(source.getByRole("link", { name: "Оригинал" })).toHaveAttribute(
    "href",
    "/api/documents/doc-a/file",
  );
});

it("reports a failed read and can retry without substituting made-up data", async () => {
  let failed = true;
  const api = mockApi({
    "GET /legal-workspace": () => {
      if (failed) throw new Error("Временно недоступно");
      return queue;
    },
  });
  render(<VisualDirections />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Временно недоступно",
  );
  failed = false;
  await userEvent.click(
    screen.getByRole("button", { name: "Повторить загрузку" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Выбрать документ: Второй.pdf" }),
    ).toBeVisible(),
  );
  expect(callsTo(api, "/legal-workspace")).toHaveLength(2);
});
