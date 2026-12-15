import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import DocumentViewer from "./DocumentViewer";
import { callsTo, makeDetail, mockApi } from "./test/api";

function renderViewer() {
  const props = {
    id: "doc-1",
    onClose: vi.fn(),
    onChange: vi.fn(),
    notify: vi.fn(),
    onCopilot: vi.fn(),
  };
  render(<DocumentViewer {...props} />);
  return props;
}

describe("DocumentViewer", () => {
  it("сохраняет названия действий, когда подписи широкого экрана скрыты", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    const onLegal = vi.fn();
    const onCopilot = vi.fn();
    render(
      <DocumentViewer
        id="doc-1"
        onClose={vi.fn()}
        onChange={vi.fn()}
        notify={vi.fn()}
        onLegal={onLegal}
        onCopilot={onCopilot}
      />,
    );
    await screen.findByText("Иванова");
    // Моделируем скрытие длинных подписей мобильным media query.
    document
      .querySelectorAll(".viewer-actions .hide-on-mobile")
      .forEach((label) => label.setAttribute("hidden", ""));
    await userEvent.click(
      screen.getByRole("button", { name: "Поручение юристу" }),
    );
    expect(onLegal).toHaveBeenCalledOnce();
    await userEvent.click(
      screen.getByRole("button", { name: "Спросить помощника" }),
    );
    expect(onCopilot).toHaveBeenCalledOnce();
  });

  it("сразу показывает спорные поля, если они есть", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    renderViewer();

    expect(
      await screen.findByRole("heading", { name: "ocr_001.pdf" }),
    ).toBeVisible();
    expect(
      await screen.findByRole("button", { name: "Спорные · 1", pressed: true }),
    ).toBeVisible();
    expect(screen.getByText("Иванова")).toBeVisible();
    expect(screen.queryByText("2-1/2020")).not.toBeInTheDocument();
  });

  it("переключает фильтр полей", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    renderViewer();
    await screen.findByText("Иванова");

    await userEvent.click(
      screen.getByRole("button", { name: "Не найдены · 1" }),
    );
    expect(screen.getByText("ИНН")).toBeVisible();
    expect(screen.getByText("Не найдено в документе")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Все · 3" }));
    expect(screen.getByText("2-1/2020")).toBeVisible();
  });

  it("показывает цитату из источника для выбранного поля", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    renderViewer();

    await userEvent.click(await screen.findByText("Иванова"));

    expect(screen.getAllByText("должник Иванова").length).toBeGreaterThan(0);
    expect(screen.getByText("Стр. 2 из 2")).toBeVisible();
  });

  it("сохраняет исправленное значение с номером ревизии", async () => {
    const fetchMock = mockApi({
      "GET /documents/doc-1": makeDetail({ revision: 7 }),
      "PATCH /documents/doc-1": { ok: true },
    });
    const { onChange, notify } = renderViewer();
    await screen.findByText("Иванова");

    await userEvent.click(
      screen.getByRole("button", { name: "Изменить: фамилия" }),
    );
    const input = screen.getByRole("textbox");
    await userEvent.clear(input);
    await userEvent.type(input, "Петрова");
    expect(screen.getByText("Есть несохранённые изменения")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));

    await waitFor(() =>
      expect(notify).toHaveBeenCalledWith("Изменения сохранены"),
    );
    const [patch] = callsTo(fetchMock, "/documents/doc-1").filter(
      ({ init }) => init?.method === "PATCH",
    );
    expect(JSON.parse(String(patch.init?.body))).toEqual({
      revision: 7,
      updates: { фамилия: "Петрова" },
      reviewed: false,
    });
    expect(onChange).toHaveBeenCalled();
  });

  it("отмечает документ проверенным", async () => {
    const fetchMock = mockApi({
      "GET /documents/doc-1": makeDetail(),
      "PATCH /documents/doc-1": { ok: true },
    });
    const { notify } = renderViewer();
    await screen.findByText("Иванова");

    await userEvent.click(screen.getByRole("button", { name: "Проверено" }));

    await waitFor(() =>
      expect(notify).toHaveBeenCalledWith("Документ отмечен как проверенный"),
    );
    const [patch] = callsTo(fetchMock, "/documents/doc-1").filter(
      ({ init }) => init?.method === "PATCH",
    );
    expect(JSON.parse(String(patch.init?.body))).toMatchObject({
      updates: {},
      reviewed: true,
    });
  });

  it("для судебного акта открывает вкладку маркеров", async () => {
    const detail = makeDetail({ document_type: "legal_act" });
    detail.result!.markers = [
      {
        marker_id: 3,
        phrase: "производство по делу прекратить",
        quote: "Производство по делу прекратить.",
        page: 1,
        confidence: 1,
        context: "operative",
      },
    ];
    mockApi({ "GET /documents/doc-1": detail });
    renderViewer();

    expect(
      await screen.findByText("производство по делу прекратить"),
    ).toBeVisible();
    expect(screen.getByRole("tab", { name: /Юристу/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByText("В резолютивной части")).toBeVisible();
  });

  it("закрывается по Escape", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    const { onClose } = renderViewer();
    await screen.findByText("Иванова");

    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("сообщает, если документ не загрузился", async () => {
    mockApi({});
    renderViewer();
    expect(
      await screen.findByText("Не удалось открыть документ"),
    ).toBeVisible();
  });
});

it("из поиска открывает совпадение на последней странице и выделяет его", async () => {
  const detail = makeDetail({ pages_count: 3 });
  detail.result!.pages.push({
    number: 3,
    text: "Итого 5000 руб.",
    method: "text",
    confidence: 1,
  });
  const match = {
    page: 3,
    start: 6,
    end: 10,
    quote: "5000",
    page_text_sha256: "a".repeat(64),
    snippet: { text: "Итого 5000 руб.", start: 6, end: 10 },
    boxes: [[0.1, 0.8, 0.2, 0.83]],
  };
  mockApi({
    "GET /documents/doc-1": detail,
    "POST /documents/doc-1/source/search": {
      matches: [match],
      total: 1,
      offset: 0,
      pages_searched: 3,
      empty_pages: 0,
    },
    "POST /documents/doc-1/source/locate": {
      matches: [match],
      total: 1,
      page: 3,
      original_available: true,
    },
  });
  renderViewer();
  await screen.findByText("Иванова");
  await userEvent.click(screen.getByRole("tab", { name: "Поиск" }));
  await userEvent.type(screen.getByRole("searchbox"), "5000{Enter}");
  await userEvent.click(
    await screen.findByRole("button", { name: /Страница 3/ }),
  );
  const image = screen.getByRole("img", { name: /Страница 3 документа/ });
  expect(image).toHaveAttribute("src", "/api/documents/doc-1/pages/3");
  fireEvent.load(image);
  expect(
    await screen.findByRole("img", { name: "Выделенный фрагмент источника" }),
  ).toBeVisible();
  expect(screen.getByText("Стр. 3 из 3")).toBeVisible();
});

it("увеличивает оригинал без растягивания диалога", async () => {
  mockApi({ "GET /documents/doc-1": makeDetail() });
  const { container } = render(
    <DocumentViewer
      id="doc-1"
      onClose={vi.fn()}
      onChange={vi.fn()}
      notify={vi.fn()}
      onCopilot={vi.fn()}
    />,
  );
  await screen.findByText("Иванова");
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "Масштаб оригинала" }),
    "2",
  );
  expect(container.querySelector(".source-sheet")).toHaveStyle({
    width: "200%",
    maxWidth: "1560px",
  });
});

describe("сверка по пунктам", () => {
  function reviewDetail() {
    const detail = makeDetail({ status: "review" });
    detail.result!.fields.дело_дата = {
      value: null,
      confidence: 0,
      status: "missing",
    };
    detail.result!.issues = [
      {
        code: "missing_required_field",
        field: "дело_дата",
        message: "Дата акта не найдена",
        severity: "warning",
      },
    ];
    return detail;
  }

  it("переходит от причины к полям и сохраняет черновик при смене пункта и поиске", async () => {
    const fetchMock = mockApi({
      "GET /documents/doc-1": reviewDetail(),
      "PATCH /documents/doc-1": { ok: true },
    });
    renderViewer();
    const route = await screen.findByRole("region", { name: "Что сверить" });
    await userEvent.click(
      within(route).getByRole("button", { name: /Фамилия/ }),
    );
    expect(within(route).getByText("Пункт 2 из 2")).toBeVisible();
    expect(screen.getByText("Стр. 2 из 2")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Изменить: фамилия" }),
    );
    await userEvent.clear(screen.getByRole("textbox"));
    await userEvent.type(screen.getByRole("textbox"), "Исправленная");
    await userEvent.click(
      screen.getByRole("button", { name: "Предыдущий пункт сверки" }),
    );
    expect(
      screen.getByText(
        "Точная цитата для этого пункта не привязана. Найдите нужный фрагмент поиском по всем страницам.",
      ),
    ).toBeVisible();
    expect(screen.queryByText("должник Иванова")).not.toBeInTheDocument();
    expect(screen.getByText("Есть несохранённые изменения")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Поиск по всем страницам" }),
    );
    expect(screen.getByRole("searchbox")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Вернуться к пункту сверки" }),
    );
    expect(screen.getByText("Пункт 1 из 2")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() =>
      expect(
        callsTo(fetchMock, "/documents/doc-1").filter(
          (r) => r.init?.method === "PATCH",
        ),
      ).toHaveLength(1),
    );
    const patch = callsTo(fetchMock, "/documents/doc-1").find(
      (r) => r.init?.method === "PATCH",
    )!;
    expect(JSON.parse(String(patch.init?.body))).toEqual({
      revision: 1,
      updates: { фамилия: "Исправленная" },
      reviewed: false,
    });
  });

  it("не скрывает расхождение суммы за пустым фильтром спорных значений", async () => {
    const detail = makeDetail({ status: "review" });
    detail.result!.fields = {
      IdDebtSum: {
        value: 100,
        confidence: 1,
        status: "extracted",
        evidence: { page: 2, quote: "Общая сумма 100 рублей" },
      },
      rub_deb: { value: 110, confidence: 1, status: "extracted" },
    };
    detail.result!.issues = [
      {
        code: "amount_mismatch",
        field: "IdDebtSum",
        message: "Компоненты не равны итогу",
        severity: "warning",
      },
    ];
    const fetchMock = mockApi({ "GET /documents/doc-1": detail });
    renderViewer();
    await userEvent.click(
      await screen.findByRole("button", { name: /Суммы взыскания Компоненты/ }),
    );
    expect(screen.getByText("100")).toBeVisible();
    expect(screen.getByText("110")).toBeVisible();
    expect(screen.getByText("Стр. 2 из 2")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Следующий пункт сверки" }),
    ).toBeDisabled();
    expect(
      callsTo(fetchMock, "/documents/doc-1").every(
        (r) => !r.init?.method || r.init.method === "GET",
      ),
    ).toBe(true);
  });

  it("после подтверждения явно показывает историческое происхождение замечаний", async () => {
    mockApi({ "GET /documents/doc-1": reviewDetailWithConfirmation() });
    renderViewer();
    expect(
      await screen.findByText(
        "Документ подтверждён сотрудником. Замечания обработки сохранены для истории.",
      ),
    ).toBeVisible();
  });

  it("открывает источник XML без номера страницы и требует выбрать повторяющуюся цитату", async () => {
    const detail = makeDetail({
      filename: "fssp.xml",
      status: "review",
      pages_count: 1,
    });
    detail.result!.fields = {
      IdDebtSum: {
        value: 100,
        confidence: 1,
        status: "extracted",
        evidence: { quote: "100.00", locator: "/OIp/IdDebtSum", method: "xml" },
      },
    };
    detail.result!.issues = [
      {
        code: "amount_mismatch",
        field: "IdDebtSum",
        message: "Суммы различаются",
        severity: "warning",
      },
    ];
    detail.result!.pages = [
      {
        number: 1,
        text: "Итог: 100.00\nIdDebtSum: 100.00",
        method: "xml",
        confidence: 1,
      },
    ];
    const fetchMock = mockApi({
      "GET /documents/doc-1": detail,
      "POST /documents/doc-1/source/locate": {
        page: 1,
        total: 2,
        original_available: false,
        matches: [
          {
            page: 1,
            start: 6,
            end: 12,
            quote: "100.00",
            snippet: { text: "Итог: 100.00" },
          },
          {
            page: 1,
            start: 24,
            end: 30,
            quote: "100.00",
            snippet: { text: "IdDebtSum: 100.00" },
          },
        ],
      },
    });
    renderViewer();
    await userEvent.click(
      await screen.findByRole("button", { name: /Суммы взыскания Суммы/ }),
    );
    expect(
      screen.queryByText(/Точная цитата для этого пункта не привязана/),
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Показать источник: Сумма взыскания, ₽, XML",
      }),
    );
    const chooser = await screen.findByRole("combobox", {
      name: "Выбрать вхождение цитаты",
    });
    expect(chooser).toHaveValue("");
    expect(
      JSON.parse(
        String(
          callsTo(fetchMock, "/documents/doc-1/source/locate")[0].init?.body,
        ),
      ),
    ).toMatchObject({ page: 1, quote: "100.00", revision: 1 });
  });
  function reviewDetailWithConfirmation() {
    return { ...reviewDetail(), reviewed: true, status: "ready" as const };
  }

  it("защищает правки от закрытия и Escape, а отказ от закрытия сохраняет ввод", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    const { onClose } = renderViewer();
    await screen.findByText("Иванова");
    await userEvent.click(
      screen.getByRole("button", { name: "Изменить: фамилия" }),
    );
    await userEvent.type(screen.getByRole("textbox"), " правка");
    await userEvent.click(
      screen.getByRole("button", { name: "Закрыть карточку" }),
    );
    expect(await screen.findByRole("alertdialog")).toBeVisible();
    expect(onClose).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveValue("Иванова правка");
    expect(onClose).not.toHaveBeenCalled();
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(
      await screen.findByRole("button", { name: "Перейти без сохранения" }),
    );
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("защищает черновик при переходе к помощнику", async () => {
    mockApi({ "GET /documents/doc-1": makeDetail() });
    const { onCopilot } = renderViewer();
    await screen.findByText("Иванова");
    await userEvent.click(
      screen.getByRole("button", { name: "Изменить: фамилия" }),
    );
    await userEvent.type(screen.getByRole("textbox"), " правка");
    await userEvent.click(
      screen.getByRole("button", { name: "Спросить помощника" }),
    );
    expect(await screen.findByRole("alertdialog")).toBeVisible();
    expect(onCopilot).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", { name: "Продолжить редактирование" }),
    );
    expect(screen.getByRole("textbox")).toHaveValue("Иванова правка");
    expect(onCopilot).not.toHaveBeenCalled();
  });
});
