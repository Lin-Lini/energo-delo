import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import UploadDialog, { formatSize } from "./UploadDialog";
import { callsTo, mockApi } from "./test/api";

const pdf = (name: string) =>
  new File(["%PDF"], name, { type: "application/pdf" });

function renderDialog() {
  const props = { onClose: vi.fn(), onUploaded: vi.fn(), notify: vi.fn() };
  render(<UploadDialog {...props} />);
  const input = screen.getByTestId("file-input") as HTMLInputElement;
  return { ...props, input };
}

describe("formatSize", () => {
  it("показывает килобайты и мегабайты", () => {
    expect(formatSize(1500)).toBe("2 КБ");
    expect(formatSize(3 * 1024 * 1024)).toBe("3.0 МБ");
  });
});

describe("UploadDialog", () => {
  it("кнопка загрузки неактивна, пока файлы не выбраны", () => {
    renderDialog();
    expect(
      screen.getByRole("button", { name: "Начать обработку" }),
    ).toBeDisabled();
  });

  it("пропускает неподдерживаемые файлы и объясняет почему", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const { input } = renderDialog();

    await user.upload(input, [pdf("Акт_01.pdf"), new File(["x"], "архив.zip")]);

    expect(screen.getByText("Акт_01.pdf")).toBeVisible();
    expect(screen.queryByText("архив.zip")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Пропущено файлов: 1");
  });

  it("убирает файл из списка", async () => {
    const { input } = renderDialog();
    await userEvent.upload(input, [pdf("Акт_01.pdf"), pdf("Акт_02.pdf")]);

    await userEvent.click(
      screen.getByRole("button", { name: "Убрать Акт_01.pdf" }),
    );

    expect(screen.queryByText("Акт_01.pdf")).not.toBeInTheDocument();
    expect(screen.getByText("Выбрано: 1")).toBeVisible();
  });

  it("отправляет файлы на сервер и закрывается", async () => {
    const fetchMock = mockApi({ "POST /batches": { total: 2 } });
    const { input, onClose, onUploaded, notify } = renderDialog();
    await userEvent.upload(input, [pdf("Акт_01.pdf"), pdf("Акт_02.pdf")]);

    await userEvent.click(
      screen.getByRole("button", { name: "Начать обработку" }),
    );

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const [call] = callsTo(fetchMock, "/batches");
    const body = call.init?.body as FormData;
    expect(body.getAll("files").map((file) => (file as File).name)).toEqual([
      "Акт_01.pdf",
      "Акт_02.pdf",
    ]);
    expect(onUploaded).toHaveBeenCalled();
    expect(notify).toHaveBeenCalledWith(
      "Принято документов: 2. Обработка началась.",
    );
  });

  it("показывает ошибку сервера и остаётся открытым", async () => {
    mockApi({});
    const { input, onClose } = renderDialog();
    await userEvent.upload(input, pdf("Акт_01.pdf"));

    await userEvent.click(
      screen.getByRole("button", { name: "Начать обработку" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Нет мока для POST /batches",
    );
    expect(onClose).not.toHaveBeenCalled();
  });
});
