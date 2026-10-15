import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
