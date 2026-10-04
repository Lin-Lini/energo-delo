import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import MailView from "./MailView";
import { makeMail } from "./test/api";

function renderMail(props: Partial<Parameters<typeof MailView>[0]> = {}) {
  const defaults = {
    mail: [],
    pendingCount: 0,
    busy: false,
    local: true,
    onSend: vi.fn(),
    onOpen: vi.fn(),
    notify: vi.fn(),
  };
  render(<MailView {...defaults} {...props} />);
  return { ...defaults, ...props };
}

describe("MailView", () => {
  it("без писем показывает пустое состояние", () => {
    renderMail();
    expect(
      screen.getByRole("heading", { name: "Писем пока нет" }),
    ).toBeVisible();
    expect(screen.getByText(/Демо-режим/)).toBeVisible();
  });

  it("предлагает сформировать письма для ожидающих документов", async () => {
    const { onSend } = renderMail({ pendingCount: 3 });
    expect(screen.getByText("Ждут отправки: 3")).toBeVisible();

    await userEvent.click(
      screen.getByRole("button", { name: "Сформировать письма" }),
    );
    expect(onSend).toHaveBeenCalled();
  });

  it("в режиме SMTP предлагает отправить письма", () => {
    renderMail({ pendingCount: 1, local: false });
    expect(screen.getByRole("button", { name: "Отправить" })).toBeVisible();
  });

  it("открывает выбранное письмо и карточку документа", async () => {
    const mail = [
      makeMail(),
      makeMail({
        id: "mail-2",
        document_id: "doc-3",
        subject: "Требуется проверка юриста: Акт_02.pdf",
        status: "failed",
        error: "Сервер недоступен",
      }),
    ];
    const { onOpen } = renderMail({ mail });

    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      "Акт_01.pdf",
    );

    await userEvent.click(screen.getByRole("button", { name: /Акт_02.pdf/ }));
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      "Акт_02.pdf",
    );
    expect(screen.getByText("Сервер недоступен")).toBeVisible();

    await userEvent.click(
      screen.getByRole("button", { name: /Почему документ направлен юристу/ }),
    );
    expect(onOpen).toHaveBeenCalledWith("doc-3");
  });
});
