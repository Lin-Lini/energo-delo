import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import App from "./App";
import { makeDocument, makeMail, makeOverview, mockApi } from "./test/api";

function api() {
  return mockApi({
    "GET /overview": makeOverview(),
    "GET /batches": [],
    "GET /outbox": [makeMail()],
    "GET /documents": { items: [makeDocument()], total: 1, page: 1 },
    "GET /settings": { mail_to: "lawyer@demo.local", auto_mail: true },
  });
}

describe("App", () => {
  it("открывается на реестре документов", async () => {
    api();
    render(<App />);

    expect(
      screen.getByRole("heading", { level: 1, name: "Реестр документов" }),
    ).toBeVisible();
    expect(await screen.findByText("ocr_001.pdf")).toBeVisible();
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
});
