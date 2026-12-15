import { fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { describe, expect, it, vi } from "vitest";
import {
  Empty,
  PageHeader,
  StatusBadge,
  fieldLabel,
  isXml,
  shortFilename,
  typeLabel,
  useDialog,
} from "./ui";

describe("подписи", () => {
  it("переводит тип документа и оставляет неизвестный как есть", () => {
    expect(typeLabel("court_order")).toBe("Судебный приказ");
    expect(typeLabel("fssp_order")).toBe("Постановление ФССП");
    expect(typeLabel("new_type")).toBe("new_type");
    expect(typeLabel("")).toBe("Определяется");
  });

  it("переводит колонку таблицы, включая исходное «отчетство»", () => {
    expect(fieldLabel("отчетство")).toBe("Отчество");
    expect(fieldLabel("IdDebtSum")).toBe("Сумма взыскания, ₽");
    expect(fieldLabel("unknown_column")).toBe("unknown_column");
  });

  it("берёт имя файла без папок и распознаёт XML", () => {
    expect(shortFilename("fssp/O_IP/fssp_001.xml")).toBe("fssp_001.xml");
    expect(isXml("fssp_001.XML")).toBe(true);
    expect(isXml("Акт_01.pdf")).toBe(false);
  });
});

it("родительский диалог не перехватывает Escape вложенного предупреждения или обработанное событие", () => {
  const close = vi.fn();
  function Dialog() {
    const ref = useRef<HTMLDivElement>(null);
    useDialog(ref, close);
    return (
      <div ref={ref} tabIndex={-1}>
        <button onKeyDown={(event) => event.preventDefault()}>
          Обработать клавишу
        </button>
        <button>Закрыть родителя</button>
        <div role="alertdialog">
          <button>Продолжить правки</button>
        </div>
      </div>
    );
  }
  render(<Dialog />);
  fireEvent.keyDown(screen.getByRole("button", { name: "Продолжить правки" }), {
    key: "Escape",
  });
  fireEvent.keyDown(
    screen.getByRole("button", { name: "Обработать клавишу" }),
    { key: "Escape" },
  );
  expect(close).not.toHaveBeenCalled();
  fireEvent.keyDown(screen.getByRole("button", { name: "Закрыть родителя" }), {
    key: "Escape",
  });
  expect(close).toHaveBeenCalledOnce();
});

describe("StatusBadge", () => {
  it("показывает подпись статуса", () => {
    render(<StatusBadge status="review" />);
    expect(screen.getByText("На проверку")).toHaveClass("badge-review");
  });
});

describe("PageHeader", () => {
  it("выводит заголовок, описание и действия", () => {
    render(
      <PageHeader
        title="Реестр"
        description="Описание страницы"
        actions={<button>Действие</button>}
      />,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Реестр" }),
    ).toBeVisible();
    expect(screen.getByText("Описание страницы")).toBeVisible();
    expect(screen.getByRole("button", { name: "Действие" })).toBeVisible();
  });
});

describe("Empty", () => {
  it("выводит заголовок и содержимое", () => {
    render(
      <Empty title="Пусто">
        <p>Добавьте документы</p>
      </Empty>,
    );
    expect(screen.getByRole("heading", { name: "Пусто" })).toBeVisible();
    expect(screen.getByText("Добавьте документы")).toBeVisible();
  });
});
