import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowRight,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  FileSearch,
  Fingerprint,
  History,
  LoaderCircle,
  MessageSquare,
  Pencil,
  Quote,
  RefreshCw,
  Save,
  Scale,
  X,
} from "lucide-react";
import { documentFile, request } from "./api";
import {
  Empty,
  Loading,
  StatusBadge,
  fieldLabel,
  messageOf,
  prettyDate,
  typeLabel,
  useDialog,
} from "./ui";
import type { DocumentDetail, Field } from "./types";

type Props = {
  id: string;
  onClose: () => void;
  onChange: () => void;
  notify: (message: string, error?: boolean) => void;
  onCopilot: () => void;
};

export default function DocumentViewer({
  id,
  onClose,
  onChange,
  notify,
  onCopilot,
}: Props) {
  const [document, setDocument] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState<"fields" | "markers" | "audit">("fields");
  const [selectedField, setSelectedField] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [showText, setShowText] = useState(false);
  const [imageError, setImageError] = useState(false);
  const [fieldFilter, setFieldFilter] = useState<
    "all" | "attention" | "missing"
  >("all");
  const panel = useRef<HTMLDivElement>(null);
  useDialog(panel, onClose);

  const refresh = useCallback(async () => {
    try {
      const detail = await request<DocumentDetail>(
        `/documents/${encodeURIComponent(id)}`,
      );
      setDocument(detail);
      setError("");
    } catch (e) {
      setError(messageOf(e));
    }
  }, [id]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  useEffect(() => {
    if (document?.status !== "queued" && document?.status !== "processing")
      return;
    const interval = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(interval);
  }, [document?.status, refresh]);
  useEffect(() => setImageError(false), [page]);
  useEffect(() => {
    if (document?.document_type === "legal_act") setTab("markers");
  }, [document?.document_type]);
  useEffect(() => {
    setFieldFilter(
      Object.values(document?.result?.fields || {}).some(
        (field) => field.status === "uncertain",
      )
        ? "attention"
        : "all",
    );
  }, [document?.id]);

  async function save(reviewed = false) {
    setSaving(true);
    try {
      await request(`/documents/${encodeURIComponent(id)}`, {
        method: "PATCH",
        body: JSON.stringify({
          revision: document?.revision,
          updates: Object.fromEntries(
            Object.entries(edits).map(([key, value]) => [
              key,
              value.trim() || null,
            ]),
          ),
          reviewed,
        }),
      });
      setEdits({});
      setEditing(null);
      await refresh();
      onChange();
      notify(
        reviewed
          ? "Проверка документа сохранена"
          : "Изменения сохранены в реестре",
      );
    } catch (e) {
      notify(messageOf(e), true);
    } finally {
      setSaving(false);
    }
  }

  async function retryProcessing() {
    setRetrying(true);
    try {
      await request(`/documents/${encodeURIComponent(id)}/retry`, {
        method: "POST",
      });
      await refresh();
      onChange();
      notify("Документ поставлен в очередь на повторную обработку");
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setRetrying(false);
    }
  }

  function selectField(name: string, field: Field) {
    setSelectedField(name);
    if (field.evidence?.page) setPage(field.evidence.page);
  }

  const result = document?.result;
  const fields = Object.entries(result?.fields || {});
  const attentionCount = fields.filter(
    ([, field]) => field.status === "uncertain",
  ).length;
  const missingCount = fields.filter(
    ([, field]) => field.value === null || field.value === "",
  ).length;
  const visibleFields = fields.filter(
    ([, field]) =>
      fieldFilter === "all" ||
      (fieldFilter === "attention"
        ? field.status === "uncertain"
        : field.value === null || field.value === ""),
  );
  const currentPage = result?.pages.find((item) => item.number === page);
  const activeField = selectedField ? result?.fields[selectedField] : null;
  const xml = document?.filename.toLowerCase().endsWith(".xml");
  const text = showText || xml || imageError;
  const pageCount = document?.pages_count || result?.pages.length || 1;
  const hasEdits = Object.keys(edits).length > 0;

  return (
    <div
      className="modal-backdrop viewer-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="document-viewer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="viewer-title"
        ref={panel}
        tabIndex={-1}
      >
        <header className="viewer-header">
          <div className="viewer-title-group">
            <span className="eyebrow">Документ</span>
            <h2 id="viewer-title">
              {document?.filename || "Загрузка документа…"}
            </h2>
            <div className="viewer-meta">
              {document && (
                <>
                  <span>{typeLabel(document.document_type)}</span>
                  <span className="dot-separator">·</span>
                  <StatusBadge status={document.status} />
                  {document.reviewed && (
                    <span className="reviewed-label">
                      <CheckCheck size={14} /> Проверен сотрудником
                    </span>
                  )}
                </>
              )}
            </div>
          </div>
          <button
            className="button secondary viewer-copilot-button"
            aria-label="Разобрать с помощником"
            title="Разобрать с помощником"
            onClick={onCopilot}
            disabled={
              !result ||
              document?.status === "processing" ||
              document?.status === "queued" ||
              document?.status === "error"
            }
          >
            <MessageSquare size={16} />
            <span>Разобрать с помощником</span>
          </button>
          <button
            className="icon-button"
            aria-label="Закрыть карточку"
            onClick={onClose}
          >
            <X size={22} />
          </button>
        </header>
        {error ? (
          <div className="detail-error">
            <AlertCircle size={25} />
            <h3>{error}</h3>
            <button className="button secondary" onClick={() => void refresh()}>
              Повторить
            </button>
          </div>
        ) : !document ? (
          <Loading />
        ) : (
          <>
            <div className="viewer-content">
              <section
                className="document-source"
                aria-label="Источник документа"
              >
                <div className="source-toolbar">
                  <span>
                    <FileSearch size={16} /> Первоисточник
                  </span>
                  <div className="source-actions">
                    {!xml && (
                      <button
                        className="text-button"
                        onClick={() => setShowText(!showText)}
                      >
                        {showText ? "Показать PDF" : "Показать текст"}
                      </button>
                    )}
                    <a
                      className="icon-button"
                      href={documentFile(id)}
                      download
                      title="Скачать оригинал"
                      aria-label="Скачать оригинал"
                    >
                      <ArrowDownToLine size={17} />
                    </a>
                  </div>
                </div>
                <div className={`source-canvas ${text ? "text-canvas" : ""}`}>
                  {text ? (
                    <pre className="source-text">
                      {currentPage?.text || "Текст страницы пока не извлечён."}
                    </pre>
                  ) : (
                    <img
                      className="document-page"
                      src={`/api/documents/${encodeURIComponent(id)}/pages/${page}`}
                      alt={`Страница ${page} документа ${document.filename}`}
                      onError={() => setImageError(true)}
                    />
                  )}
                </div>
                {activeField?.evidence?.quote && (
                  <div className="source-quote">
                    <Quote size={16} />
                    <div>
                      <strong>
                        {selectedField ? fieldLabel(selectedField) : ""}
                      </strong>
                      <p>{activeField.evidence.quote}</p>
                    </div>
                  </div>
                )}
                <div className="source-pagination">
                  <span className="source-method">
                    {currentPage?.method?.includes("ocr")
                      ? "Распознано с помощью OCR"
                      : xml
                        ? "Структурированные данные XML"
                        : "Текст документа"}
                  </span>
                  <div>
                    <button
                      className="icon-button"
                      aria-label="Предыдущая страница"
                      disabled={page <= 1}
                      onClick={() => setPage((value) => value - 1)}
                    >
                      <ChevronLeft size={17} />
                    </button>
                    <span>
                      {page} <span className="muted">из</span> {pageCount}
                    </span>
                    <button
                      className="icon-button"
                      aria-label="Следующая страница"
                      disabled={page >= pageCount}
                      onClick={() => setPage((value) => value + 1)}
                    >
                      <ChevronRight size={17} />
                    </button>
                  </div>
                </div>
              </section>
              <section
                className="document-data"
                aria-label="Извлечённые данные"
              >
                <div
                  className="detail-tabs"
                  role="tablist"
                  aria-label="Раздел карточки"
                >
                  <button
                    role="tab"
                    aria-selected={tab === "fields"}
                    className={tab === "fields" ? "active" : ""}
                    onClick={() => setTab("fields")}
                  >
                    Поля <span>{fields.length}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "markers"}
                    className={tab === "markers" ? "active" : ""}
                    onClick={() => setTab("markers")}
                  >
                    Юрист <span>{result?.markers.length || 0}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "audit"}
                    className={tab === "audit" ? "active" : ""}
                    onClick={() => setTab("audit")}
                  >
                    История
                  </button>
                </div>
                <div className="detail-scroll" role="tabpanel">
                  {document.error && (
                    <div className="notice danger">
                      <AlertCircle size={18} />
                      <div>
                        <strong>Не удалось обработать документ</strong>
                        <p>{document.error}</p>
                        <button
                          className="button secondary small-button"
                          style={{ marginTop: 12 }}
                          disabled={retrying || document.status !== "error"}
                          onClick={() => void retryProcessing()}
                        >
                          <RefreshCw
                            size={14}
                            className={retrying ? "spin" : ""}
                          />
                          {retrying
                            ? "Ставим в очередь…"
                            : "Повторить обработку"}
                        </button>
                      </div>
                    </div>
                  )}
                  {tab === "fields" && (
                    <>
                      <div className="detail-section-title">
                        <h3>Извлечённые сведения</h3>
                        <p>
                          Выберите поле, чтобы увидеть подтверждение в
                          источнике.
                        </p>
                      </div>
                      {(result?.issues.length || 0) > 0 && (
                        <details className="issues-panel">
                          <summary>
                            <AlertCircle size={15} /> Замечания к документу{" "}
                            <span>{result?.issues.length}</span>
                          </summary>
                          <ul>
                            {result?.issues.map((issue, index) => (
                              <li key={`${issue.code}-${index}`}>
                                <strong>
                                  {issue.field ? `${issue.field}: ` : ""}
                                </strong>
                                {issue.message}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                      {fields.length === 0 ? (
                        <Empty
                          title={
                            document.status === "processing" ||
                            document.status === "queued"
                              ? "Документ обрабатывается"
                              : "Нет табличных полей"
                          }
                        >
                          <p>
                            {document.status === "processing" ||
                            document.status === "queued"
                              ? "Данные появятся после завершения обработки."
                              : "Для судебного акта проверьте фразы-маркеры во вкладке «Юрист»."}
                          </p>
                        </Empty>
                      ) : (
                        <div className="fields-list">
                          <div
                            className="field-filters"
                            role="group"
                            aria-label="Показать поля"
                          >
                            <button
                              aria-pressed={fieldFilter === "all"}
                              onClick={() => setFieldFilter("all")}
                            >
                              Все ({fields.length})
                            </button>
                            <button
                              aria-pressed={fieldFilter === "attention"}
                              onClick={() => setFieldFilter("attention")}
                            >
                              Спорные ({attentionCount})
                            </button>
                            <button
                              aria-pressed={fieldFilter === "missing"}
                              onClick={() => setFieldFilter("missing")}
                            >
                              Не найдены ({missingCount})
                            </button>
                          </div>
                          {visibleFields.length === 0 && (
                            <Empty
                              title={
                                fieldFilter === "attention"
                                  ? "Нет спорных значений"
                                  : "Нет пропусков"
                              }
                            >
                              <button
                                className="button small"
                                onClick={() => setFieldFilter("all")}
                              >
                                Показать все поля
                              </button>
                            </Empty>
                          )}
                          {visibleFields.map(([name, field]) => {
                            const missing =
                              field.value === null || field.value === "";
                            const dirty = Object.hasOwn(edits, name);
                            return (
                              <div
                                key={name}
                                className={`field-card ${selectedField === name ? "selected" : ""} ${missing ? "missing" : ""}`}
                              >
                                <div className="field-heading">
                                  <label
                                    htmlFor={`field-${name}`}
                                    title={`Колонка таблицы: ${name}`}
                                  >
                                    {fieldLabel(name)}
                                  </label>
                                  <button
                                    disabled={[
                                      "Файл",
                                      "FileName",
                                      "тип документа",
                                      "DocType",
                                      "DocType2",
                                    ].includes(name)}
                                    className="icon-button small"
                                    title={`Изменить: ${name}`}
                                    aria-label={`Изменить: ${name}`}
                                    onClick={() => {
                                      setEditing(
                                        editing === name ? null : name,
                                      );
                                      selectField(name, field);
                                    }}
                                  >
                                    <Pencil size={13} />
                                  </button>
                                </div>
                                {editing === name ? (
                                  <input
                                    id={`field-${name}`}
                                    className="field-input"
                                    autoFocus
                                    value={
                                      edits[name] ?? String(field.value ?? "")
                                    }
                                    onChange={(event) =>
                                      setEdits((prev) => ({
                                        ...prev,
                                        [name]: event.target.value,
                                      }))
                                    }
                                    placeholder="Введите значение или оставьте пустым"
                                  />
                                ) : (
                                  <button
                                    className="field-value"
                                    onClick={() => selectField(name, field)}
                                  >
                                    <span
                                      className={
                                        missing && !dirty ? "missing-value" : ""
                                      }
                                    >
                                      {dirty
                                        ? edits[name] || "Не заполнено"
                                        : missing
                                          ? "Не найдено в документе"
                                          : String(field.value)}
                                    </span>
                                    {field.evidence?.page && (
                                      <span className="page-ref">
                                        стр. {field.evidence.page}
                                        <ChevronRight size={12} />
                                      </span>
                                    )}
                                  </button>
                                )}
                                <div className="field-caption">
                                  {dirty ? (
                                    <span className="edited-indicator">
                                      Есть несохранённые изменения
                                    </span>
                                  ) : missing ? (
                                    <>
                                      <span className="confidence-dot low" /> Не
                                      найдено
                                    </>
                                  ) : (
                                    <>
                                      <span
                                        className={`confidence-dot ${field.status === "uncertain" ? "low" : ""}`}
                                      />
                                      {field.status === "corrected" ||
                                      field.status === "manual"
                                        ? "Уточнено сотрудником"
                                        : field.status === "uncertain"
                                          ? "Проверьте источник"
                                          : field.evidence?.method?.includes(
                                                "verified_rule",
                                              )
                                            ? "Проверено автоматически"
                                            : "Из источника"}
                                      {field.evidence?.method && (
                                        <span className="method-label">
                                          {[
                                            "regex",
                                            "rule",
                                            "text+rule",
                                          ].includes(field.evidence.method)
                                            ? "по тексту"
                                            : field.evidence.method === "xml"
                                              ? "XML"
                                              : field.evidence.method.includes(
                                                    "ocr",
                                                  )
                                                ? "OCR"
                                                : "По источнику"}
                                        </span>
                                      )}
                                    </>
                                  )}
                                </div>
                                {selectedField === name &&
                                  field.evidence?.quote && (
                                    <p className="field-evidence">
                                      <Quote size={12} />
                                      {field.evidence.quote}
                                    </p>
                                  )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </>
                  )}
                  {tab === "markers" && (
                    <>
                      <div className="detail-section-title">
                        <h3>Основания для юридической работы</h3>
                        <p>
                          Совпадения с перечнем фраз из материалов кейса. Юрист
                          принимает итоговое решение.
                        </p>
                      </div>
                      {result?.markers.length ? (
                        <div className="markers-list">
                          {result.markers.map((marker, index) => (
                            <button
                              className="marker-card"
                              key={`${marker.marker_id}-${index}`}
                              onClick={() => {
                                if (marker.page) setPage(marker.page);
                                setSelectedField(null);
                              }}
                            >
                              <span className="marker-heading">
                                <Scale size={17} />
                                <span>Маркер {marker.marker_id}</span>
                                {marker.page && (
                                  <span className="page-ref">
                                    стр. {marker.page}
                                  </span>
                                )}
                              </span>
                              <h4>{marker.phrase}</h4>
                              <blockquote>{marker.quote}</blockquote>
                              {marker.context === "operative" && (
                                <p>Совпадение в резолютивной части</p>
                              )}
                              <span className="marker-confidence">
                                Совпадение маркера
                              </span>
                            </button>
                          ))}
                        </div>
                      ) : (
                        <Empty icon={Scale} title="Фразы-маркеры не обнаружены">
                          <p>
                            В распознанном тексте нет совпадений с перечнем для
                            автоматического направления юристу.
                          </p>
                        </Empty>
                      )}
                    </>
                  )}
                  {tab === "audit" && (
                    <>
                      <div className="detail-section-title">
                        <h3>История обработки</h3>
                        <p>События и изменения этого документа.</p>
                      </div>
                      <div className="audit-list">
                        {document.audit.map((entry, index) => (
                          <div className="audit-entry" key={index}>
                            <History size={15} />
                            <div>
                              <strong>
                                {(
                                  {
                                    review: "Проверено сотрудником",
                                    edit: "Исправлены значения полей",
                                    processed: "Обработка завершена",
                                  } as Record<string, string>
                                )[entry.action || ""] ||
                                  String(
                                    entry.action || entry.event || "Обновление",
                                  )}
                              </strong>
                              <time>
                                {prettyDate(
                                  entry.created_at || entry.timestamp,
                                )}
                              </time>
                              <AuditChanges
                                payload={
                                  entry.payload ?? entry.detail ?? entry.details
                                }
                                confirmed={entry.action === "review"}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                      <div className="document-fingerprint">
                        <Fingerprint size={17} />
                        <div>
                          <strong>SHA-256 оригинала</strong>
                          <code>{document.sha256}</code>
                        </div>
                      </div>
                      {result?.engine && (
                        <p className="engine-label">Движок: {result.engine}</p>
                      )}
                    </>
                  )}
                </div>
                <footer className="detail-footer">
                  <div>
                    {hasEdits ? (
                      <span className="unsaved-label">
                        Несохранённые изменения
                      </span>
                    ) : (
                      <span className="muted"></span>
                    )}
                  </div>
                  <div>
                    <button
                      className="button secondary"
                      disabled={!hasEdits || saving}
                      onClick={() => void save(false)}
                    >
                      {saving ? (
                        <LoaderCircle size={16} className="spin" />
                      ) : (
                        <Save size={16} />
                      )}
                      Сохранить
                    </button>
                    <button
                      className="button primary"
                      disabled={
                        saving ||
                        !result ||
                        document.status === "processing" ||
                        document.status === "queued"
                      }
                      onClick={() => void save(true)}
                    >
                      <CheckCheck size={16} />
                      Проверено
                    </button>
                  </div>
                </footer>
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function auditValue(value: unknown) {
  if (value === null || value === undefined || value === "")
    return "Не найдено";
  return typeof value === "object" ? "Значение недоступно" : String(value);
}

function AuditChanges({
  payload,
  confirmed,
}: {
  payload: unknown;
  confirmed: boolean;
}) {
  const changes = isRecord(payload)
    ? Object.entries(payload).filter(
        ([, change]) =>
          isRecord(change) && "before" in change && "after" in change,
      )
    : [];

  if (!changes.length) {
    return confirmed ? (
      <p className="audit-no-changes">
        Значения полей подтверждены без изменений.
      </p>
    ) : null;
  }

  return (
    <dl className="audit-changes">
      {changes.map(([column, value]) => {
        const change = value as Record<string, unknown>;
        const before = isRecord(change.before)
          ? change.before
          : { value: change.before };
        const evidence = isRecord(before.evidence) ? before.evidence : null;
        const quote =
          typeof evidence?.quote === "string" && evidence.method !== "human"
            ? evidence.quote
            : "";

        return (
          <div key={column}>
            <dt>{fieldLabel(column)}</dt>
            <dd>
              <div className="audit-values">
                <span className="audit-before">
                  <span className="audit-value-label">Было</span>
                  {auditValue(before.value)}
                </span>
                <ArrowRight size={13} aria-label="Изменено на" />
                <span className="audit-after">
                  <span className="audit-value-label">Стало</span>
                  {auditValue(change.after)}
                </span>
              </div>
              {quote && (
                <blockquote className="audit-source">
                  <Quote size={12} />
                  <span>{quote}</span>
                </blockquote>
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
