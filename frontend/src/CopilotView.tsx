import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  ChevronDown,
  FileSearch,
  LoaderCircle,
  MessageSquare,
  Search,
  X,
} from "lucide-react";
import { request } from "./api";
import { PageHeader, messageOf, shortFilename } from "./ui";
import type { DocumentSummary, SourceTarget } from "./types";

type Source = {
  id: string;
  document_id: string | null;
  filename: string;
  page: number | null;
  field: string | null;
  kind: string;
  text: string;
  revision?: number;
  start?: number | null;
  end?: number | null;
  page_text_sha256?: string | null;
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
  search_scope?: {
    pages_searched: number;
    documents_searched: number;
    method: string;
  };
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
  onOpen: (id: string, source?: SourceTarget) => void;
  onMail: () => void;
};

const MAX_DOCUMENTS = 3;
const QUESTIONS = [
  "Что проверить в документе?",
  "Откуда взялись суммы взыскания?",
  "Почему акт направлен юристу?",
];
const SOURCE_KINDS: Record<string, string> = {
  registry: "Запись реестра",
  guidance: "Памятка",
  calculation: "Расчёт по реестру",
};
const ANSWER_MODES: Record<string, string> = {
  model: "Ответ модели с источниками",
  fallback: "Ответ модели не прошёл проверку, показан локальный обзор",
};

const sameDocuments = (answer: Answer, ids: string[]) =>
  answer.document_ids.length === ids.length &&
  answer.document_ids.every((id) => ids.includes(id));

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
  // На узком экране список документов сворачивается.
  const [pickerOpen, setPickerOpen] = useState(!initialDocumentId);
  const answerList = useRef<HTMLDivElement>(null);
  const searchEpoch = useRef(0);
  const controller = useRef<AbortController | null>(null);

  const visibleAnswers = ids.length
    ? answers.filter((answer) => sameDocuments(answer, ids))
    : [];

  useEffect(() => {
    const list = answerList.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [answers, ids]);

  useEffect(() => {
    let active = true;
    request<Capabilities>("/copilot/capabilities")
      .then((result) => {
        if (!active) return;
        setCapabilities(result);
        setUseModel(result.model_available);
      })
      .catch((e) => active && setError(messageOf(e)));
    request<Answer[]>("/copilot/history")
      .then((history) => active && setAnswers(history.reverse()))
      .catch(() => {});
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, []);

  useEffect(() => {
    const current = ++searchEpoch.current;
    const timer = window.setTimeout(() => {
      request<{ items: DocumentSummary[] }>(
        `/documents?page=1&page_size=50&query=${encodeURIComponent(query)}`,
      )
        .then(async (result) => {
          // Документ, открытый из карточки, держим в списке, даже если он не попал в выдачу.
          const extra =
            initialDocumentId &&
            !result.items.some((doc) => doc.id === initialDocumentId)
              ? [
                  await request<DocumentSummary>(
                    `/documents/${initialDocumentId}`,
                  ),
                ]
              : [];
          if (current === searchEpoch.current)
            setDocuments([...extra, ...result.items]);
        })
        .catch(
          (e) => current === searchEpoch.current && setError(messageOf(e)),
        );
    }, 200);
    return () => window.clearTimeout(timer);
  }, [query, initialDocumentId]);

  useEffect(() => {
    if (initialDocumentId) setIds([initialDocumentId]);
  }, [initialDocumentId]);

  function toggleDocument(id: string) {
    setIds((current) =>
      current.includes(id)
        ? current.filter((item) => item !== id)
        : [...current, id],
    );
  }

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
      setAnswers((previous) => [...previous, result]);
      setQuestion("");
    } catch (e) {
      if (!abort.signal.aborted) setError(messageOf(e));
    } finally {
      if (!abort.signal.aborted) setBusy(false);
    }
  }

  const selectedNames = documents
    .filter((doc) => ids.includes(doc.id))
    .map((doc) => shortFilename(doc.filename));
  const canAsk = !busy && ids.length > 0 && !!capabilities?.enabled;

  return (
    <>
      <PageHeader
        title="Помощник"
        section={{ index: "03", label: "Анализ материалов" }}
        description="Вопросы по выбранным документам: ответы со ссылками на страницы"
      />
      <section className="copilot">
        <aside className={`card copilot-picker ${pickerOpen ? "open" : ""}`}>
          <button
            className="copilot-picker-head"
            onClick={() => setPickerOpen(!pickerOpen)}
            aria-expanded={pickerOpen}
          >
            <FileSearch size={17} />
            <span>
              <strong>Документы</strong>
              <small>
                {selectedNames.length
                  ? selectedNames.join(", ")
                  : `Выберите до ${MAX_DOCUMENTS}`}
              </small>
            </span>
            <span className="segmented-count">
              {ids.length}/{MAX_DOCUMENTS}
            </span>
            <ChevronDown size={16} className="copilot-picker-chevron" />
          </button>
          <div className="copilot-picker-body">
            <label className="search-field">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                aria-label="Поиск документов для помощника"
                placeholder="Найти документ"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <div className="copilot-documents">
              {documents.map((doc) => {
                const checked = ids.includes(doc.id);
                return (
                  <button
                    key={doc.id}
                    className={checked ? "selected" : ""}
                    aria-pressed={checked}
                    disabled={
                      busy ||
                      (!checked && ids.length >= MAX_DOCUMENTS) ||
                      ["queued", "processing", "error"].includes(doc.status)
                    }
                    onClick={() => toggleDocument(doc.id)}
                  >
                    <span className="checkmark">
                      {checked && <Check size={12} strokeWidth={3} />}
                    </span>
                    <span className="copilot-document-name">
                      {shortFilename(doc.filename)}
                      <small>
                        {doc.status === "review"
                          ? "Есть спорные поля"
                          : doc.status === "error"
                            ? "Ошибка обработки"
                            : doc.status === "ready"
                              ? "Обработан"
                              : "Обрабатывается"}
                      </small>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </aside>

        <div className="card copilot-chat">
          <div className="copilot-answers" ref={answerList}>
            {visibleAnswers.length === 0 ? (
              <div className="copilot-intro">
                <span className="empty-icon">
                  <MessageSquare size={24} strokeWidth={1.7} />
                </span>
                <h3>{ids.length ? "Задайте вопрос" : "Выберите документ"}</h3>
                <p>
                  {ids.length
                    ? "Или начните с готового вопроса:"
                    : `Отметьте до ${MAX_DOCUMENTS} документов, и помощник ответит только по ним.`}
                </p>
                {ids.length > 0 && (
                  <div className="chips">
                    {QUESTIONS.map((text) => (
                      <button
                        key={text}
                        disabled={!canAsk}
                        onClick={() => void ask(text)}
                      >
                        {text}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              visibleAnswers.map((answer) => (
                <AnswerCard
                  key={answer.id}
                  answer={answer}
                  onOpen={onOpen}
                  onMail={onMail}
                />
              ))
            )}
            {busy && (
              <div className="copilot-pending" role="status">
                <LoaderCircle size={16} className="spin" />
                Готовим ответ…
              </div>
            )}
          </div>

          <form
            className="copilot-compose"
            onSubmit={(event) => {
              event.preventDefault();
              void ask();
            }}
          >
            {error && (
              <div className="inline-error" role="alert">
                {error}
                <button
                  type="button"
                  className="icon-button small"
                  aria-label="Закрыть ошибку"
                  onClick={() => setError("")}
                >
                  <X size={14} />
                </button>
              </div>
            )}
            <div className="compose-box">
              <textarea
                aria-label="Вопрос по документам"
                rows={2}
                maxLength={1200}
                placeholder={
                  ids.length
                    ? "Спросите о суммах, датах или основаниях…"
                    : "Сначала выберите документ"
                }
                disabled={busy || !ids.length}
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  // Enter отправляет вопрос, Shift+Enter — перенос строки.
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void ask();
                  }
                }}
              />
              <div className="compose-footer">
                <label className="checkbox">
                  <input
                    type="checkbox"
                    checked={useModel}
                    disabled={busy || !capabilities?.model_available}
                    onChange={(event) => setUseModel(event.target.checked)}
                  />
                  Использовать модель
                </label>
                <button
                  className="button primary small"
                  disabled={!canAsk || question.trim().length < 3}
                  aria-label="Отправить вопрос"
                >
                  {busy ? (
                    <LoaderCircle className="spin" size={16} />
                  ) : (
                    <ArrowUp size={16} />
                  )}
                  <span className="hide-on-mobile">Отправить</span>
                </button>
              </div>
            </div>
          </form>
        </div>
      </section>
    </>
  );
}

function AnswerCard({
  answer,
  onOpen,
  onMail,
}: {
  answer: Answer;
  onOpen: (id: string, source?: SourceTarget) => void;
  onMail: () => void;
}) {
  // Если модель привела цитаты, показываем их; иначе — все использованные источники.
  const sources = answer.citations.length
    ? answer.citations.map((citation) => ({
        ...answer.sources.find((source) => source.id === citation.source_id)!,
        text: citation.quote,
        // Citation offsets are valid only for an unambiguous subquote of the sent fragment.
        ...citationAnchor(
          answer.sources.find((source) => source.id === citation.source_id)!,
          citation.quote,
        ),
      }))
    : answer.sources;

  return (
    <article className="copilot-turn">
      <p className="copilot-question">{answer.question}</p>
      <div className="copilot-answer">
        <span className="copilot-answer-mode">
          {ANSWER_MODES[answer.mode] || "Обзор по данным реестра"}
        </span>
        <p className="copilot-answer-text">{answer.answer}</p>
        {(answer.context_limited || answer.search_scope) && (
          <p className="section-hint">
            {answer.search_scope
              ? `Поиск по всем обработанным страницам: ${answer.search_scope.pages_searched}. `
              : ""}
            {answer.context_limited
              ? "Для ответа отобраны фрагменты. Отсутствие ответа не подтверждает отсутствие факта в оригинале."
              : ""}
          </p>
        )}
        {answer.actions.length > 0 && (
          <div className="chips">
            {answer.actions.map((action, index) => (
              <button
                key={index}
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
        )}
        {sources.length > 0 && (
          <details className="disclosure">
            <summary>Источники · {sources.length}</summary>
            {sources.map((source, index) => (
              <div key={`${source.id}-${index}`} className="copilot-source">
                <button
                  className="link-button"
                  disabled={!source.document_id}
                  onClick={() =>
                    source.document_id &&
                    onOpen(
                      source.document_id,
                      source.kind === "document" && source.page
                        ? {
                            page: source.page,
                            quote: source.text,
                            revision: source.revision,
                            start: source.start,
                            end: source.end,
                            page_text_sha256: source.page_text_sha256,
                          }
                        : undefined,
                    )
                  }
                >
                  {source.filename}
                  {source.page ? `, стр. ${source.page}` : ""}
                </button>
                <small>{SOURCE_KINDS[source.kind] || "Документ"}</small>
                <blockquote>{source.text}</blockquote>
              </div>
            ))}
          </details>
        )}
        {answer.trace.length > 0 && (
          <details className="disclosure">
            <summary>Этапы обработки</summary>
            <ol className="copilot-trace">
              {answer.trace.map((stage, index) => (
                <li key={index}>
                  <span>{stage.node.replace("copilot.", "")}</span>
                  <span>
                    {stage.status === "completed"
                      ? "готово"
                      : stage.status === "skipped"
                        ? "пропущено"
                        : "ошибка"}
                    , {Math.round(stage.duration_ms)} мс
                  </span>
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
    </article>
  );
}

/** Match Python's Unicode offsets, and let the viewer disambiguate repeated subquotes. */
function citationAnchor(source: Source, quote: string) {
  const index = source.text.indexOf(quote);
  if (
    source.start == null ||
    index < 0 ||
    source.text.indexOf(quote, index + 1) >= 0
  )
    return { start: null, end: null };
  const start = source.start + Array.from(source.text.slice(0, index)).length;
  return { start, end: start + Array.from(quote).length };
}
