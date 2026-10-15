import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import SourcePreview from "./SourcePreview";
import { mockApi } from "./test/api";

const props = {
  id: "doc-1",
  filename: "source.pdf",
  revision: 3,
  page: 2,
  text: "😀 TARGET затем TARGET",
  asText: false,
  anchor: { page: 2, quote: "TARGET", revision: 3 },
  onImageError: vi.fn(),
  onShowText: vi.fn(),
};
const first = {
  page: 2,
  start: 2,
  end: 8,
  quote: "TARGET",
  boxes: [[0.1, 0.2, 0.3, 0.25]],
  snippet: { text: "Первый TARGET", start: 7, end: 13 },
};
const second = {
  ...first,
  start: 15,
  end: 21,
  boxes: [[0.1, 0.6, 0.3, 0.65]],
  snippet: { text: "Второй TARGET", start: 7, end: 13 },
};

describe("SourcePreview", () => {
  it("не выбирает произвольное повторение цитаты и выделяет выбранное место", async () => {
    mockApi({
      "POST /documents/doc-1/source/locate": {
        matches: [first, second],
        total: 2,
        page: 2,
        original_available: true,
      },
    });
    render(<SourcePreview {...props} />);
    fireEvent.load(screen.getByRole("img", { name: /Страница 2/ }));
    const select = await screen.findByRole("combobox", {
      name: "Выбрать вхождение цитаты",
    });
    expect(
      screen.queryByRole("img", { name: "Выделенный фрагмент источника" }),
    ).not.toBeInTheDocument();
    await userEvent.selectOptions(select, "1");
    const overlay = screen.getByRole("img", {
      name: "Выделенный фрагмент источника",
    });
    expect(overlay.querySelector("rect")).toHaveAttribute("y", "0.6");
  });

  it("выделяет текст по Unicode-границам даже после emoji", async () => {
    mockApi({
      "POST /documents/doc-1/source/locate": {
        matches: [first],
        total: 1,
        page: 2,
      },
    });
    const { container } = render(<SourcePreview {...props} asText />);
    await screen.findByText("Фрагмент выделен в тексте");
    expect(container.querySelector("mark")).toHaveTextContent("TARGET");
    expect(container.querySelector("pre")?.textContent).toBe(props.text);
  });

  it("сохраняет текстовую привязку при отсутствии координат и не рисует рамку", async () => {
    mockApi({
      "POST /documents/doc-1/source/locate": {
        matches: [{ ...first, boxes: [] }],
        total: 1,
        page: 2,
      },
    });
    render(<SourcePreview {...props} />);
    fireEvent.load(screen.getByRole("img", { name: /Страница 2/ }));
    await screen.findByText(/Координаты изображения недоступны/);
    expect(
      screen.queryByRole("button", { name: "К выделению" }),
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Показать фрагмент в тексте" }),
    );
    expect(props.onShowText).toHaveBeenCalled();
    expect(
      screen.queryByRole("img", { name: "Выделенный фрагмент источника" }),
    ).not.toBeInTheDocument();
  });

  it("убирает прежнее выделение при переходе к другому источнику", async () => {
    let finish: (response: Response) => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          Response.json({ matches: [first], total: 1, page: 2 }),
        )
        .mockImplementationOnce(
          () =>
            new Promise<Response>((resolve) => {
              finish = resolve;
            }),
        ),
    );
    const { rerender, container } = render(<SourcePreview {...props} asText />);
    await screen.findByText("Фрагмент выделен в тексте");
    expect(container.querySelector("mark")).not.toBeNull();
    rerender(
      <SourcePreview
        {...props}
        anchor={{ page: 2, quote: "затем", revision: 3 }}
        asText
      />,
    );
    expect(container.querySelector("mark")).toBeNull();
    finish(Response.json({ matches: [], total: 0, page: 2 }));
    await screen.findByText(/Цитата не найдена/);
  });

  it("показывает конфликт версии и не выделяет устаревшую цитату", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { detail: "Документ изменился. Откройте актуальную версию." },
            { status: 409 },
          ),
        ),
    );
    render(<SourcePreview {...props} asText />);
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Документ изменился"),
    );
    expect(document.querySelector("mark")).toBeNull();
  });
});
