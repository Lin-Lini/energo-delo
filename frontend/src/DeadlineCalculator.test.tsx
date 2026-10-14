import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import DeadlineCalculator from "./DeadlineCalculator";
import LegalTaskEditor from "./LegalTaskEditor";
import { localDateInput } from "./legalDates";
import fixture from "./test/deadline-fixture.json";
import { callsTo, mockApi } from "./test/api";
import type {
  DeadlineCalculation,
  DeadlineInput,
  QueueItem,
  WorkspaceOptions,
} from "./legalTypes";

const result = fixture.result as DeadlineCalculation;
const initial: DeadlineInput = {
  ...result.input,
  received_on: "",
  receipt_note: "",
  confirmed: false,
};
function Harness({ saved = false }: { saved?: boolean }) {
  const [value, setValue] = useState(saved ? result.input : initial);
  const [calculation, setCalculation] = useState<DeadlineCalculation | null>(
    saved ? result : null,
  );
  return (
    <DeadlineCalculator
      value={value}
      result={calculation}
      saved={saved}
      onChange={setValue}
      onResult={setCalculation}
    />
  );
}
function api() {
  return mockApi({
    "GET /deadlines/options": fixture.options,
    "POST /deadlines/calculate": ({ init }: { init?: RequestInit }) => ({
      ...result,
      input: JSON.parse(String(init?.body)),
    }),
  });
}

describe("Procedural deadline", () => {
  it("automatically calculates after confirmed receipt data and shows day-by-day reasons", async () => {
    const fetch = api();
    const user = userEvent.setup();
    render(<Harness />);
    const date = await screen.findByLabelText(
      fixture.options.rules[0].anchor_label,
    );
    await user.type(date, "2026-10-14");
    await user.type(
      screen.getByLabelText("Чем подтверждена дата"),
      "Учебное уведомление",
    );
    expect(
      await screen.findByText("28.10.2026", { selector: ".deadline-date" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Предварительный расчёт/)).toBeInTheDocument();
    await user.click(screen.getByText("Как получена дата"));
    expect(screen.getAllByText(/Пропуск · Суббота/).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("checkbox"));
    await waitFor(() =>
      expect(
        callsTo(fetch, "/deadlines/calculate").some(
          (c) => JSON.parse(String(c.init?.body)).confirmed,
        ),
      ).toBe(true),
    );
    await user.selectOptions(
      screen.getByLabelText("Часовой пояс суда или органа"),
      "Asia/Kamchatka",
    );
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  });

  it("keeps the saved calculation version until an explicit edit", async () => {
    const fetch = api();
    render(<Harness saved />);
    expect(
      await screen.findByText("28.10.2026", { selector: ".deadline-date" }),
    ).toBeInTheDocument();
    expect(callsTo(fetch, "/deadlines/calculate")).toHaveLength(0);
  });

  it("includes a regional holiday with its basis and resets confirmation", async () => {
    const fetch = api();
    const user = userEvent.setup();
    render(<Harness />);
    await screen.findByLabelText("Правило расчёта");
    await user.click(screen.getByText(/Региональные и дополнительные/));
    await user.click(screen.getByRole("button", { name: "Добавить день" }));
    await user.type(screen.getByLabelText("Нерабочая дата 1"), "2026-10-28");
    await user.type(
      screen.getByLabelText("Основание нерабочего дня 1"),
      "Учебный региональный акт",
    );
    await user.type(
      screen.getByLabelText(fixture.options.rules[0].anchor_label),
      "2026-10-14",
    );
    await user.type(
      screen.getByLabelText("Чем подтверждена дата"),
      "Уведомление",
    );
    await screen.findByText("28.10.2026", { selector: ".deadline-date" });
    const sent = JSON.parse(
      String(callsTo(fetch, "/deadlines/calculate").at(-1)?.init?.body),
    );
    expect(sent.additional_nonworking).toEqual([
      { date: "2026-10-28", reason: "Учебный региональный акт" },
    ]);
    await user.click(
      screen.getByRole("button", { name: "Удалить нерабочий день 1" }),
    );
    expect(screen.queryByLabelText("Нерабочая дата 1")).not.toBeInTheDocument();
  });
});

const options: WorkspaceOptions = {
  actor: "local",
  role: "admin",
  assignees: null,
  kinds: {
    review: "Проверка",
    objection: "Возражения",
    claim: "Иск",
    enforcement: "ИП",
    other: "Другое",
  },
  priorities: {
    low: "Низкий",
    normal: "Обычный",
    high: "Высокий",
    urgent: "Срочный",
  },
  statuses: {
    open: "Новое",
    in_progress: "В работе",
    waiting: "Ожидание",
    completed: "Завершено",
  },
  checklists: [],
};
const item: QueueItem = {
  document: {
    id: "doc",
    filename: "Учебный приказ.pdf",
    status: "review",
    reviewed: false,
    created_at: "2026-10-01T00:00:00Z",
    needs_lawyer: true,
    document_type: "court_order",
    field_count: 0,
    issue_count: 0,
    facts: {},
    issues: [],
  },
  task: {
    id: "task",
    document_id: "doc",
    revision: 3,
    assignee: "",
    status: "open",
    priority: "normal",
    kind: "review",
    title: "Возражения",
    due_at: result.due_at,
    due_note: "",
    tags: [],
    checklist: [],
    comment: "",
    resolution: "",
    reason: "",
    created_at: "2026-10-01T00:00:00Z",
    updated_at: "2026-10-01T00:00:00Z",
    deadline_calculation: result,
  },
};

it("saves edited receipt as an input, never sends a browser-computed due_at, and can return to manual", async () => {
  const updated = {
    ...result,
    due_date: "2026-10-29",
    due_at: "2026-10-29T23:59:59.999999+03:00",
  };
  const fetch = mockApi({
    "GET /deadlines/options": fixture.options,
    "POST /deadlines/calculate": ({ init }: { init?: RequestInit }) => ({
      ...updated,
      input: JSON.parse(String(init?.body)),
    }),
    "PATCH /legal-tasks/task": ({ init }: { init?: RequestInit }) => ({
      ...item.task,
      revision: 4,
      deadline_calculation: {
        ...updated,
        input: JSON.parse(String(init?.body)).deadline || result.input,
      },
    }),
  });
  const user = userEvent.setup();
  function Editor() {
    const [current, setCurrent] = useState(item);
    return (
      <LegalTaskEditor
        item={current}
        options={options}
        onSaved={(task) => setCurrent({ ...current, task })}
        notify={vi.fn()}
      />
    );
  }
  render(<Editor />);
  const note = await screen.findByLabelText("Чем подтверждена дата");
  await user.type(note, ", лист 2");
  expect(
    screen.getByRole("button", { name: "Сохранить поручение" }),
  ).toBeDisabled();
  await user.click(
    screen.getByRole("checkbox", { name: /Подтверждаю исходную дату/ }),
  );
  const save = screen.getByRole("button", { name: "Сохранить поручение" });
  await waitFor(() => expect(save).toBeEnabled());
  await user.click(save);
  await waitFor(() =>
    expect(callsTo(fetch, "/legal-tasks/task")).toHaveLength(1),
  );
  const body = JSON.parse(
    String(callsTo(fetch, "/legal-tasks/task")[0].init?.body),
  );
  expect(body.deadline.receipt_note).toBe("Учебное уведомление, лист 2");
  expect(body.deadline.confirmed).toBe(true);
  expect(body).not.toHaveProperty("due_at");
  expect(body).not.toHaveProperty("deadline_calculation");
  await user.selectOptions(screen.getByLabelText("Режим срока"), "manual");
  expect(
    screen.getByLabelText("Срок исполнения", { exact: false }),
  ).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Сохранить поручение" }));
  await waitFor(() =>
    expect(callsTo(fetch, "/legal-tasks/task")).toHaveLength(2),
  );
  const manual = JSON.parse(
    String(callsTo(fetch, "/legal-tasks/task")[1].init?.body),
  );
  expect(manual.deadline).toBeNull();
  expect(manual.due_at).toBe(
    new Date(localDateInput(updated.due_at)).toISOString(),
  );
});

it("shows the server's calendar coverage refusal instead of a guessed date", async () => {
  const onResult = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) =>
      String(input).includes("/options")
        ? Response.json(fixture.options)
        : Response.json(
            { detail: "Календарь подтверждён только для 2026–2027 годов" },
            { status: 422 },
          ),
    ),
  );
  render(
    <DeadlineCalculator
      value={{ ...result.input, received_on: "2027-12-30" }}
      result={null}
      saved={false}
      onChange={vi.fn()}
      onResult={onResult}
    />,
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Календарь подтверждён только для 2026–2027 годов",
  );
  expect(screen.queryByText("Последний день")).not.toBeInTheDocument();
  expect(onResult).not.toHaveBeenCalledWith(
    expect.objectContaining({ due_date: expect.any(String) }),
  );
});

it("ignores an older calculation response after the receipt changes", async () => {
  const requests: { resolve: (r: Response) => void; input: DeadlineInput }[] =
    [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: RequestInfo | URL, init?: RequestInit) => {
      if (String(url).includes("/options"))
        return Promise.resolve(Response.json(fixture.options));
      return new Promise<Response>((resolve) =>
        requests.push({ resolve, input: JSON.parse(String(init?.body)) }),
      );
    }),
  );
  const onResult = vi.fn();
  const props = {
    value: result.input,
    result: null,
    saved: false,
    onChange: vi.fn(),
    onResult,
  };
  const view = render(<DeadlineCalculator {...props} />);
  await waitFor(() => expect(requests).toHaveLength(1));
  view.rerender(
    <DeadlineCalculator
      {...props}
      value={{ ...result.input, received_on: "2026-10-15" }}
    />,
  );
  await waitFor(() => expect(requests).toHaveLength(2));
  requests[1].resolve(
    Response.json({
      ...result,
      input: requests[1].input,
      due_date: "2026-10-29",
    }),
  );
  await waitFor(() =>
    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({ due_date: "2026-10-29" }),
    ),
  );
  requests[0].resolve(Response.json(result));
  await Promise.resolve();
  expect(onResult).not.toHaveBeenCalledWith(
    expect.objectContaining({ due_date: "2026-10-28" }),
  );
});
