import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import App from "./App";
import {
  callsTo,
  makeDocument,
  makeMail,
  makeOverview,
  mockApi,
} from "./test/api";

function api() {
  return mockApi({
    "GET /recoveries": { items: [], total: 0, page: 1, page_size: 20 },
    "GET /legal-workspace/options": {
      actor: "Анна",
      role: "admin",
      assignees: [],
      priorities: { high: "Высокий" },
      statuses: { in_progress: "В работе" },
      kinds: { review: "Проверка" },
      checklists: [],
    },
    "GET /legal-workspace": {
      items: [
        {
          document: { ...makeDocument(), facts: {}, issues: [] },
          task: {
            id: "task-1",
            document_id: "doc-1",
            revision: 2,
            title: "Сверить реквизиты",
            kind: "review",
            status: "in_progress",
            priority: "high",
            assignee: "Анна",
            tags: [],
            checklist: [],
            comment: "",
            resolution: "",
            reason: "",
            due_note: "",
            due_at: null,
            created_at: "2026-10-01T09:00:00Z",
            updated_at: "2026-10-01T09:00:00Z",
          },
        },
      ],
      total: 1,
      page: 1,
      page_size: 20,
      summary: {
        total: 1,
        unassigned: 0,
        active: 1,
        waiting: 0,
        completed: 0,
        overdue: 0,
      },
    },
    "PATCH /legal-tasks/task-1": ({ init }: { init?: RequestInit }) => ({
      ...JSON.parse(String(init?.body)),
      id: "task-1",
      document_id: "doc-1",
      revision: 3,
    }),
    "GET /overview": makeOverview(),
    "GET /batches": [],
    "GET /outbox": [makeMail()],
    "GET /documents": { items: [makeDocument()], total: 1, page: 1 },
    "GET /settings": { mail_to: "lawyer@demo.local", auto_mail: true },
    "GET /evaluation": { available: false },
  });
}

describe("App", () => {
  it("открывается на журнале и даёт явное действие для документа", async () => {
    api();
    render(<App />);

    expect(
      screen.getByRole("heading", { level: 1, name: "Работа с документами" }),
    ).toBeVisible();
    expect(
      await screen.findByRole("button", {
        name: "Открыть поручение: ocr_001.pdf",
      }),
    ).toBeVisible();
    expect(
      screen.getByRole("table", { name: "Документы: В работе" }),
    ).toBeVisible();
  });

  it("переключает разделы через меню", async () => {
    api();
    render(<App />);
    const [sidebar] = screen.getAllByRole("navigation", {
      name: "Основная навигация",
    });

    await userEvent.click(
      sidebar.querySelector<HTMLButtonElement>('[title="Почта юристу"]')!,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Почта юристу" }),
    ).toBeVisible();
    expect(
      await screen.findByText(/Требуется проверка юриста/, { selector: "h2" }),
    ).toBeVisible();

    await userEvent.click(
      sidebar.querySelector<HTMLButtonElement>('[title="Настройки"]')!,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Настройки" }),
    ).toBeVisible();
    expect(
      await screen.findByText("lawyer@demo.local", { selector: "dd" }),
    ).toBeVisible();
  });

  it("сообщает, если сервер недоступен", async () => {
    mockApi({});
    render(<App />);
    expect(
      await screen.findByText("Нет соединения с сервером обработки"),
    ).toBeVisible();
  });

  it("открывает исследовательский отчёт из настроек и возвращает обратно", async () => {
    const fetchMock = api();
    render(<App />);
    const navs = screen.getAllByRole("navigation", {
      name: "Основная навигация",
    });
    for (const nav of navs) {
      expect(within(nav).getAllByRole("button")).toHaveLength(5);
      expect(
        within(nav).queryByRole("button", { name: /Качество/ }),
      ).not.toBeInTheDocument();
    }
    expect(callsTo(fetchMock, "/evaluation")).toHaveLength(0);
    await userEvent.click(
      within(navs[0]).getByRole("button", { name: "Настройки" }),
    );
    expect(callsTo(fetchMock, "/evaluation")).toHaveLength(0);
    await userEvent.click(
      screen.getByRole("button", { name: "Отчёт о качестве распознавания" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Качество извлечения" }),
    ).toBeVisible();
    await waitFor(() =>
      expect(callsTo(fetchMock, "/evaluation")).toHaveLength(1),
    );
    for (const nav of navs) {
      expect(
        within(nav).getByRole("button", { name: "Настройки" }),
      ).toHaveAttribute("aria-current", "page");
    }
    await userEvent.click(
      screen.getByRole("button", { name: "Назад в настройки" }),
    );
    expect(screen.getByRole("heading", { name: "Настройки" })).toBeVisible();
  });
});

it("защищает заметки при смене раздела и снимает защиту только после сохранения", async () => {
  const fetchMock = api();
  const user = userEvent.setup();
  render(<App />);
  await user.click(
    await screen.findByRole("button", {
      name: "Открыть поручение: ocr_001.pdf",
    }),
  );
  await user.type(screen.getByLabelText("Рабочие заметки"), "Сверить вручную");
  await user.click(
    screen.getByRole("button", { name: /Зафиксировать результат/ }),
  );
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Рабочие заметки")).toHaveValue(
    "Сверить вручную",
  );
  const nav = within(
    screen.getAllByRole("navigation", { name: "Основная навигация" })[0],
  );
  await user.click(nav.getByRole("button", { name: /Реестр документов/ }));
  const dialog = await screen.findByRole("alertdialog", {
    name: "Сначала сохраните изменения",
  });
  expect(
    within(dialog).getByRole("button", { name: "Продолжить редактирование" }),
  ).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Рабочие заметки")).toHaveValue(
    "Сверить вручную",
  );
  expect(callsTo(fetchMock, "/legal-tasks/task-1")).toHaveLength(0);
  await user.click(screen.getByRole("tab", { name: "Поручение" }));
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Документы дела" })).toHaveFocus();
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  await user.keyboard("{Enter}");
  await user.click(
    await screen.findByRole("button", { name: "Продолжить редактирование" }),
  );
  expect(screen.getByRole("tab", { name: "Поручение" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await user.click(screen.getByRole("button", { name: "Сохранить поручение" }));
  await waitFor(() =>
    expect(screen.getByText("Изменения сохранены")).toBeVisible(),
  );
  expect(callsTo(fetchMock, "/legal-tasks/task-1")).toHaveLength(1);
  await user.click(nav.getByRole("button", { name: /Реестр документов/ }));
  expect(
    screen.getByRole("heading", { level: 1, name: "Реестр документов" }),
  ).toBeVisible();
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
});

it("требует явного отказа от правок при закрытии карточки", async () => {
  const fetchMock = api();
  const user = userEvent.setup();
  render(<App />);
  await user.click(
    await screen.findByRole("button", {
      name: "Открыть поручение: ocr_001.pdf",
    }),
  );
  await user.type(
    screen.getByLabelText("Новый пункт проверки"),
    "Новый несохранённый пункт",
  );
  await user.click(screen.getByRole("button", { name: "Закрыть поручение" }));
  await user.click(
    await screen.findByRole("button", { name: "Перейти без сохранения" }),
  );
  expect(
    screen.getByRole("table", { name: "Документы: В работе" }),
  ).toBeVisible();
  expect(callsTo(fetchMock, "/legal-tasks/task-1")).toHaveLength(0);
});

it("открывает взыскания из работы и защищает черновик при выходе", async () => {
  const fetchMock = api();
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Взыскания" }));
  await user.click(
    await screen.findByRole("button", { name: "Создать взыскание" }),
  );
  await user.type(
    screen.getByLabelText("Компания", { exact: true }),
    "Учебная компания",
  );
  const nav = within(
    screen.getAllByRole("navigation", { name: "Основная навигация" })[0],
  );
  await user.click(nav.getByRole("button", { name: /Реестр документов/ }));
  const dialog = await screen.findByRole("alertdialog", {
    name: "Сначала сохраните изменения",
  });
  await user.click(
    within(dialog).getByRole("button", { name: "Продолжить редактирование" }),
  );
  expect(screen.getByLabelText("Компания", { exact: true })).toHaveValue(
    "Учебная компания",
  );
  await user.click(screen.getByRole("button", { name: "К списку взысканий" }));
  await user.click(
    await screen.findByRole("button", { name: "Перейти без сохранения" }),
  );
  expect(
    await screen.findByRole("heading", { name: "Взыскания" }),
  ).toBeVisible();
  expect(
    callsTo(fetchMock, "/recoveries").every(
      (call) => !call.init?.method || call.init.method === "GET",
    ),
  ).toBe(true);
});
