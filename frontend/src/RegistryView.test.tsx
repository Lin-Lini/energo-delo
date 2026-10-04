import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import RegistryView from "./RegistryView";
import { callsTo, makeDocument, makeOverview, mockApi } from "./test/api";

const courtOrder = makeDocument();
const legalAct = makeDocument({
  id: "doc-2",
  filename: "legal_acts/Акт_01.pdf",
  document_type: "legal_act",
  needs_lawyer: true,
  field_count: 0,
  missing_count: 0,
});

function renderRegistry(
  props: Partial<Parameters<typeof RegistryView>[0]> = {},
) {
  const defaults = {
    overview: makeOverview(),
    batches: [],
    lastUpdate: 0,
    sendingMail: false,
    onOpen: vi.fn(),
    onUpload: vi.fn(),
    onRefresh: vi.fn(),
    onSendToLawyer: vi.fn().mockResolvedValue(true),
    notify: vi.fn(),
  };
  render(<RegistryView {...defaults} {...props} />);
  return { ...defaults, ...props };
}

describe("RegistryView", () => {
  it("загружает первую страницу реестра и показывает документы", async () => {
    const fetchMock = mockApi({
      "GET /documents": { items: [courtOrder, legalAct], total: 2, page: 1 },
    });
    renderRegistry();

    expect(await screen.findByText("ocr_001.pdf")).toBeVisible();
    expect(screen.getByText("Акт_01.pdf")).toBeVisible();
    expect(screen.getByText("1–2 из 2")).toBeVisible();

    const [call] = callsTo(fetchMock, "/documents");
    expect(Object.fromEntries(call.url.searchParams)).toEqual({
      page: "1",
      page_size: "10",
      query: "",
      status: "all",
      document_type: "all",
    });
  });

  it("фильтрует по статусу через вкладки", async () => {
    const fetchMock = mockApi({
      "GET /documents": ({ url }: { url: URL }) =>
        url.searchParams.get("status") === "review"
          ? { items: [courtOrder], total: 1, page: 1 }
          : { items: [courtOrder, legalAct], total: 2, page: 1 },
    });
    renderRegistry();
    await screen.findByText("Акт_01.pdf");

    await userEvent.click(screen.getByRole("tab", { name: /На проверку/ }));

    await waitFor(() =>
      expect(screen.queryByText("Акт_01.pdf")).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("tab", { name: /На проверку/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const statuses = callsTo(fetchMock, "/documents").map(({ url }) =>
      url.searchParams.get("status"),
    );
    expect(statuses).toContain("review");
  });

  it("открывает документ по клику на строку", async () => {
    mockApi({ "GET /documents": { items: [courtOrder], total: 1, page: 1 } });
    const { onOpen } = renderRegistry();

    await screen.findByText("ocr_001.pdf");
    await userEvent.click(screen.getByRole("row", { name: /ocr_001.pdf/ }));
    expect(onOpen).toHaveBeenCalledWith("doc-1");
  });

  it("направляет юристу только подходящие выбранные документы", async () => {
    mockApi({
      "GET /documents": { items: [courtOrder, legalAct], total: 2, page: 1 },
    });
    const { onSendToLawyer, onOpen } = renderRegistry();
    await screen.findByText("Акт_01.pdf");

    await userEvent.click(
      screen.getByLabelText("Выбрать все документы на странице"),
    );
    const bar = screen.getByText(/Выбрано:/).closest("div")!;
    expect(within(bar).getByText("2")).toBeVisible();

    await userEvent.click(
      within(bar).getByRole("button", { name: "Направить юристу (1)" }),
    );

    expect(onSendToLawyer).toHaveBeenCalledWith(["doc-2"]);
    expect(onOpen).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(screen.queryByText(/Выбрано:/)).not.toBeInTheDocument(),
    );
  });

  it("для пустого реестра предлагает загрузить документы", async () => {
    mockApi({ "GET /documents": { items: [], total: 0, page: 1 } });
    const { onUpload } = renderRegistry({
      overview: makeOverview({ total: 0 }),
    });

    expect(await screen.findByText("Документов пока нет")).toBeVisible();
    const empty = screen
      .getByText("Документов пока нет")
      .closest(".empty-state")!;
    await userEvent.click(
      within(empty as HTMLElement).getByRole("button", {
        name: /Добавить документы/,
      }),
    );
    expect(onUpload).toHaveBeenCalled();
  });

  it("показывает вкладку ошибок, только если они есть", async () => {
    mockApi({ "GET /documents": { items: [courtOrder], total: 1, page: 1 } });
    renderRegistry({ overview: makeOverview({ errors: 2 }) });
    expect(await screen.findByRole("tab", { name: /Ошибки/ })).toBeVisible();
  });

  it("запускает учебный пакет", async () => {
    const fetchMock = mockApi({
      "GET /documents": { items: [courtOrder], total: 1, page: 1 },
      "POST /batches/demo": { total: 76 },
    });
    const { notify, onRefresh } = renderRegistry();

    await userEvent.click(
      screen.getByRole("button", { name: /Учебный пакет/ }),
    );

    await waitFor(() =>
      expect(notify).toHaveBeenCalledWith(
        "Учебный пакет принят: 76 документов",
      ),
    );
    expect(onRefresh).toHaveBeenCalled();
    expect(callsTo(fetchMock, "/batches/demo")).toHaveLength(1);
  });
});
