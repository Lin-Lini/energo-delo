import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import LegalWorkspace from "./LegalWorkspace";
import LegalTaskEditor from "./LegalTaskEditor";
import LegalCasePanel from "./LegalCasePanel";
import { callsTo, mockApi } from "./test/api";
import type {
  LegalTask,
  QueueItem,
  QueuePage,
  WorkspaceOptions,
} from "./legalTypes";

const options: WorkspaceOptions = {
  actor: "Анна",
  role: "admin",
  assignees: ["Анна", "Борис"],
  priorities: {
    low: "Низкий",
    normal: "Обычный",
    high: "Высокий",
    urgent: "Срочный",
  },
  kinds: {
    review: "Проверка документа",
    objection: "Возражения",
    claim: "Исковая работа",
    enforcement: "Исполнительное производство",
    other: "Другое",
  },
  statuses: {
    open: "Новое",
    in_progress: "В работе",
    waiting: "Ожидание",
    completed: "Завершено",
  },
  checklists: [
    {
      id: "basic",
      label: "Базовая проверка",
      items: [
        {
          id: "source",
          label: "Сверить оригинал",
          done: false,
          required: true,
        },
      ],
    },
  ],
};
const task: LegalTask = {
  id: "task-1",
  document_id: "doc-1",
  revision: 2,
  assignee: "Анна",
  status: "in_progress",
  priority: "high",
  kind: "review",
  title: "Проверить суммы",
  due_at: "2026-10-15T09:00:00+03:00",
  due_note: "Внутренний контроль",
  tags: ["Долг"],
  checklist: [
    { id: "source", label: "Сверить оригинал", done: false, required: true },
  ],
  comment: "Первичная заметка",
  resolution: "",
  reason: "",
  created_at: "2026-10-01T09:00:00Z",
  updated_at: "2026-10-02T09:00:00Z",
};
const item: QueueItem = {
  document: {
    id: "doc-1",
    filename: "Приказ.pdf",
    status: "review",
    reviewed: false,
    created_at: "2026-10-01T09:00:00Z",
    needs_lawyer: true,
    document_type: "court_order",
    field_count: 2,
    issue_count: 1,
    issues: [
      { code: "uncertain", message: "Сверьте сумму", severity: "warning" },
    ],
    facts: {
      дело_номер: {
        value: "2-12/2026",
        confidence: 1,
        status: "extracted",
        evidence: { page: 1, quote: "Дело 2-12/2026" },
      },
      дз_осн: {
        value: 12000,
        confidence: 0.4,
        status: "uncertain",
        evidence: { page: 2, quote: "Просит взыскать 12000 рублей" },
      },
    },
  },
  task,
};
const queue: QueuePage = {
  items: [item],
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
};

describe("Рабочая очередь юриста", () => {
  it("открывает поручение с источниками и передаёт фильтры на сервер", async () => {
    const api = mockApi({
      "GET /legal-workspace/options": options,
      "GET /legal-workspace": queue,
    });
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const onOpen = vi.fn();
    render(
      <LegalWorkspace
        lastUpdate={0}
        initialDocumentId={null}
        onOpen={onOpen}
        notify={() => {}}
      />,
    );
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Открыть поручение: Приказ.pdf",
      }),
    );
    expect(
      screen.getByRole("region", { name: "Карточка юридической работы" }),
    ).toHaveFocus();
    await userEvent.click(screen.getByText("Сверить реквизиты и источники"));
    expect(screen.getByText("Требует проверки")).toBeVisible();
    await userEvent.click(screen.getByText("Показать источник · стр. 2"));
    expect(screen.getByText("Просит взыскать 12000 рублей")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Открыть оригинал и поля" }),
    );
    expect(onOpen).toHaveBeenCalledWith("doc-1");
    expect(
      screen.queryByRole("table", { name: "Документы: В работе" }),
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Закрыть поручение" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Открыть поручение: Приказ.pdf" }),
      ).toHaveFocus(),
    );
    const filters = within(
      screen.getByRole("region", { name: "Фильтры рабочей очереди" }),
    );
    await userEvent.click(filters.getByText("Фильтры и подборки"));
    await userEvent.click(filters.getByText("Дополнительные фильтры"));
    await userEvent.selectOptions(
      filters.getByLabelText("Приоритет"),
      "urgent",
    );
    await userEvent.selectOptions(filters.getByLabelText("Срок"), "overdue");
    await waitFor(() =>
      expect(
        callsTo(api, "/legal-workspace").at(-1)?.url.searchParams.get("due"),
      ).toBe("overdue"),
    );
    expect(
      callsTo(api, "/legal-workspace").at(-1)?.url.searchParams.get("priority"),
    ).toBe("urgent");
    expect(
      callsTo(api, "/legal-workspace").at(-1)?.url.searchParams.get("page"),
    ).toBe("1");
    // Свернутые условия остаются видимыми и удаляются без раскрытия панели.
    await userEvent.click(filters.getByText("Фильтры и подборки"));
    expect(filters.getByLabelText("Приоритет")).not.toBeVisible();
    await userEvent.click(
      filters.getByRole("button", {
        name: "Убрать фильтр: Приоритет: Срочный",
      }),
    );
    await waitFor(() =>
      expect(
        callsTo(api, "/legal-workspace")
          .at(-1)
          ?.url.searchParams.get("priority"),
      ).toBe("all"),
    );
    expect(
      callsTo(api, "/legal-workspace").at(-1)?.url.searchParams.get("due"),
    ).toBe("overdue");
  });

  it("не теряет несохранённую заметку при обнаружении чужой ревизии", async () => {
    const notify = vi.fn();
    const props = { item, options, onSaved: vi.fn(), notify };
    const view = render(<LegalTaskEditor {...props} />);
    const notes = screen.getByLabelText("Рабочие заметки");
    await userEvent.clear(notes);
    await userEvent.type(notes, "Мой несохранённый вывод");
    view.rerender(
      <LegalTaskEditor
        {...props}
        item={{
          ...item,
          task: { ...task, revision: 3, comment: "Правка коллеги" },
        }}
      />,
    );
    expect(notes).toHaveValue("Мой несохранённый вывод");
    expect(
      screen.getByRole("button", { name: "Сохранить поручение" }),
    ).toBeDisabled();
    await userEvent.click(
      screen.getByRole("button", { name: "Загрузить актуальное" }),
    );
    expect(screen.getByLabelText("Рабочие заметки")).toHaveValue(
      "Правка коллеги",
    );
    expect(
      screen.getByRole("button", { name: "Сохранить поручение" }),
    ).toBeEnabled();
  });

  it("отправляет отметки, результат, ревизию и явное удаление срока", async () => {
    const api = mockApi({
      "PATCH /legal-tasks/task-1": {
        ...task,
        revision: 3,
        status: "completed",
      },
    });
    render(
      <LegalTaskEditor
        item={item}
        options={options}
        onSaved={() => {}}
        notify={() => {}}
      />,
    );
    await userEvent.click(
      screen.getByRole("checkbox", { name: /Сверить оригинал/ }),
    );
    await userEvent.selectOptions(screen.getByLabelText("Статус"), "completed");
    await userEvent.type(
      screen.getByLabelText("Результат юридической работы"),
      "Реквизиты сверены",
    );
    await userEvent.clear(screen.getByLabelText(/Срок исполнения/));
    await userEvent.click(
      screen.getByRole("button", { name: "Сохранить поручение" }),
    );
    await waitFor(() =>
      expect(callsTo(api, "/legal-tasks/task-1")).toHaveLength(1),
    );
    const body = JSON.parse(
      String(callsTo(api, "/legal-tasks/task-1")[0].init?.body),
    );
    expect(body).toMatchObject({
      revision: 2,
      status: "completed",
      resolution: "Реквизиты сверены",
      due_at: null,
    });
    expect(body.checklist[0].done).toBe(true);
  });

  it("делает чужое задание доступным юристу только для чтения", () => {
    render(
      <LegalTaskEditor
        item={item}
        options={{ ...options, role: "lawyer", actor: "Борис" }}
        onSaved={() => {}}
        notify={() => {}}
      />,
    );
    expect(screen.getByLabelText("Рабочие заметки")).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Сохранить поручение" }),
    ).toBeDisabled();
  });

  it("при ручном поручении требует основание и даёт свой чек-лист", async () => {
    const api = mockApi({ "POST /legal-tasks": task });
    render(
      <LegalTaskEditor
        item={{
          ...item,
          document: { ...item.document, needs_lawyer: false },
          task: null,
        }}
        options={options}
        onSaved={() => {}}
        notify={() => {}}
      />,
    );
    await userEvent.type(
      screen.getByLabelText("Основание ручного поручения"),
      "Проверить состав взыскания",
    );
    await userEvent.type(
      screen.getByLabelText("Новый пункт проверки"),
      "Запросить оригинал",
    );
    await userEvent.click(screen.getByRole("button", { name: "Добавить" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Создать поручение" }),
    );
    await waitFor(() => expect(callsTo(api, "/legal-tasks")).toHaveLength(1));
    const body = JSON.parse(String(callsTo(api, "/legal-tasks")[0].init?.body));
    expect(body.reason).toBe("Проверить состав взыскания");
    expect(body.checklist).toHaveLength(2);
  });

  it("подтверждает связь только по нажатию сотрудника", async () => {
    const api = mockApi({
      "GET /documents/doc-1/case": {
        documents: [
          {
            id: "doc-1",
            filename: "Приказ.pdf",
            document_type: "court_order",
            date: "2026-10-01",
            fields: {},
          },
        ],
        differences: {},
        requires_review: false,
        truncated: false,
        note: "",
      },
      "GET /documents/doc-1/related": {
        candidates: [
          {
            document_id: "doc-2",
            filename: "Постановление.xml",
            case_numbers: ["2-12/2026"],
          },
        ],
        confirmed_links: [],
      },
      "POST /document-links": {},
    });
    render(
      <LegalCasePanel
        id="doc-1"
        canLink={true}
        onOpen={() => {}}
        notify={() => {}}
      />,
    );
    expect(await screen.findByText("Постановление.xml")).toBeVisible();
    expect(callsTo(api, "/document-links")).toHaveLength(0);
    await userEvent.click(
      screen.getByRole("button", { name: "Связать с делом" }),
    );
    await waitFor(() =>
      expect(callsTo(api, "/document-links")).toHaveLength(1),
    );
    expect(
      JSON.parse(String(callsTo(api, "/document-links")[0].init?.body)),
    ).toEqual({
      source_id: "doc-1",
      target_id: "doc-2",
      relation: "same_case",
    });
  });
});

it("сохраняет явный выбор между страницами и не подменяет выбранные ревизии при обновлении", async () => {
  const second: QueueItem = {
    document: { ...item.document, id: "doc-2", filename: "Второй.pdf" },
    task: { ...task, id: "task-2", document_id: "doc-2", revision: 7 },
  };
  let revision = task.revision;
  const api = mockApi({
    "GET /legal-workspace/options": options,
    "GET /legal-workspace": ({ url }: { url: URL }) => ({
      ...queue,
      total: 21,
      page: Number(url.searchParams.get("page") || 1),
      items:
        url.searchParams.get("page") === "2"
          ? [second]
          : [{ ...item, task: { ...task, revision } }],
    }),
    "POST /legal-bulk/preview": {
      id: "batch",
      expires_at: "2026-10-14T12:00:00Z",
      ready: 0,
      entries: [],
    },
  });
  const user = userEvent.setup();
  const props = {
    lastUpdate: 0,
    initialDocumentId: null,
    onOpen: vi.fn(),
    notify: vi.fn(),
  };
  const view = render(<LegalWorkspace {...props} />);
  await user.click(
    await screen.findByRole("checkbox", {
      name: "Выбрать документ: Приказ.pdf",
    }),
  );
  await user.click(screen.getByRole("button", { name: "Следующая страница" }));
  await user.click(
    await screen.findByRole("checkbox", {
      name: "Выбрать документ: Второй.pdf",
    }),
  );
  revision += 1;
  view.rerender(<LegalWorkspace {...props} lastUpdate={1} />);
  await user.click(screen.getByRole("button", { name: "Пакетное действие" }));
  const dialog = within(
    await screen.findByRole("dialog", { name: "Пакетная работа" }),
  );
  await user.selectOptions(dialog.getByLabelText("Приоритет в пакете"), "high");
  await user.click(dialog.getByRole("button", { name: "Показать изменения" }));
  await waitFor(() =>
    expect(callsTo(api, "/legal-bulk/preview")).toHaveLength(1),
  );
  expect(
    JSON.parse(String(callsTo(api, "/legal-bulk/preview")[0].init?.body))
      .selections,
  ).toEqual([
    { document_id: "doc-1", task_id: task.id, revision: task.revision },
    { document_id: "doc-2", task_id: "task-2", revision: 7 },
  ]);
});

it("не теряет набранный пункт проверки при сохранении формы", async () => {
  const api = mockApi({});
  const dirty = vi.fn();
  render(
    <LegalTaskEditor
      item={item}
      options={options}
      onSaved={() => {}}
      notify={() => {}}
      onDirtyChange={dirty}
    />,
  );
  await userEvent.type(
    screen.getByLabelText("Новый пункт проверки"),
    "Запросить оригинал",
  );
  expect(dirty).toHaveBeenLastCalledWith(true);
  await userEvent.click(
    screen.getByRole("button", { name: "Сохранить поручение" }),
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Нажмите «Добавить»");
  expect(screen.getByLabelText("Новый пункт проверки")).toHaveValue(
    "Запросить оригинал",
  );
  expect(callsTo(api, "/legal-tasks/task-1")).toHaveLength(0);
});
