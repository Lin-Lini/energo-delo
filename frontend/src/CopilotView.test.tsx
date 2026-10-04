import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import CopilotView from "./CopilotView";
import { callsTo, makeDocument, mockApi } from "./test/api";

const answer = {
  id: "answer-1",
  question: "Что проверить в документе?",
  answer: "Проверьте фамилию должника.",
  mode: "local",
  document_ids: ["doc-1"],
  revisions: { "doc-1": 1 },
  created_at: "2026-10-04T10:00:00Z",
  sources: [
    {
      id: "s1",
      document_id: "doc-1",
      filename: "ocr_001.pdf",
      page: 2,
      field: "фамилия",
      kind: "document",
      text: "должник Иванова",
    },
  ],
  citations: [],
  actions: [
    { type: "open_document", document_id: "doc-1", label: "Открыть документ" },
  ],
  context_limited: false,
  trace: [],
};

function api(extra = {}) {
  return mockApi({
    "GET /copilot/capabilities": {
      model_available: false,
      enabled: true,
      max_documents: 3,
      connectors: [],
    },
    "GET /copilot/history": [],
    "GET /documents": { items: [makeDocument()], total: 1, page: 1 },
    ...extra,
  });
}

describe("CopilotView", () => {
  it("просит выбрать документ, пока ничего не выбрано", async () => {
    api();
    render(
      <CopilotView
        initialDocumentId={null}
        onOpen={vi.fn()}
        onMail={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Выберите документ" }),
    ).toBeVisible();
    expect(await screen.findByText("ocr_001.pdf")).toBeVisible();
    expect(
      screen.getByRole("textbox", { name: "Вопрос по документам" }),
    ).toBeDisabled();
  });

  it("задаёт вопрос по выбранному документу и показывает ответ", async () => {
    const fetchMock = api({ "POST /copilot/ask": answer });
    const onOpen = vi.fn();
    render(
      <CopilotView initialDocumentId={null} onOpen={onOpen} onMail={vi.fn()} />,
    );

    await userEvent.click(
      await screen.findByRole("button", { name: /ocr_001.pdf/ }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Что проверить в документе?" }),
    );

    expect(
      await screen.findByText("Проверьте фамилию должника."),
    ).toBeVisible();
    const [ask] = callsTo(fetchMock, "/copilot/ask");
    expect(JSON.parse(String(ask.init?.body))).toEqual({
      question: "Что проверить в документе?",
      document_ids: ["doc-1"],
      use_model: false,
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Открыть документ" }),
    );
    expect(onOpen).toHaveBeenCalledWith("doc-1");
  });

  it("отправляет вопрос по Enter", async () => {
    const fetchMock = api({ "POST /copilot/ask": answer });
    render(
      <CopilotView
        initialDocumentId="doc-1"
        onOpen={vi.fn()}
        onMail={vi.fn()}
      />,
    );
    // Документ, открытый из карточки, уже выбран.
    await screen.findByRole("button", { name: /ocr_001.pdf/, pressed: true });

    const textarea = screen.getByRole("textbox", {
      name: "Вопрос по документам",
    });
    await userEvent.type(textarea, "Какая сумма долга?{Enter}");

    await waitFor(() =>
      expect(callsTo(fetchMock, "/copilot/ask")).toHaveLength(1),
    );
    expect(
      JSON.parse(String(callsTo(fetchMock, "/copilot/ask")[0].init?.body)),
    ).toMatchObject({
      question: "Какая сумма долга?",
    });
  });
});
