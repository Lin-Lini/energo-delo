import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import ParticipantsPanel, { type ParticipantPage } from "./ParticipantsPanel";
import DocumentViewer from "./DocumentViewer";
import { callsTo, makeDetail, mockApi } from "./test/api";

const participantId = "1".repeat(32);
const source = {
  page: 5,
  quote: "Петров Олег Николаевич",
  start: 20,
  end: 42,
  page_text_sha256: "a".repeat(64),
};
const data: ParticipantPage = {
  revision: 7,
  version: "participants/1",
  truncated: false,
  selection: null,
  can_select: true,
  roles: { debtor: "Должник", judge: "Судья" },
  labels: {
    name: "ФИО",
    inn: "ИНН",
    birth_date: "Дата рождения",
    snils: "СНИЛС",
    passport: "Паспорт",
    address: "Адрес",
  },
  items: [
    {
      id: participantId,
      kind: "person",
      roles: ["debtor"],
      selectable: true,
      fields: {
        name: {
          value: "Петров Олег Николаевич",
          status: "extracted",
          evidence: source,
        },
        inn: {
          value: "001122334455",
          status: "extracted",
          evidence: { ...source, quote: "001122334455", start: 50, end: 62 },
        },
      },
      mentions: [{ context: "Карточка должника", role: "debtor", source }],
      warnings: [],
    },
    {
      id: "2".repeat(32),
      kind: "person",
      roles: ["judge"],
      selectable: false,
      fields: {
        name: {
          value: "Иванова А.Б.",
          status: "extracted",
          evidence: { ...source, page: 1 },
        },
      },
      mentions: [],
      warnings: [],
    },
  ],
};
const preview = {
  revision: 7,
  participant_id: participantId,
  changes: {
    фио: {
      before: { value: "Сидоров Иван Петрович" },
      after: "Петров Олег Николаевич",
    },
    инн: { before: { value: "000011112222" }, after: null },
  },
  corrected_fields: ["инн"],
};
function props() {
  return {
    id: "doc-1",
    revision: 7,
    hasFieldEdits: false,
    onSource: vi.fn(),
    onSaved: vi.fn(async () => {}),
    onDirty: vi.fn(),
    onBusy: vi.fn(),
    onRefresh: vi.fn(async () => {}),
  };
}

it("показывает все роли, сохраняет нули и открывает точный источник без записи", async () => {
  const api = mockApi({ "GET /documents/doc-1/participants": data });
  const p = props();
  render(<ParticipantsPanel {...p} />);
  const card = await screen.findByRole("article", {
    name: "Петров Олег Николаевич",
  });
  expect(screen.getByRole("article", { name: "Иванова А.Б." })).toBeVisible();
  expect(
    screen.getAllByRole("button", { name: "Выбрать должником для реестра" }),
  ).toHaveLength(1);
  await userEvent.click(
    within(card).getByRole("button", { name: /Источник: ИНН/ }),
  );
  expect(p.onSource).toHaveBeenCalledWith({
    ...source,
    quote: "001122334455",
    start: 50,
    end: 62,
    revision: 7,
  });
  expect(callsTo(api, "/documents/doc-1/participants/selection")).toHaveLength(
    0,
  );
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "Роль" }),
    "debtor",
  );
  expect(
    screen.queryByRole("article", { name: "Иванова А.Б." }),
  ).not.toBeInTheDocument();
  await userEvent.type(screen.getByRole("searchbox"), "001122");
  expect(screen.getByText("001122334455")).toBeVisible();
});

it("сначала показывает очищаемые поля, отдельно подтверждает замену правок и применяет ревизию", async () => {
  const api = mockApi({
    "GET /documents/doc-1/participants": data,
    "POST /documents/doc-1/participants/preview": preview,
    "PUT /documents/doc-1/participants/selection": { revision: 8 },
  });
  const p = props();
  render(<ParticipantsPanel {...p} />);
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Выбрать должником для реестра",
    }),
  );
  expect(
    await screen.findByText("Нет у выбранной записи — очистить"),
  ).toBeVisible();
  const apply = screen.getByRole("button", {
    name: "Применить выбор должника",
  });
  expect(apply).toBeDisabled();
  expect(callsTo(api, "/documents/doc-1/participants/selection")).toHaveLength(
    0,
  );
  await userEvent.click(
    screen.getByRole("checkbox", {
      name: /Заменить ранее исправленные реквизиты/,
    }),
  );
  await userEvent.click(apply);
  await waitFor(() => expect(p.onSaved).toHaveBeenCalledOnce());
  expect(
    JSON.parse(
      String(
        callsTo(api, "/documents/doc-1/participants/selection")[0].init?.body,
      ),
    ),
  ).toEqual({
    revision: 7,
    participant_id: participantId,
    confirmed: true,
    replace_corrected: true,
  });
});

it("при ошибке сохраняет предложенный перенос и согласие пользователя", async () => {
  mockApi({
    "GET /documents/doc-1/participants": data,
    "POST /documents/doc-1/participants/preview": preview,
    "PUT /documents/doc-1/participants/selection": () => {
      throw new Error("Документ изменён другим сотрудником");
    },
  });
  const p = props();
  render(<ParticipantsPanel {...p} />);
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Выбрать должником для реестра",
    }),
  );
  await userEvent.click(await screen.findByRole("checkbox"));
  await userEvent.click(
    screen.getByRole("button", { name: "Применить выбор должника" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Документ изменён",
  );
  expect(screen.getByRole("checkbox")).toBeChecked();
  expect(
    screen.getByRole("region", { name: "Перенос реквизитов должника" }),
  ).toBeVisible();
  expect(p.onSaved).not.toHaveBeenCalled();
});

it("не заменяет несохранённые поля и не позволяет выбрать запись устаревшей ревизии", async () => {
  mockApi({ "GET /documents/doc-1/participants": { ...data, revision: 8 } });
  render(<ParticipantsPanel {...props()} hasFieldEdits />);
  expect(
    await screen.findByRole("button", {
      name: "Выбрать должником для реестра",
    }),
  ).toBeDisabled();
  expect(screen.getByText(/В полях есть несохранённые правки/)).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent("Документ обновился");
});

it("показывает устаревший сохранённый выбор и ограничение доступа", async () => {
  mockApi({
    "GET /documents/doc-1/participants": {
      ...data,
      can_select: false,
      truncated: true,
      selection: {
        participant_id: participantId,
        current: false,
        actor: "Анна",
        created_at: "2026-10-16T12:00:00Z",
      },
    },
  });
  render(<ParticipantsPanel {...props()} />);
  expect(
    await screen.findByText(/Прежний выбор требует повторной сверки/),
  ).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Выбрать должником для реестра" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Достигнут предел выдачи",
  );
});

it("в карточке документа защищает предложенный перенос при смене вкладки", async () => {
  mockApi({
    "GET /documents/doc-1": makeDetail({ revision: 7 }),
    "GET /documents/doc-1/participants": data,
    "POST /documents/doc-1/participants/preview": preview,
  });
  render(
    <DocumentViewer
      id="doc-1"
      onClose={vi.fn()}
      onChange={vi.fn()}
      notify={vi.fn()}
      onCopilot={vi.fn()}
    />,
  );
  await userEvent.click(await screen.findByRole("tab", { name: "Участники" }));
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Выбрать должником для реестра",
    }),
  );
  await screen.findByRole("region", { name: "Перенос реквизитов должника" });
  expect(screen.getByRole("button", { name: "Проверено" })).toBeDisabled();
  await userEvent.click(screen.getByRole("tab", { name: /Поля 3/ }));
  expect(await screen.findByRole("alertdialog")).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", { name: "Продолжить редактирование" }),
  );
  expect(
    screen.getByRole("region", { name: "Перенос реквизитов должника" }),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("tab", { name: /Поля 3/ }));
  await userEvent.click(
    screen.getByRole("button", { name: "Перейти без сохранения" }),
  );
  expect(await screen.findByText("Иванова")).toBeVisible();
});

it("после выбора сбрасывает источник прежней ревизии", async () => {
  let applied = false;
  const api = mockApi({
    "GET /documents/doc-1": () => makeDetail({ revision: applied ? 8 : 7 }),
    "GET /documents/doc-1/participants": () => ({
      ...data,
      revision: applied ? 8 : 7,
      selection: applied
        ? {
            participant_id: participantId,
            current: true,
            actor: "local",
            created_at: "2026-10-16T00:00:00Z",
          }
        : null,
    }),
    "POST /documents/doc-1/participants/preview": {
      ...preview,
      corrected_fields: [],
    },
    "PUT /documents/doc-1/participants/selection": () => {
      applied = true;
      return { revision: 8 };
    },
    "POST /documents/doc-1/source/locate": {
      page: 2,
      total: 1,
      original_available: true,
      matches: [
        {
          page: 2,
          start: 8,
          end: 15,
          quote: "Иванова",
          snippet: { text: "должник Иванова" },
          boxes: [],
        },
      ],
    },
  });
  render(
    <DocumentViewer
      id="doc-1"
      source={{ page: 2, quote: "Иванова", revision: 7 }}
      onClose={vi.fn()}
      onChange={vi.fn()}
      notify={vi.fn()}
      onCopilot={vi.fn()}
    />,
  );
  await waitFor(() =>
    expect(callsTo(api, "/documents/doc-1/source/locate")).toHaveLength(1),
  );
  await userEvent.click(await screen.findByRole("tab", { name: "Участники" }));
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Выбрать должником для реестра",
    }),
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "Применить выбор должника" }),
  );
  expect(await screen.findByText(/Должник для реестра выбран/)).toBeVisible();
  expect(callsTo(api, "/documents/doc-1/source/locate")).toHaveLength(1);
});
