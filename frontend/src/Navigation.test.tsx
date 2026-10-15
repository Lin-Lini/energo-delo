import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BottomNav, NAV_ITEMS, Sidebar, serviceStatus } from "./Navigation";
import { makeOverview } from "./test/api";

describe("serviceStatus", () => {
  it("сообщает об ошибке соединения в первую очередь", () => {
    expect(
      serviceStatus(makeOverview({ processing: true }), "Сбой"),
    ).toMatchObject({
      tone: "error",
      label: "Нет связи",
    });
  });

  it("показывает обработку и режим модели", () => {
    const overview = makeOverview({ processing: true });
    overview.model.provider = "proxyapi";
    expect(serviceStatus(overview, "")).toEqual({
      tone: "busy",
      label: "Идёт обработка",
      mode: "OCR + модель через API",
    });
  });

  it("не сообщает о готовности до первого ответа сервера", () => {
    expect(serviceStatus(null, "")).toMatchObject({
      tone: "checking",
      label: "Подключаемся…",
    });
  });

  it("по умолчанию — готов к работе локально", () => {
    expect(serviceStatus(makeOverview(), "")).toEqual({
      tone: "ok",
      label: "Готов к работе",
      mode: "Локальная обработка",
    });
  });
});

const status = serviceStatus(makeOverview(), "");

describe("Sidebar", () => {
  it("отмечает текущий раздел и показывает счётчики", () => {
    render(
      <Sidebar
        view="mail"
        onNavigate={() => {}}
        counters={{ registry: 76, mail: 3 }}
        alerts={{}}
        status={status}
      />,
    );
    const nav = screen.getByRole("navigation", { name: "Основная навигация" });
    expect(within(nav).getAllByRole("button")).toHaveLength(NAV_ITEMS.length);
    expect(
      within(nav).getByRole("button", { name: /Почта юристу/ }),
    ).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByText("76")).toBeVisible();
    expect(screen.getByText("Готов к работе")).toBeVisible();
  });

  it("переходит в выбранный раздел, а логотип ведёт в рабочую очередь", async () => {
    const onNavigate = vi.fn();
    render(
      <Sidebar
        view="registry"
        onNavigate={onNavigate}
        counters={{}}
        alerts={{}}
        status={status}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Настройки/ }));
    await userEvent.click(
      screen.getByRole("button", { name: "ЭнергоДело — на главную" }),
    );
    expect(onNavigate.mock.calls).toEqual([["settings"], ["legal"]]);
  });
});

describe("BottomNav", () => {
  it("использует короткие подписи для всех разделов", async () => {
    const onNavigate = vi.fn();
    render(
      <BottomNav
        view="registry"
        onNavigate={onNavigate}
        counters={{}}
        alerts={{}}
      />,
    );
    const labels = screen
      .getAllByRole("button")
      .map((button) => button.textContent);
    expect(labels).toEqual(NAV_ITEMS.map((item) => item.shortLabel));

    expect(
      screen.queryByRole("button", { name: /Качество/ }),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Настройки" }));
    expect(onNavigate).toHaveBeenCalledWith("settings");
  });
});
