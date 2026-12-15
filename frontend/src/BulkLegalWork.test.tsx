import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import BulkLegalWork, { bulkHistoryKey, type BulkPlan } from "./BulkLegalWork";
import { callsTo, mockApi } from "./test/api";
import type { WorkspaceOptions } from "./legalTypes";

beforeEach(() => window.localStorage.clear());
const options: WorkspaceOptions = {
  actor: "local",
  role: "admin",
  assignees: ["Анна", "Борис"],
  priorities: {
    low: "Низкий",
    normal: "Обычный",
    high: "Высокий",
    urgent: "Срочный",
  },
  kinds: {
    review: "Проверка",
    objection: "Возражения",
    claim: "Иск",
    enforcement: "ИП",
    other: "Другое",
  },
  statuses: {
    open: "Новое",
    in_progress: "В работе",
    waiting: "Ожидание",
    completed: "Завершено",
  },
  checklists: [{ id: "basic", label: "Базовая проверка", items: [] }],
};
const selections = [
  { document_id: "doc-1", task_id: "task-1", revision: 4 },
  { document_id: "doc-2", task_id: null, revision: null },
];
const plan: BulkPlan = {
  id: "operation-1",
  expires_at: "2026-10-15T10:00:00Z",
  ready: 1,
  entries: [
    {
      document_id: "doc-1",
      filename: "Приказ.pdf",
      status: "ready",
      action: "update",
      message: "Готово к применению",
      changes: { assignee: { before: "Борис", after: "Анна" } },
    },
    {
      document_id: "doc-2",
      filename: "Расчёт.pdf",
      status: "blocked",
      action: null,
      message: "Процессуальный срок защищён",
      changes: {},
    },
  ],
};
const result = {
  id: plan.id,
  completed_at: "2026-10-14T12:00:00Z",
  applied: 1,
  entries: plan.entries.map((e) =>
    e.status === "ready"
      ? { ...e, status: "applied", message: "Применено" }
      : e,
  ),
};

it("previews explicit changes and revisions, then applies the same immutable operation", async () => {
  const fetch = mockApi({
    "POST /legal-bulk/preview": plan,
    "POST /legal-bulk/operation-1/apply": result,
  });
  const onApplied = vi.fn();
  const user = userEvent.setup();
  render(
    <BulkLegalWork
      selections={selections}
      options={options}
      onApplied={onApplied}
      onClose={vi.fn()}
    />,
  );
  expect(
    screen.getByRole("button", { name: "Показать изменения" }),
  ).toBeDisabled();
  await user.selectOptions(
    screen.getByLabelText("Ответственный в пакете"),
    "set",
  );
  await user.selectOptions(screen.getByLabelText("Назначить юриста"), "Анна");
  await user.selectOptions(screen.getByLabelText("Приоритет в пакете"), "high");
  await user.type(
    screen.getByLabelText("Добавить метки через запятую"),
    "Энергия, Проверка",
  );
  await user.click(screen.getByRole("button", { name: "Показать изменения" }));
  expect(await screen.findByText("Готово к применению: 1 из 2")).toBeVisible();
  expect(screen.getByText("Процессуальный срок защищён")).toBeVisible();
  expect(callsTo(fetch, "/legal-bulk/operation-1/apply")).toHaveLength(0);
  const sent = JSON.parse(
    String(callsTo(fetch, "/legal-bulk/preview")[0].init?.body),
  );
  expect(sent.selections).toEqual(selections);
  expect(sent).toMatchObject({
    assignee: "Анна",
    priority: "high",
    add_tags: ["Энергия", "Проверка"],
    due_mode: "keep",
  });
  expect(sent).not.toHaveProperty("status");
  expect(window.localStorage.getItem(bulkHistoryKey("local"))).toBe(plan.id);
  await user.click(
    screen.getByRole("button", { name: "Применить к 1 документам" }),
  );
  expect(
    await screen.findByText("Применено к 1 из 2 документов"),
  ).toBeVisible();
  expect(onApplied).toHaveBeenCalledOnce();
  expect(
    screen.getByRole("button", { name: "Скачать отчёт CSV" }),
  ).toBeEnabled();
});

it("retries the same operation ID after a lost response", async () => {
  let attempts = 0;
  const fetch = mockApi({
    "POST /legal-bulk/preview": plan,
    "POST /legal-bulk/operation-1/apply": () => {
      if (!attempts++) throw new TypeError("Сеть недоступна");
      return result;
    },
  });
  const user = userEvent.setup();
  render(
    <BulkLegalWork
      selections={selections}
      options={options}
      onApplied={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  await user.selectOptions(screen.getByLabelText("Приоритет в пакете"), "high");
  await user.click(screen.getByRole("button", { name: "Показать изменения" }));
  await user.click(
    await screen.findByRole("button", { name: "Применить к 1 документам" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Можно повторить запрос этого пакета",
  );
  await user.click(
    screen.getByRole("button", { name: "Применить к 1 документам" }),
  );
  expect(
    await screen.findByText("Применено к 1 из 2 документов"),
  ).toBeVisible();
  expect(callsTo(fetch, "/legal-bulk/preview")).toHaveLength(1);
  expect(callsTo(fetch, "/legal-bulk/operation-1/apply")).toHaveLength(2);
});

it("reopens the durable result after the dialog was closed", async () => {
  const fetch = mockApi({
    "GET /legal-bulk/operation-1": { preview: plan, result },
  });
  render(
    <BulkLegalWork
      selections={[]}
      options={options}
      resumeId={plan.id}
      onApplied={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  expect(
    await screen.findByText("Применено к 1 из 2 документов"),
  ).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(
    screen.queryByRole("button", { name: /Применить к/ }),
  ).not.toBeInTheDocument();
});

it("does not interpret a blank assigned name as clearing the assignee", async () => {
  const fetch = mockApi({});
  const user = userEvent.setup();
  render(
    <BulkLegalWork
      selections={selections}
      options={{ ...options, assignees: null }}
      onApplied={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  await user.selectOptions(
    screen.getByLabelText("Ответственный в пакете"),
    "set",
  );
  await user.type(screen.getByLabelText("Назначить юриста"), "   ");
  await user.click(screen.getByRole("button", { name: "Показать изменения" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Введите имя юриста",
  );
  expect(fetch).not.toHaveBeenCalled();
});

it("reports a stale document rather than displaying a false success", async () => {
  mockApi({
    "POST /legal-bulk/preview": plan,
    "POST /legal-bulk/operation-1/apply": {
      ...result,
      applied: 0,
      entries: [
        {
          ...plan.entries[0],
          status: "blocked",
          message: "Поручение изменилось. Обновите выбор.",
        },
        plan.entries[1],
      ],
    },
  });
  const user = userEvent.setup();
  render(
    <BulkLegalWork
      selections={selections}
      options={options}
      onApplied={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  await user.selectOptions(screen.getByLabelText("Приоритет в пакете"), "high");
  await user.click(screen.getByRole("button", { name: "Показать изменения" }));
  await user.click(
    await screen.findByRole("button", { name: "Применить к 1 документам" }),
  );
  await waitFor(() =>
    expect(screen.getByText("Применено к 0 из 2 документов")).toBeVisible(),
  );
  expect(screen.getByText(/Поручение изменилось/)).toBeVisible();
});
