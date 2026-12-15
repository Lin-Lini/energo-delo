import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import DocumentSearch from "./DocumentSearch";
import { callsTo, mockApi } from "./test/api";

const hit = {
  page: 9,
  start: 1050,
  end: 1054,
  quote: "5000",
  page_text_sha256: "a".repeat(64),
  snippet: { text: "Сумма 5000 руб.", start: 6, end: 10 },
};
const result = {
  query: "5000",
  matches: [hit],
  total: 1,
  offset: 0,
  pages_searched: 9,
  empty_pages: 0,
};

describe("DocumentSearch", () => {
  it("открывает точное совпадение на поздней странице с ревизией и хешем", async () => {
    const fetchMock = mockApi({
      "POST /documents/doc-1/source/search": result,
    });
    const onSelect = vi.fn();
    render(<DocumentSearch id="doc-1" revision={5} onSelect={onSelect} />);
    await userEvent.type(screen.getByRole("searchbox"), "5000");
    await userEvent.click(screen.getByRole("button", { name: "Найти" }));
    await userEvent.click(
      await screen.findByRole("button", { name: /Страница 9/ }),
    );
    expect(onSelect).toHaveBeenCalledWith({
      page: 9,
      quote: "5000",
      start: 1050,
      end: 1054,
      revision: 5,
      page_text_sha256: "a".repeat(64),
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Проверено страниц: 9",
    );
    expect(
      JSON.parse(
        String(
          callsTo(fetchMock, "/documents/doc-1/source/search")[0].init?.body,
        ),
      ),
    ).toEqual({ query: "5000", revision: 5, offset: 0, limit: 30 });
  });

  it("не выдаёт отсутствие совпадений за отсутствие факта в оригинале", async () => {
    mockApi({
      "POST /documents/doc-1/source/search": {
        ...result,
        matches: [],
        total: 0,
        empty_pages: 2,
      },
    });
    render(<DocumentSearch id="doc-1" revision={5} onSelect={vi.fn()} />);
    await userEvent.type(screen.getByRole("searchbox"), "5000{Enter}");
    await screen.findByText(/не подтверждает отсутствие факта/);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Без извлечённого текста: 2",
    );
  });

  it("убирает результаты прежнего запроса сразу при вводе нового", async () => {
    mockApi({ "POST /documents/doc-1/source/search": result });
    render(<DocumentSearch id="doc-1" revision={5} onSelect={vi.fn()} />);
    await userEvent.type(screen.getByRole("searchbox"), "5000{Enter}");
    await screen.findByRole("button", { name: /Страница 9/ });
    await userEvent.type(screen.getByRole("searchbox"), "1");
    expect(
      screen.queryByRole("button", { name: /Страница 9/ }),
    ).not.toBeInTheDocument();
  });
});
