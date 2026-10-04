import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  FileSearch,
  LoaderCircle,
  MessageSquare,
  X,
} from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import type { DocumentSummary } from "./types";

type Source = {
  id: string;
  document_id: string | null;
  filename: string;
  page: number | null;
  field: string | null;
  kind: string;
  text: string;
};
type Answer = {
  id: string;
  question: string;
  answer: string;
  mode: string;
  document_ids: string[];
  revisions: Record<string, number>;
  created_at: string;
  sources: Source[];
  citations: { source_id: string; quote: string }[];
  actions: { type: string; document_id: string; label: string }[];
  context_limited: boolean;
  trace: { node: string; status: string; duration_ms: number }[];
};
type Capabilities = {
  model_available: boolean;
  enabled: boolean;
  max_documents: number;
  connectors: { name: string; enabled: boolean }[];
};
type Props = {
  initialDocumentId: string | null;
  onOpen: (id: string) => void;
  onMail: () => void;
};
const QUESTIONS = [
  "Что проверить в документе?",
  "Откуда взялись суммы взыскания?",
  "Почему акт направлен юристу?",
];

export default function CopilotView({
  initialDocumentId,
  onOpen,
  onMail,
}: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [ids, setIds] = useState<string[]>(
    initialDocumentId ? [initialDocumentId] : [],
  );
  const [query, setQuery] = useState("");
  const [question, setQuestion] = useState("");
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [useModel, setUseModel] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const answerPanel = useRef<HTMLDivElement>(null);
  const visibleAnswers = ids.length
    ? answers.filter(
        (a) =>
          a.document_ids.length === ids.length &&
          a.document_ids.every((id) => ids.includes(id)),
      )
    : [];
  useEffect(() => {
    const panel = answerPanel.current;
    if (panel) panel.scrollTop = panel.scrollHeight;
  }, [answers, ids]);
  const epoch = useRef(0);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    let active = true;
    request<Capabilities>("/copilot/capabilities")
      .then((c) => {
        if (active) {
          setCapabilities(c);
          setUseModel(c.model_available);
        }
      })
      .catch((e) => active && setError(messageOf(e)));
    request<Answer[]>("/copilot/history")
      .then((r) => active && setAnswers(r.reverse()))
      .catch(() => {});
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, []);
  useEffect(() => {
    const current = ++epoch.current;
    const timer = window.setTimeout(() => {
      request<{ items: DocumentSummary[] }>(
        `/documents?page=1&page_size=50&query=${encodeURIComponent(query)}`,
      )
        .then(async (r) => {
          const extra =
            initialDocumentId &&
            !r.items.some((d) => d.id === initialDocumentId)
              ? [
                  await request<DocumentSummary>(
                    `/documents/${initialDocumentId}`,
                  ),
                ]
              : [];
          if (current === epoch.current) setDocuments([...extra, ...r.items]);
        })
        .catch((e) => current === epoch.current && setError(messageOf(e)));
    }, 200);
    return () => window.clearTimeout(timer);
  }, [query, initialDocumentId]);
  useEffect(() => {
    if (initialDocumentId) setIds([initialDocumentId]);
  }, [initialDocumentId]);

  async function ask(text = question) {
    if (busy || !ids.length || text.trim().length < 3) return;
    setBusy(true);
    setError("");
    const abort = new AbortController();
    controller.current = abort;
    try {
      const result = await request<Answer>("/copilot/ask", {
        method: "POST",
        signal: abort.signal,
        body: JSON.stringify({
          question: text,
          document_ids: ids,
          use_model: useModel,
        }),
      });
      setAnswers((old) => [...old, result]);
      setQuestion("");
    } catch (e) {
      if (!abort.signal.aborted) setError(messageOf(e));
    } finally {
      if (!abort.signal.aborted) setBusy(false);
    }
  }

  return (
    <section className="copilot-layout">
      <aside className="copilot-context">
        <header>
          <FileSearch size={18} />
          <h2>Документы в контексте</h2>
          <span>{ids.length}/3</span>
        </header>
        <input
          className="copilot-search"
          aria-label="Поиск документов для помощника"
          placeholder="Найти документ"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="copilot-documents">
          {documents.map((doc) => (
            <button
              key={doc.id}
              className={ids.includes(doc.id) ? "selected" : ""}
              disabled={
                busy ||
                (!ids.includes(doc.id) && ids.length >= 3) ||
                ["queued", "processing", "error"].includes(doc.status)
              }
              onClick={() =>
                setIds((old) =>
                  old.includes(doc.id)
                    ? old.filter((id) => id !== doc.id)
                    : [...old, doc.id],
                )
              }
            >
              <span className="copilot-check">
                {ids.includes(doc.id) && <Check size={13} />}
              </span>
              <span>
                {doc.filename.split("/").pop()}
                <small>
                  {doc.status === "review"
                    ? "Есть спорные сведения"
                    : doc.status === "error"
                      ? "Ошибка обработки"
                      : "Обработан"}
                </small>
              </span>
            </button>
          ))}
        </div>
        <footer>
          <span className="status-dot" /> Только выбранные документы
        </footer>
      </aside>
      <div className="copilot-main">
        {!visibleAnswers.length && (
          <div className="copilot-welcome">
            <MessageSquare size={26} />
            <h2>Разберём документ</h2>
            <p>Суммы, источники и следующий шаг.</p>
            <div className="copilot-prompts">
              {QUESTIONS.map((text) => (
                <button
                  key={text}
                  disabled={!ids.length || busy}
                  onClick={() => void ask(text)}
                >
                  {text}
                  <ArrowUp size={14} />
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="copilot-answers" ref={answerPanel}>
          {visibleAnswers.map((answer) => (
            <article key={answer.id} className="copilot-answer">
              <div className="copilot-question">{answer.question}</div>
              <header>
                <MessageSquare size={16} />
                <strong>
                  {answer.mode === "model"
                    ? "Ответ помощника"
                    : "Обзор документа"}
                </strong>
                <span>
                  {answer.mode === "fallback"
                    ? "Ответ модели не принят · локальная проверка"
                    : answer.mode === "model"
                      ? "С источниками"
                      : "Без обращения к модели"}
                </span>
              </header>
              <p className="copilot-answer-text">{answer.answer}</p>
              {answer.context_limited && (
                <p className="copilot-notice">
                  В контекст вошла часть документа.
                </p>
              )}
              <div className="copilot-actions">
                {answer.actions.map((action, i) => (
                  <button
                    key={i}
                    onClick={() =>
                      action.type === "open_mail"
                        ? onMail()
                        : onOpen(action.document_id)
                    }
                  >
                    {action.label}
                  </button>
                ))}
              </div>
              <details>
                <summary>
                  Источники ({answer.citations.length || answer.sources.length})
                </summary>
                {(answer.citations.length
                  ? answer.citations.map((c) => ({
                      ...answer.sources.find((s) => s.id === c.source_id)!,
                      text: c.quote,
                    }))
                  : answer.sources
                ).map((source, i) => (
                  <div key={`${source.id}-${i}`} className="copilot-source">
                    <button
                      disabled={!source.document_id}
                      onClick={() =>
                        source.document_id && onOpen(source.document_id)
                      }
                    >
                      {source.filename}
                      {source.page ? ` · стр. ${source.page}` : ""}
                      <small>
                        {source.kind === "registry"
                          ? "Запись реестра"
                          : source.kind === "guidance"
                            ? "Памятка продукта"
                            : source.kind === "calculation"
                              ? "Расчёт по реестру"
                              : "Документ"}
                      </small>
                    </button>
                    <blockquote>{source.text}</blockquote>
                  </div>
                ))}
              </details>
              <details>
                <summary>Ход обработки</summary>
                <ol className="copilot-trace">
                  {answer.trace.map((stage, i) => (
                    <li key={i}>
                      <span>{stage.node.replace("copilot.", "")}</span>
                      <span>
                        {stage.status === "completed"
                          ? "Готово"
                          : stage.status === "skipped"
                            ? "Пропущено"
                            : "Ошибка"}{" "}
                        · {Math.round(stage.duration_ms)} мс
                      </span>
                    </li>
                  ))}
                </ol>
              </details>
            </article>
          ))}
        </div>
        <form
          className="copilot-compose"
          onSubmit={(e) => {
            e.preventDefault();
            void ask();
          }}
        >
          {error && (
            <div className="copilot-error" role="alert">
              {error}
              <button
                type="button"
                aria-label="Закрыть ошибку помощника"
                onClick={() => setError("")}
              >
                <X size={14} />
              </button>
            </div>
          )}
          <textarea
            aria-label="Вопрос по документам"
            rows={3}
            maxLength={1200}
            placeholder={
              ids.length
                ? "Задать вопрос по выбранным документам…"
                : "Выберите документ слева"
            }
            disabled={busy}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <footer>
            <label>
              <input
                type="checkbox"
                checked={useModel}
                disabled={busy || !capabilities?.model_available}
                onChange={(e) => setUseModel(e.target.checked)}
              />{" "}
              Ответ модели
            </label>
            <button
              className="btn primary"
              disabled={
                busy ||
                !ids.length ||
                question.trim().length < 3 ||
                !capabilities?.enabled
              }
            >
              {busy ? (
                <LoaderCircle className="spin" size={16} />
              ) : (
                <ArrowUp size={16} />
              )}{" "}
              {busy ? "Подготавливаем ответ" : "Отправить"}
            </button>
          </footer>
        </form>
      </div>
    </section>
  );
}
