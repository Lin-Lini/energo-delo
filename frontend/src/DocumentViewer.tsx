import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowRight,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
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
  ClipboardList,
} from "lucide-react";
import { documentFile, request } from "./api";
import {
  Empty,
  Loading,
  StatusBadge,
  fieldLabel,
  isXml,
  messageOf,
  prettyDate,
  shortFilename,
  typeLabel,
  useDialog,
} from "./ui";
import type { DocumentDetail, Field, SourceTarget } from "./types";
import SourcePreview from "./SourcePreview";
import DocumentSearch from "./DocumentSearch";
import ReviewChecklist, { BackToReview } from "./ReviewChecklist";
import { buildReviewPlan, type ReviewStep } from "./reviewPlan";
import UnsavedChangesDialog from "./UnsavedChangesDialog";
import { fieldSource } from "./documentSources";
import ParticipantsPanel from "./ParticipantsPanel";

type Tab = "fields" | "participants" | "markers" | "search" | "audit";
type FieldFilter = "all" | "attention" | "missing" | "review";

/** Служебные колонки, которые сотрудник не редактирует. */
const READONLY_FIELDS = [
  "Файл",
  "FileName",
  "тип документа",
  "DocType",
  "DocType2",
];

const AUDIT_ACTIONS: Record<string, string> = {
  review: "Проверено сотрудником",
  edit: "Исправлены значения полей",
  processed: "Обработка завершена",
  task_bulk_applied: "Пакетное изменение поручения",
  participant_selected: "Выбран должник для реестра",
};

const isMissing = (field: Field) => field.value === null || field.value === "";

type Props = {
  id: string;
  source?: SourceTarget | null;
  onClose: () => void;
  onChange: () => void;
  notify: (message: string, error?: boolean) => void;
  onCopilot: () => void;
  onLegal?: () => void;
};

export default function DocumentViewer({
  id,
  source,
  onClose,
  onChange,
  notify,
  onCopilot,
  onLegal,
}: Props) {
  const [document, setDocument] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState("");
  const [page, setPage] = useState(source?.page || 1);
  const [anchor, setAnchor] = useState<SourceTarget | null>(source || null);
  const [tab, setTab] = useState<Tab>("fields");
  // На телефоне документ и данные показываются по очереди.
  const [mobilePane, setMobilePane] = useState<"source" | "data">(
    source ? "source" : "data",
  );
  const [selectedField, setSelectedField] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [showText, setShowText] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [imageError, setImageError] = useState(false);
  const [fieldFilter, setFieldFilter] = useState<FieldFilter>("all");
  const [reviewStepId, setReviewStepId] = useState<string | null>(null);
  const [confirmClose, setConfirmClose] = useState(false);
  const [participantDraft, setParticipantDraft] = useState(false);
  const [participantBusy, setParticipantBusy] = useState(false);
  const pendingNavigation = useRef<() => void>(() => {});
  function navigateSafely(action: () => void) {
    if (saving || participantBusy || confirmClose) return;
    if (Object.keys(edits).length || participantDraft) {
      pendingNavigation.current = action;
      setConfirmClose(true);
    } else action();
  }
  const closeAction = useRef<() => void>(() => {});
  closeAction.current = () => navigateSafely(onClose);
  const closeSafely = useCallback(() => closeAction.current(), []);
  const panel = useRef<HTMLDivElement>(null);
  useDialog(panel, closeSafely);

  useEffect(() => {
    if (!Object.keys(edits).length && !participantDraft) return;
    const preventLoss = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", preventLoss);
    return () => window.removeEventListener("beforeunload", preventLoss);
  }, [edits, participantDraft]);

  function switchTab(next: Tab) {
    if (participantDraft) navigateSafely(() => setTab(next));
    else if (!participantBusy) setTab(next);
  }

  const refresh = useCallback(async () => {
    try {
      setDocument(
        await request<DocumentDetail>(`/documents/${encodeURIComponent(id)}`),
      );
      setError("");
    } catch (e) {
      setError(messageOf(e));
    }
  }, [id]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Пока документ в очереди или обрабатывается, опрашиваем его состояние.
  useEffect(() => {
    if (document?.status !== "queued" && document?.status !== "processing")
      return;
    const interval = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(interval);
  }, [document?.status, refresh]);

  useEffect(() => setImageError(false), [page]);

  useEffect(() => {
    setAnchor(source || null);
    if (source) {
      setPage(source.page);
      setMobilePane("source");
    }
  }, [source]);

  useEffect(() => {
    if (document?.document_type === "legal_act") setTab("markers");
  }, [document?.document_type]);

  // Если есть спорные поля, сразу показываем их.
  useEffect(() => {
    const fields = Object.values(document?.result?.fields || {});
    setFieldFilter(
      fields.some((field) => field.status === "uncertain")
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
      setAnchor(null);
      setSelectedField(null);
      await refresh();
      onChange();
      notify(
        reviewed ? "Документ отмечен как проверенный" : "Изменения сохранены",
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
    } catch (e) {
      notify(messageOf(e), true);
    } finally {
      setRetrying(false);
    }
  }

  function selectField(name: string, field: Field) {
    setSelectedField(name);
    const target = fieldSource(
      field,
      document?.result?.pages || [],
      document?.revision || 0,
    );
    if (target) {
      setPage(target.page);
      setAnchor(target);
    } else setAnchor(null);
  }

  function showSource(target: SourceTarget) {
    setPage(target.page);
    setAnchor(target);
    setMobilePane("source");
  }

  const result = document?.result;
  const reviewSteps = buildReviewPlan(result || null);
  const reviewStep = reviewSteps.find((step) => step.id === reviewStepId);
  function selectReviewStep(step: ReviewStep | null) {
    setReviewStepId(step?.id || null);
    setFieldFilter(step ? "review" : "all");
    setEditing(null);
    if (step) {
      const key =
        step.fields.find(
          (key) =>
            result?.fields[key] &&
            fieldSource(
              result.fields[key],
              result.pages,
              document?.revision || 0,
            )?.quote,
        ) || step.fields[0];
      if (key && result?.fields[key]) selectField(key, result.fields[key]);
      else {
        setSelectedField(null);
        setAnchor(null);
      }
    }
  }
  function filterFields(filter: FieldFilter) {
    setReviewStepId(null);
    setFieldFilter(filter);
  }
  const fields = Object.entries(result?.fields || {});
  const attentionCount = fields.filter(
    ([, field]) => field.status === "uncertain",
  ).length;
  const missingCount = fields.filter(([, field]) => isMissing(field)).length;
  const visibleFields = fields.filter(([name, field]) =>
    fieldFilter === "review" && reviewStep
      ? reviewStep.fields.includes(name)
      : fieldFilter === "attention"
        ? field.status === "uncertain"
        : fieldFilter === "missing"
          ? isMissing(field)
          : true,
  );
  const currentPage = result?.pages.find((item) => item.number === page);
  const activeField = selectedField ? result?.fields[selectedField] : null;
  const xml = document ? isXml(document.filename) : false;
  const showAsText = showText || xml || imageError;
  const pageCount = document?.pages_count || result?.pages.length || 1;
  const hasEdits = Object.keys(edits).length > 0;
  const inProgress =
    document?.status === "processing" || document?.status === "queued";

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closeSafely();
      }}
    >
      <div
        className="viewer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="viewer-title"
        ref={panel}
        tabIndex={-1}
      >
        <header className="viewer-header">
          <div className="viewer-title">
            <h2 id="viewer-title" title={document?.filename}>
              {document ? shortFilename(document.filename) : "Загрузка…"}
            </h2>
            {document && (
              <div className="viewer-meta">
                <span>{typeLabel(document.document_type)}</span>
                <StatusBadge status={document.status} />
                {document.reviewed && (
                  <span className="badge badge-ready">
                    <CheckCheck size={12} /> Проверен
                  </span>
                )}
              </div>
            )}
          </div>
          <div className="viewer-actions">
            {onLegal && (
              <button
                className="button secondary"
                onClick={() => navigateSafely(onLegal)}
                aria-label="Поручение юристу"
                title="Открыть поручение юристу"
                disabled={!result || inProgress || document?.status === "error"}
              >
                <ClipboardList size={16} />
                <span className="hide-on-mobile">Поручение юристу</span>
                <span className="viewer-action-short" aria-hidden="true">
                  Поручение
                </span>
              </button>
            )}
            <button
              className="button secondary"
              onClick={() => navigateSafely(onCopilot)}
              aria-label="Спросить помощника"
              disabled={!result || inProgress || document?.status === "error"}
              title="Задать вопрос по документу"
            >
              <MessageSquare size={16} />
              <span className="hide-on-mobile">Спросить помощника</span>
              <span className="viewer-action-short" aria-hidden="true">
                Помощник
              </span>
            </button>
            <button
              className="icon-button"
              aria-label="Закрыть карточку"
              onClick={closeSafely}
            >
              <X size={20} />
            </button>
          </div>
        </header>

        {error ? (
          <div className="viewer-error">
            <Empty icon={AlertCircle} title="Не удалось открыть документ">
              <p>{error}</p>
              <button
                className="button secondary"
                onClick={() => void refresh()}
              >
                Повторить
              </button>
            </Empty>
          </div>
        ) : !document ? (
          <Loading />
        ) : (
          <>
            <div className="segmented viewer-switch" role="tablist">
              <button
                role="tab"
                aria-selected={mobilePane === "data"}
                onClick={() => setMobilePane("data")}
              >
                Данные
              </button>
              <button
                role="tab"
                aria-selected={mobilePane === "source"}
                onClick={() => setMobilePane("source")}
              >
                Документ
              </button>
            </div>

            <div className={`viewer-body show-${mobilePane}`}>
              <section
                className="viewer-source"
                aria-label="Оригинал документа"
              >
                <div className="source-toolbar">
                  <span className="source-method">
                    {xml
                      ? "Данные XML"
                      : currentPage?.method?.includes("ocr")
                        ? "Распознано OCR"
                        : "Текстовый слой PDF"}
                  </span>
                  <div className="source-actions">
                    {!xml && !showAsText && (
                      <select
                        className="source-zoom"
                        aria-label="Масштаб оригинала"
                        value={zoom}
                        onChange={(event) =>
                          setZoom(Number(event.target.value))
                        }
                      >
                        <option value={1}>По ширине</option>
                        <option value={1.25}>125%</option>
                        <option value={1.5}>150%</option>
                        <option value={2}>200%</option>
                      </select>
                    )}
                    {!xml && (
                      <button
                        className="button ghost small"
                        onClick={() => setShowText(!showText)}
                      >
                        {showText ? "Показать скан" : "Показать текст"}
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

                <SourcePreview
                  id={id}
                  filename={document.filename}
                  revision={document.revision}
                  page={page}
                  text={currentPage?.text || ""}
                  asText={showAsText}
                  anchor={anchor}
                  zoom={zoom}
                  onImageError={() => setImageError(true)}
                  onShowText={() => setShowText(true)}
                />

                {activeField?.evidence?.quote && selectedField && (
                  <div className="source-quote">
                    <Quote size={15} />
                    <div>
                      <strong>{fieldLabel(selectedField)}</strong>
                      <p>{activeField.evidence.quote}</p>
                    </div>
                  </div>
                )}

                <div className="source-pages">
                  <button
                    className="icon-button bordered"
                    aria-label="Предыдущая страница"
                    disabled={page <= 1}
                    onClick={() => setPage((value) => value - 1)}
                  >
                    <ChevronLeft size={17} />
                  </button>
                  <span>
                    Стр. {page} из {pageCount}
                  </span>
                  <button
                    className="icon-button bordered"
                    aria-label="Следующая страница"
                    disabled={page >= pageCount}
                    onClick={() => setPage((value) => value + 1)}
                  >
                    <ChevronRight size={17} />
                  </button>
                </div>
              </section>

              <section className="viewer-data" aria-label="Извлечённые данные">
                <div className="viewer-tabs" role="tablist" aria-label="Раздел">
                  <button
                    role="tab"
                    aria-selected={tab === "fields"}
                    onClick={() => switchTab("fields")}
                  >
                    Поля{" "}
                    <span className="segmented-count">{fields.length}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "participants"}
                    onClick={() => switchTab("participants")}
                  >
                    Участники
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "markers"}
                    onClick={() => switchTab("markers")}
                  >
                    Юристу{" "}
                    <span className="segmented-count">
                      {result?.markers.length || 0}
                    </span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "search"}
                    onClick={() => switchTab("search")}
                  >
                    Поиск
                  </button>
                  <button
                    role="tab"
                    aria-selected={tab === "audit"}
                    onClick={() => switchTab("audit")}
                  >
                    История
                  </button>
                </div>

                <div className="viewer-scroll" role="tabpanel">
                  {document.error && (
                    <div className="notice notice-danger">
                      <AlertCircle size={18} />
                      <div>
                        <strong>Не удалось обработать документ</strong>
                        <p>{document.error}</p>
                      </div>
                      <button
                        className="button secondary small"
                        disabled={retrying || document.status !== "error"}
                        onClick={() => void retryProcessing()}
                      >
                        <RefreshCw
                          size={14}
                          className={retrying ? "spin" : ""}
                        />
                        {retrying ? "Ставим в очередь…" : "Повторить"}
                      </button>
                    </div>
                  )}

                  {tab === "fields" &&
                    (fields.length === 0 ? (
                      <Empty
                        title={
                          inProgress
                            ? "Документ обрабатывается"
                            : "Нет полей таблицы"
                        }
                      >
                        <p>
                          {inProgress
                            ? "Данные появятся после завершения обработки."
                            : "Для судебного акта смотрите вкладку «Юристу»."}
                        </p>
                      </Empty>
                    ) : (
                      <>
                        <ReviewChecklist
                          steps={reviewSteps}
                          activeId={reviewStepId}
                          hasSource={
                            !!reviewStep?.fields.some(
                              (key) =>
                                result?.fields[key] &&
                                fieldSource(
                                  result.fields[key],
                                  result.pages,
                                  document.revision,
                                )?.quote,
                            )
                          }
                          reviewed={document.reviewed}
                          onSelect={selectReviewStep}
                          onSearch={() => setTab("search")}
                          onParticipants={() => switchTab("participants")}
                        />
                        {(result?.issues.length || 0) > 0 && (
                          <details className="issues">
                            <summary>
                              <AlertCircle size={15} />
                              Замечания
                              <span className="segmented-count">
                                {result?.issues.length}
                              </span>
                            </summary>
                            <ul>
                              {result?.issues.map((issue, index) => (
                                <li key={`${issue.code}-${index}`}>
                                  {issue.field && (
                                    <strong>{fieldLabel(issue.field)}: </strong>
                                  )}
                                  {issue.message}
                                </li>
                              ))}
                            </ul>
                          </details>
                        )}

                        <div
                          className="chips"
                          role="group"
                          aria-label="Показать поля"
                        >
                          <button
                            aria-pressed={fieldFilter === "all"}
                            onClick={() => filterFields("all")}
                          >
                            Все · {fields.length}
                          </button>
                          <button
                            aria-pressed={fieldFilter === "attention"}
                            onClick={() => filterFields("attention")}
                          >
                            Спорные · {attentionCount}
                          </button>
                          <button
                            aria-pressed={fieldFilter === "missing"}
                            onClick={() => filterFields("missing")}
                          >
                            Не найдены · {missingCount}
                          </button>
                          {reviewStep && (
                            <button
                              aria-pressed={fieldFilter === "review"}
                              onClick={() => setFieldFilter("review")}
                            >
                              Пункт сверки · {reviewStep.fields.length}
                            </button>
                          )}
                        </div>

                        {visibleFields.length === 0 ? (
                          <Empty
                            title={
                              fieldFilter === "review" && reviewStep
                                ? "Нет привязанных полей"
                                : fieldFilter === "attention"
                                  ? "Спорных значений нет"
                                  : "Пропусков нет"
                            }
                          >
                            <button
                              className="button secondary small"
                              onClick={() => filterFields("all")}
                            >
                              Показать все поля
                            </button>
                          </Empty>
                        ) : (
                          <div className="field-list">
                            {visibleFields.map(([name, field]) => (
                              <FieldCard
                                key={name}
                                name={name}
                                field={field}
                                source={fieldSource(
                                  field,
                                  result?.pages || [],
                                  document.revision,
                                )}
                                xml={xml}
                                selected={selectedField === name}
                                editing={editing === name}
                                draft={edits[name]}
                                onSelect={() => selectField(name, field)}
                                onToggleEdit={() => {
                                  setEditing(editing === name ? null : name);
                                  selectField(name, field);
                                }}
                                onDraftChange={(value) =>
                                  setEdits((previous) => ({
                                    ...previous,
                                    [name]: value,
                                  }))
                                }
                                onShowSource={() => {
                                  selectField(name, field);
                                  setMobilePane("source");
                                }}
                              />
                            ))}
                          </div>
                        )}
                      </>
                    ))}

                  {tab === "markers" &&
                    (result?.markers.length ? (
                      <>
                        <p className="section-hint">
                          Фразы из перечня маркеров, найденные в тексте. Решение
                          принимает юрист.
                        </p>
                        <div className="marker-list">
                          {result.markers.map((marker, index) => (
                            <button
                              className="marker-card"
                              key={`${marker.marker_id}-${index}`}
                              onClick={() => {
                                setSelectedField(null);
                                if (marker.page)
                                  showSource({
                                    page: marker.page,
                                    quote: marker.quote,
                                    revision: document.revision,
                                  });
                              }}
                            >
                              <span className="marker-heading">
                                <Scale size={15} />
                                Маркер {marker.marker_id}
                                {marker.page && (
                                  <span className="page-ref">
                                    стр. {marker.page}
                                  </span>
                                )}
                              </span>
                              <strong>{marker.phrase}</strong>
                              <blockquote>{marker.quote}</blockquote>
                              {marker.context === "operative" && (
                                <span className="marker-note">
                                  В резолютивной части
                                </span>
                              )}
                            </button>
                          ))}
                        </div>
                      </>
                    ) : (
                      <Empty icon={Scale} title="Фразы-маркеры не найдены">
                        <p>Документ не нужно направлять юристу.</p>
                      </Empty>
                    ))}

                  {tab === "search" && result && (
                    <>
                      {reviewStep && (
                        <BackToReview onClick={() => setTab("fields")} />
                      )}
                      <DocumentSearch
                        id={id}
                        revision={document.revision}
                        onSelect={(target) => {
                          setSelectedField(null);
                          showSource(target);
                        }}
                      />
                    </>
                  )}

                  {tab === "participants" && result && (
                    <ParticipantsPanel
                      id={id}
                      revision={document.revision}
                      hasFieldEdits={hasEdits}
                      onSource={(target) => {
                        setSelectedField(null);
                        showSource(target);
                      }}
                      onSaved={async () => {
                        setAnchor(null);
                        setSelectedField(null);
                        setMobilePane("data");
                        await refresh();
                        onChange();
                        notify(
                          "Должник для реестра выбран. Проверьте обновлённые реквизиты.",
                        );
                      }}
                      onDirty={setParticipantDraft}
                      onBusy={setParticipantBusy}
                      onRefresh={refresh}
                    />
                  )}

                  {tab === "audit" && (
                    <>
                      <ol className="audit-list">
                        {document.audit.map((entry, index) => (
                          <li className="audit-entry" key={index}>
                            <History size={15} />
                            <div>
                              <strong>
                                {AUDIT_ACTIONS[entry.action || ""] ||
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
                          </li>
                        ))}
                      </ol>
                      <div className="fingerprint">
                        <Fingerprint size={17} />
                        <div>
                          <strong>SHA-256 оригинала</strong>
                          <code>{document.sha256}</code>
                        </div>
                      </div>
                      {result?.engine && (
                        <p className="section-hint">
                          Обработчик: {result.engine}
                        </p>
                      )}
                    </>
                  )}
                </div>

                <footer className="viewer-footer">
                  {hasEdits && (
                    <span className="unsaved">
                      Есть несохранённые изменения
                    </span>
                  )}
                  <button
                    className="button secondary"
                    disabled={
                      !hasEdits || saving || participantBusy || participantDraft
                    }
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
                      inProgress ||
                      participantBusy ||
                      participantDraft
                    }
                    onClick={() => void save(true)}
                  >
                    <CheckCheck size={16} />
                    Проверено
                  </button>
                </footer>
              </section>
            </div>
          </>
        )}
      </div>
      {confirmClose && (
        <UnsavedChangesDialog
          onCancel={() => setConfirmClose(false)}
          onDiscard={() => pendingNavigation.current()}
        />
      )}
    </div>
  );
}

function fieldStatusText(field: Field) {
  if (field.status === "corrected" || field.status === "manual")
    return "Уточнено сотрудником";
  if (field.status === "uncertain") return "Проверьте по источнику";
  if (field.evidence?.method?.includes("verified_rule"))
    return "Проверено автоматически";
  return "Найдено в документе";
}

function methodText(method: string) {
  if (["regex", "rule", "text+rule"].includes(method)) return "текст";
  if (method === "xml") return "XML";
  if (method.includes("ocr")) return "OCR";
  return "источник";
}

function FieldCard({
  name,
  field,
  source,
  xml,
  selected,
  editing,
  draft,
  onSelect,
  onToggleEdit,
  onDraftChange,
  onShowSource,
}: {
  name: string;
  field: Field;
  source: SourceTarget | null;
  xml: boolean;
  selected: boolean;
  editing: boolean;
  draft?: string;
  onSelect: () => void;
  onToggleEdit: () => void;
  onDraftChange: (value: string) => void;
  onShowSource: () => void;
}) {
  const missing = isMissing(field);
  const dirty = draft !== undefined;
  const tone = dirty
    ? "edited"
    : missing
      ? "missing"
      : field.status === "uncertain"
        ? "uncertain"
        : "ok";

  return (
    <div className={`field-card tone-${tone} ${selected ? "selected" : ""}`}>
      <div className="field-card-head">
        <label htmlFor={`field-${name}`} title={`Колонка таблицы: ${name}`}>
          {fieldLabel(name)}
        </label>
        <button
          disabled={READONLY_FIELDS.includes(name)}
          className="icon-button small"
          title={`Изменить: ${name}`}
          aria-label={`Изменить: ${name}`}
          onClick={onToggleEdit}
        >
          <Pencil size={13} />
        </button>
      </div>

      {editing ? (
        <input
          id={`field-${name}`}
          className="input"
          autoFocus
          value={draft ?? String(field.value ?? "")}
          onChange={(event) => onDraftChange(event.target.value)}
          placeholder="Значение или пусто"
        />
      ) : (
        <button className="field-value" onClick={onSelect}>
          {dirty
            ? draft || "Не заполнено"
            : missing
              ? "Не найдено в документе"
              : String(field.value)}
        </button>
      )}

      <div className="field-card-foot">
        <span className="field-status">
          <i className="status-dot" aria-hidden="true" />
          {dirty
            ? "Не сохранено"
            : missing
              ? "Нет значения"
              : fieldStatusText(field)}
          {!dirty && !missing && field.evidence?.method && (
            <span className="field-method">
              {methodText(field.evidence.method)}
            </span>
          )}
        </span>
        {source && (
          <button
            className="page-ref"
            onClick={onShowSource}
            title={field.evidence?.locator || "Показать в оригинале"}
            aria-label={`Показать источник: ${fieldLabel(name)}, ${xml ? "XML" : `страница ${source.page}`}`}
          >
            {xml ? "XML" : `стр. ${source.page}`}
            <ChevronRight size={12} />
          </button>
        )}
      </div>

      {selected && field.evidence?.quote && (
        <p className="field-quote">
          <Quote size={12} />
          {field.evidence.quote}
        </p>
      )}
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
      <p className="audit-note">Значения подтверждены без изменений.</p>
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
              <span className="audit-before">{auditValue(before.value)}</span>
              <ArrowRight size={13} aria-label="изменено на" />
              <span className="audit-after">{auditValue(change.after)}</span>
              {quote && <blockquote>{quote}</blockquote>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
