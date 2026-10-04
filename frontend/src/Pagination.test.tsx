import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Pagination, { visiblePages } from "./Pagination";

describe("visiblePages", () => {
  it("показывает все страницы, если их не больше семи", () => {
    expect(visiblePages(3, 5)).toEqual([1, 2, 3, 4, 5]);
  });

  it("оставляет первую, последнюю и соседние с текущей", () => {
    expect(visiblePages(5, 10)).toEqual([1, 4, 5, 6, 10]);
    expect(visiblePages(1, 10)).toEqual([1, 2, 10]);
  });
});

describe("Pagination", () => {
  it("ничего не выводит для одной страницы", () => {
    const { container } = render(
      <Pagination page={1} pageCount={1} onChange={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("отмечает текущую страницу и пропуски", () => {
    render(<Pagination page={5} pageCount={10} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Страница 5" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getAllByText("…")).toHaveLength(2);
  });

  it("переключает страницы и блокирует «назад» на первой", async () => {
    const onChange = vi.fn();
    render(<Pagination page={1} pageCount={3} onChange={onChange} />);

    expect(
      screen.getByRole("button", { name: "Предыдущая страница" }),
    ).toBeDisabled();
    await userEvent.click(
      screen.getByRole("button", { name: "Следующая страница" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Страница 3" }));

    expect(onChange.mock.calls).toEqual([[2], [3]]);
  });
});
