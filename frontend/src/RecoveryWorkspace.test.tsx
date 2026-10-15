import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import RecoveryWorkspace from "./RecoveryWorkspace";
import {
  ActionForm,
  LinkDocumentForm,
  MatterForm,
  ProceedingForm,
} from "./RecoveryForms";
import { callsTo, makeDetail, mockApi } from "./test/api";
import type { WorkspaceOptions } from "./legalTypes";
import type { MatterDetail } from "./recoveryTypes";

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
  checklists: [],
};
const original = makeDetail();
const matter: MatterDetail = {
  id: "matter-1",
  title: "Взыскание по договору",
  company: "Учебная компания",
  company_role: "creditor",
  counterparty: "Учебный контрагент",
  account: "000123",
  contract: "Д-001",
  owner: "Анна",
  status: "active",
  notes: "Сверить комплект",
  revision: 5,
  created_by: "Анна",
  created_at: "2026-10-01T09:00:00Z",
  updated_at: "2026-10-01T09:00:00Z",
  summary: {
    documents: 1,
    court: 1,
    enforcement: 1,
    open_actions: 2,
    overdue: 0,
    next_due_at: "2027-01-01T09:00:00Z",
  },
  proceedings: [
    {
      id: "court-1",
      kind: "court",
      number: "2-1/2026",
      authority: "Учебный суд",
      stage: "Первая инстанция",
      status: "closed",
      parent_id: null,
      source_document_id: null,
      source_document_revision: null,
      source_changed: false,
    },
    {
      id: "ip-1",
      kind: "enforcement",
      number: "00001/26/12345-ИП",
      authority: "Учебный отдел ФССП",
      stage: "",
      status: "active",
      parent_id: "court-1",
      source_document_id: null,
      source_document_revision: null,
      source_changed: false,
    },
  ],
  documents: [
    {
      document: { ...original, facts: original.result!.fields, issues: [] },
      proceeding_id: "court-1",
      confirmed_by: "Анна",
      confirmed_at: "2026-10-01T09:00:00Z",
      source_changed: true,
    },
  ],
  tasks: [
    {
      id: "task-1",
      document_id: "doc-1",
      revision: 2,
      assignee: "Анна",
      status: "open",
      priority: "high",
      kind: "review",
      title: "Сверить судебный акт",
      due_at: "2027-01-01T09:00:00Z",
      due_note: "План отдела",
      tags: [],
      checklist: [],
      comment: "",
      resolution: "",
      reason: "Проверка",
      created_at: "2026-10-01T09:00:00Z",
      updated_at: "2026-10-01T09:00:00Z",
    },
  ],
  actions: [
    {
      id: "action-1",
      title: "Запросить сведения у пристава",
      assignee: "Анна",
      status: "open",
      due_at: null,
      due_note: "",
      proceeding_id: "ip-1",
      comment: "",
      resolution: "",
      created_at: "2026-10-01T09:00:00Z",
      updated_at: "2026-10-01T09:00:00Z",
    },
  ],
  deadlines: [
    {
      id: "task-1",
      origin: "task",
      title: "Сверить судебный акт",
      document_id: "doc-1",
      due_at: "2027-01-01T09:00:00Z",
      due_note: "План отдела",
      assignee: "Анна",
      status: "open",
      deadline_calculation: null,
    },
  ],
  audit: [
    {
      id: 1,
      actor: "Анна",
      action: "updated",
      payload: { before: { account: "000122" }, after: { account: "000123" } },
      created_at: "2026-10-01T09:00:00Z",
    },
  ],
  audit_truncated: false,
};
function props() {
  return {
    initialMatterId: matter.id,
    lastUpdate: 0,
    onSelectMatter: vi.fn(),
    onBack: vi.fn(),
    onOpen: vi.fn(),
    notify: vi.fn(),
    guard: (run: () => void) => run(),
    onDirtyChange: vi.fn(),
  };
}
function formProps() {
  return { options, onSaved: vi.fn(), onCancel: vi.fn(), onDirty: vi.fn() };
}

describe("Recovery matter", () => {
  it("собирает дела, ИП, документы, сроки и живые поручения", async () => {
    const fetchMock = mockApi({
      "GET /legal-workspace/options": options,
      "GET /recoveries/matter-1": matter,
    });
    const p = props();
    render(<RecoveryWorkspace {...p} />);
    await screen.findByRole("heading", { name: matter.title });
    expect(screen.getByText("000123", { selector: "dd" })).toBeVisible();
    expect(
      screen.getByText("00001/26/12345-ИП", { selector: "strong" }),
    ).toBeVisible();
    expect(screen.getByText(/На основании дела 2-1/)).toBeVisible();
    expect(screen.getByText(/Сведения обновлены после привязки/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "ocr_001.pdf" }));
    expect(p.onOpen).toHaveBeenCalledWith("doc-1");
    await userEvent.click(
      screen.getByRole("button", { name: "Открыть поручение" }),
    );
    expect(
      screen.getByRole("textbox", { name: "Название поручения" }),
    ).toHaveValue("Сверить судебный акт");
    expect(callsTo(fetchMock, "/legal-tasks")).toHaveLength(0);
    await userEvent.click(screen.getByText("Сведения изменения"));
    expect(screen.getByText("000122 → 000123")).toBeVisible();
  });

  it("подтверждает принадлежность и повторяет создание с тем же ключом после потери ответа", async () => {
    const bodies: Record<string, unknown>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url, init) => {
        bodies.push(JSON.parse(String(init.body)));
        return bodies.length === 1
          ? Response.json({ detail: "Соединение прервано" }, { status: 503 })
          : Response.json({ id: "created", revision: 1 });
      }),
    );
    const p = formProps();
    render(
      <MatterForm
        {...p}
        seed={{
          id: "doc-1",
          filename: "source.pdf",
          revision: 4,
          status: "ready",
          document_type: "court_order",
        }}
      />,
    );
    await userEvent.type(
      screen.getByLabelText("Компания", { exact: true }),
      "Учебная компания",
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Роль компании"),
      "creditor",
    );
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(bodies).toHaveLength(0);
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() => expect(p.onSaved).toHaveBeenCalledWith("created"));
    expect(bodies[0]).toEqual(bodies[1]);
    expect(bodies[0]).toMatchObject({
      document_id: "doc-1",
      document_revision: 4,
      confirmed: true,
      company_role: "creditor",
    });
  });

  it("не теряет реквизиты при обновлении карточки и блокирует старую ревизию", async () => {
    const p = formProps();
    const { rerender } = render(<MatterForm {...p} matter={matter} />);
    await userEvent.type(screen.getByLabelText("Лицевой счёт"), "9");
    rerender(<MatterForm {...p} matter={{ ...matter, revision: 6 }} />);
    expect(screen.getByLabelText("Лицевой счёт")).toHaveValue("0001239");
    expect(screen.getByRole("button", { name: "Сохранить" })).toBeDisabled();
    expect(p.onDirty).toHaveBeenCalledWith(true);
  });

  it("снимает подтверждение при новой версии документа-основания", async () => {
    const p = formProps();
    const seed = {
      id: "doc-1",
      filename: "source.pdf",
      revision: 4,
      status: "ready",
      document_type: "court_order",
    };
    const { rerender } = render(<MatterForm {...p} seed={seed} />);
    await userEvent.click(screen.getByRole("checkbox"));
    rerender(<MatterForm {...p} seed={{ ...seed, revision: 5 }} />);
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  });

  it("даёт выбрать конкретное дело для ИП и проверить источник", async () => {
    const fetchMock = mockApi({
      "POST /recoveries/matter-1/proceedings": { id: matter.id, revision: 6 },
    });
    const onOpen = vi.fn();
    render(<ProceedingForm {...formProps()} matter={matter} onOpen={onOpen} />);
    await userEvent.selectOptions(
      screen.getByLabelText("Вид производства"),
      "enforcement",
    );
    await userEvent.type(
      screen.getByLabelText("Номер производства"),
      "001/26-ИП",
    );
    await userEvent.type(
      screen.getByLabelText("Суд или орган ФССП"),
      "Учебный отдел",
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Предшествующее судебное дело"),
      "court-1",
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Документ-основание"),
      "doc-1",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Открыть выбранное основание" }),
    );
    expect(onOpen).toHaveBeenCalledWith("doc-1");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() =>
      expect(
        callsTo(fetchMock, "/recoveries/matter-1/proceedings"),
      ).toHaveLength(1),
    );
    expect(
      JSON.parse(
        String(
          callsTo(fetchMock, "/recoveries/matter-1/proceedings")[0].init?.body,
        ),
      ),
    ).toMatchObject({
      kind: "enforcement",
      parent_id: "court-1",
      source_document_id: "doc-1",
      source_document_revision: 1,
      source_confirmed: true,
      revision: 5,
    });
  });

  it("не предлагает юристу менять чужое действие", () => {
    render(
      <ActionForm
        {...formProps()}
        options={{ ...options, role: "lawyer", actor: "Борис" }}
        matter={matter}
        entry={matter.actions[0]}
      />,
    );
    expect(screen.getByLabelText("Что нужно сделать")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Сохранить" })).toBeDisabled();
  });

  it("после сверки обновлённого документа требует новое подтверждение привязки", async () => {
    let revision = 1;
    const fetchMock = mockApi({
      "GET /documents": () => ({ items: [{ ...original, revision }] }),
      "PUT /recoveries/matter-1/documents/doc-1": {
        id: matter.id,
        revision: 6,
      },
    });
    const onOpen = vi.fn();
    render(
      <LinkDocumentForm {...formProps()} matter={matter} onOpen={onOpen} />,
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "ocr_001.pdf" }),
    );
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(
      screen.getByRole("button", { name: "Сверить оригинал" }),
    );
    expect(onOpen).toHaveBeenCalledWith("doc-1");
    revision = 2;
    await userEvent.click(
      screen.getByRole("button", { name: "Обновить список документов" }),
    );
    await waitFor(() =>
      expect(callsTo(fetchMock, "/documents")).toHaveLength(2),
    );
    await userEvent.click(screen.getByRole("button", { name: "ocr_001.pdf" }));
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(
      callsTo(fetchMock, "/recoveries/matter-1/documents/doc-1"),
    ).toHaveLength(0);
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() =>
      expect(
        callsTo(fetchMock, "/recoveries/matter-1/documents/doc-1"),
      ).toHaveLength(1),
    );
    expect(
      JSON.parse(
        String(
          callsTo(fetchMock, "/recoveries/matter-1/documents/doc-1")[0].init
            ?.body,
        ),
      ),
    ).toMatchObject({ document_revision: 2, revision: 5, confirmed: true });
  });
});
