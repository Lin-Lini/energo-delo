import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Plus, RefreshCw, ExternalLink } from "lucide-react";
import { request } from "./api";
import {
  Empty,
  Loading,
  PageHeader,
  messageOf,
  shortFilename,
  typeLabel,
  useDebouncedValue,
} from "./ui";
import { legalDate } from "./legalDates";
import LegalTaskEditor from "./LegalTaskEditor";
import Pagination from "./Pagination";
import type { WorkspaceOptions } from "./legalTypes";
import {
  ActionForm,
  LinkDocumentForm,
  MatterForm,
  ProceedingForm,
} from "./RecoveryForms";
import {
  documentChoice,
  ACTION_STATUSES,
  MATTER_ROLES,
  MATTER_STATUSES,
  type DocumentChoice,
  type MatterDetail,
  type MatterPage,
} from "./recoveryTypes";

type Editor = {
  kind: "create" | "matter" | "proceeding" | "action" | "document" | "task";
  id?: string;
  key: number;
};
type Props = {
  initialDocumentId?: string | null;
  initialMatterId?: string | null;
  lastUpdate: number;
  onSelectMatter: (id: string | null) => void;
  onBack: () => void;
  onOpen: (id: string) => void;
  notify: (text: string, error?: boolean) => void;
  guard: (action: () => void) => void;
  onDirtyChange: (dirty: boolean) => void;
};
const AUDIT: Record<string, string> = {
  created: "Взыскание создано",
  updated: "Реквизиты изменены",
  proceeding_saved: "Дело или ИП сохранено",
  document_linked: "Документ привязан",
  document_unlinked: "Связь документа снята",
  action_saved: "Следующее действие сохранено",
};
const finished = (status: string) =>
  ["completed", "cancelled"].includes(status);

export default function RecoveryWorkspace(props: Props) {
  const [selectedId, setSelectedId] = useState(props.initialMatterId || null);
  const [data, setData] = useState<MatterPage | null>(null);
  const [detail, setDetail] = useState<MatterDetail | null>(null);
  const [options, setOptions] = useState<WorkspaceOptions | null>(null);
  const [seed, setSeed] = useState<DocumentChoice | null>(null);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [onlyDocument, setOnlyDocument] = useState(!!props.initialDocumentId);
  const [page, setPage] = useState(1);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState("");
  const [setupError, setSetupError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [editor, setEditor] = useState<Editor | null>(null);
  const serial = useRef(0);
  const editorRef = useRef<HTMLDivElement>(null);
  const q = useDebouncedValue(query);
  const onDirty = useCallback(
    (value: boolean) => props.onDirtyChange(value),
    [props.onDirtyChange],
  );
  useEffect(() => () => props.onDirtyChange(false), [props.onDirtyChange]);
  useEffect(() => {
    if (editor) {
      editorRef.current?.focus();
      editorRef.current?.scrollIntoView?.({ block: "start" });
    }
  }, [editor?.key]);
  useEffect(() => {
    let active = true;
    Promise.all([
      request<WorkspaceOptions>("/legal-workspace/options"),
      props.initialDocumentId
        ? request<DocumentChoice>(
            `/documents/${encodeURIComponent(props.initialDocumentId)}`,
          )
        : Promise.resolve(null),
    ])
      .then(([opts, doc]) => {
        if (active) {
          setOptions(opts);
          setSeed(doc ? documentChoice(doc) : null);
          setSetupError("");
        }
      })
      .catch((e) => active && setSetupError(messageOf(e)));
    return () => {
      active = false;
    };
  }, [props.initialDocumentId, props.lastUpdate, version]);
  useEffect(() => {
    const abort = new AbortController();
    setLoading(true);
    if (!selectedId) setData(null);
    setError("");
    const path = selectedId
      ? `/recoveries/${selectedId}`
      : `/recoveries?${new URLSearchParams({ query: q, status, page: String(page), page_size: "20", ...(onlyDocument && props.initialDocumentId ? { document_id: props.initialDocumentId } : {}) })}`;
    request<MatterDetail | MatterPage>(path, { signal: abort.signal })
      .then((result) => {
        if (!abort.signal.aborted) {
          if (selectedId) setDetail(result as MatterDetail);
          else setData(result as MatterPage);
        }
      })
      .catch((e) => !abort.signal.aborted && setError(messageOf(e)))
      .finally(() => !abort.signal.aborted && setLoading(false));
    return () => abort.abort();
  }, [
    selectedId,
    q,
    status,
    page,
    onlyDocument,
    props.initialDocumentId,
    props.lastUpdate,
    version,
  ]);

  function select(id: string | null) {
    props.guard(() => {
      setEditor(null);
      setSelectedId(id);
      props.onSelectMatter(id);
      window.scrollTo(0, 0);
    });
  }
  function edit(kind: Editor["kind"], id?: string) {
    props.guard(() => {
      setEditor({ kind, id, key: ++serial.current });
    });
  }
  function closeEditor() {
    props.guard(() => setEditor(null));
  }
  function saved(id?: string) {
    setEditor(null);
    if (id && editor?.kind === "create") {
      setSelectedId(id);
      props.onSelectMatter(id);
    }
    setVersion((v) => v + 1);
    props.notify("Изменения сохранены");
  }
  async function unlink(docId: string) {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      await request(`/recoveries/${detail.id}/documents/${docId}`, {
        method: "DELETE",
        body: JSON.stringify({ revision: detail.revision }),
      });
      setVersion((v) => v + 1);
      props.notify("Связь снята. Документ и поручение сохранены.");
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  const matter = detail?.id === selectedId ? detail : null;
  const canEdit =
    !!options && (options.role !== "lawyer" || matter?.owner === options.actor);
  const blocked = busy || loading || !!error;
  const formProps = options
    ? {
        options,
        onSaved: saved,
        onCancel: closeEditor,
        onDirty,
        onOpen: props.onOpen,
      }
    : null;
  const openAction = (id: string) => edit("action", id);
  const openTask = (docId: string) => edit("task", docId);

  if (editor?.kind === "create" && formProps)
    return (
      <div className="workboard recovery-workspace">
        <button className="journey-back" onClick={closeEditor}>
          <ArrowLeft size={16} />К списку взысканий
        </button>
        <PageHeader
          title="Новое взыскание"
          description="Укажите компанию и её роль; принадлежность документа подтвердите отдельно"
        />
        <div ref={editorRef} tabIndex={-1} className="matter-edit-region">
          <MatterForm key={editor.key} {...formProps} seed={seed} />
        </div>
      </div>
    );

  return (
    <div className="workboard recovery-workspace">
      <button
        className="journey-back"
        onClick={selectedId ? () => select(null) : props.onBack}
      >
        <ArrowLeft size={16} />
        {selectedId ? "К списку взысканий" : "К поручениям"}
      </button>
      <PageHeader
        title={selectedId ? matter?.title || "Карточка взыскания" : "Взыскания"}
        section={{ index: "01", label: "Юридическая служба" }}
        description={
          selectedId
            ? "Общий контекст дел, производств, документов и работы"
            : "Несколько дел и ИП — в одной карточке, с подтверждёнными связями"
        }
        actions={
          <>
            {!selectedId && options && (
              <button className="button primary" onClick={() => edit("create")}>
                <Plus size={16} />
                Создать взыскание
              </button>
            )}
            {selectedId && canEdit && (
              <button
                className="button secondary"
                disabled={blocked}
                onClick={() => edit("matter")}
              >
                Реквизиты взыскания
              </button>
            )}
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => setVersion((v) => v + 1)}
            >
              <RefreshCw size={16} />
              Обновить карточку
            </button>
          </>
        }
      />
      {(error || setupError) && (
        <p className="notice notice-danger" role="alert">
          {error || setupError}
        </p>
      )}
      {!selectedId ? (
        <>
          {props.initialDocumentId && (
            <div className="matter-context">
              <p>
                Документ:{" "}
                <strong>
                  {seed ? shortFilename(seed.filename) : "Загружается…"}
                </strong>
              </p>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={onlyDocument}
                  onChange={(e) => {
                    setOnlyDocument(e.target.checked);
                    setPage(1);
                  }}
                />
                Только взыскания этого документа
              </label>
              <p className="matter-note">
                Откройте карточку, чтобы добавить документ, или создайте новое
                взыскание.
              </p>
            </div>
          )}
          <div className="matter-list-filters">
            <label>
              Поиск взысканий
              <input
                type="search"
                maxLength={200}
                placeholder="Номер дела или ИП, компания, счёт, договор"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPage(1);
                }}
              />
            </label>
            <label>
              Статус
              <select
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setPage(1);
                }}
              >
                <option value="all">Все взыскания</option>
                {Object.entries(MATTER_STATUSES).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {loading ? (
            <Loading />
          ) : data?.items.length ? (
            <>
              <div className="matter-list">
                {data.items.map((item) => (
                  <button
                    className="matter-list-row"
                    key={item.id}
                    onClick={() => select(item.id)}
                  >
                    <span>
                      <strong>{item.title}</strong>
                      <small>
                        {item.company} · {MATTER_ROLES[item.company_role]}
                        {item.counterparty ? ` · ${item.counterparty}` : ""}
                      </small>
                      <small>
                        {item.account ? `Лицевой счёт ${item.account} · ` : ""}
                        {item.contract ? `Договор ${item.contract}` : ""}
                      </small>
                    </span>
                    <span>
                      {MATTER_STATUSES[item.status]}
                      <small>
                        Дел {item.summary.court} · ИП {item.summary.enforcement}{" "}
                        · Документов {item.summary.documents}
                      </small>
                      <small
                        className={item.summary.overdue ? "matter-danger" : ""}
                      >
                        {item.summary.overdue
                          ? `Просрочено: ${item.summary.overdue}`
                          : `Открытых действий: ${item.summary.open_actions}`}
                      </small>
                    </span>
                    <span aria-hidden="true">→</span>
                  </button>
                ))}
              </div>
              <Pagination
                page={data.page}
                pageCount={Math.max(1, Math.ceil(data.total / data.page_size))}
                onChange={setPage}
              />
            </>
          ) : (
            !error && (
              <Empty
                title={
                  query || onlyDocument
                    ? "Подходящих взысканий нет"
                    : "Пока нет взысканий"
                }
              >
                <p>
                  {onlyDocument
                    ? "Снимите отбор, чтобы выбрать существующую карточку, или создайте новую."
                    : "Создайте карточку и добавьте относящиеся к ней документы. Совпадения номера или имени не объединяют материалы автоматически."}
                </p>
              </Empty>
            )
          )}
        </>
      ) : !matter ? (
        loading ? (
          <Loading />
        ) : null
      ) : (
        <>
          <div className="matter-context">
            <div className="matter-context-title">
              <strong>{matter.company}</strong>
              <span className="badge">{MATTER_ROLES[matter.company_role]}</span>
              <span className="badge">{MATTER_STATUSES[matter.status]}</span>
            </div>
            <dl className="matter-metadata">
              <div>
                <dt>Контрагент</dt>
                <dd>{matter.counterparty || "Не указан"}</dd>
              </div>
              <div>
                <dt>Ответственный</dt>
                <dd>{matter.owner || "Не назначен"}</dd>
              </div>
              <div>
                <dt>Лицевой счёт</dt>
                <dd>{matter.account || "Не указан"}</dd>
              </div>
              <div>
                <dt>Договор</dt>
                <dd>{matter.contract || "Не указан"}</dd>
              </div>
            </dl>
            {matter.notes && <p className="matter-notes">{matter.notes}</p>}
            {matter.status !== "active" && (
              <p className="matter-note">
                Статус взыскания не отменяет действующие сроки и поручения.
              </p>
            )}
            <p
              className={
                matter.summary.overdue ? "matter-danger" : "matter-note"
              }
            >
              Открытых действий: {matter.summary.open_actions} · Просроченных
              сроков: {matter.summary.overdue} · Дел: {matter.summary.court} ·
              ИП: {matter.summary.enforcement} · Документов:{" "}
              {matter.summary.documents}
            </p>
          </div>
          {seed &&
            !matter.documents.some((d) => d.document.id === seed.id) &&
            canEdit && (
              <div className="matter-context matter-seed">
                <span>
                  Добавить документ «{shortFilename(seed.filename)}» в это
                  взыскание?
                </span>
                <button
                  className="button primary small"
                  disabled={blocked}
                  onClick={() => edit("document", seed.id)}
                >
                  Проверить и привязать
                </button>
              </div>
            )}
          {!canEdit && (
            <p className="matter-note">
              Контекст ведёт ответственный по взысканию. Собственные назначенные
              действия можно редактировать.
            </p>
          )}
          <nav className="matter-sections" aria-label="Разделы взыскания">
            {[
              ["matter-work", "Действия и сроки"],
              ["matter-proceedings", "Дела и ИП"],
              ["matter-documents", "Документы"],
              ["matter-history", "История"],
            ].map(([id, label]) => (
              <a key={id} href={`#${id}`}>
                {label}
              </a>
            ))}
          </nav>
          {editor && formProps && (
            <div ref={editorRef} tabIndex={-1} className="matter-edit-region">
              {editor.kind === "matter" && (
                <MatterForm key={editor.key} {...formProps} matter={matter} />
              )}
              {editor.kind === "proceeding" && (
                <ProceedingForm
                  key={editor.key}
                  {...formProps}
                  matter={matter}
                  entry={matter.proceedings.find((p) => p.id === editor.id)}
                />
              )}
              {editor.kind === "action" && (
                <ActionForm
                  key={editor.key}
                  {...formProps}
                  matter={matter}
                  entry={matter.actions.find((a) => a.id === editor.id)}
                />
              )}
              {editor.kind === "document" && (
                <LinkDocumentForm
                  key={editor.key}
                  {...formProps}
                  matter={matter}
                  onOpen={props.onOpen}
                  initial={
                    matter.documents.find((d) => d.document.id === editor.id)
                      ?.document || (seed?.id === editor.id ? seed : null)
                  }
                  initialProceeding={
                    matter.documents.find((d) => d.document.id === editor.id)
                      ?.proceeding_id
                  }
                />
              )}
              {editor.kind === "task" &&
                (() => {
                  const doc = matter.documents.find(
                    (d) => d.document.id === editor.id,
                  );
                  return doc ? (
                    <div className="matter-task-editor">
                      <button className="journey-back" onClick={closeEditor}>
                        <ArrowLeft size={15} />
                        Закрыть поручение
                      </button>
                      <h3>Поручение: {shortFilename(doc.document.filename)}</h3>
                      <LegalTaskEditor
                        key={editor.key}
                        item={{
                          document: doc.document,
                          task:
                            matter.tasks.find(
                              (t) => t.document_id === doc.document.id,
                            ) || null,
                        }}
                        options={options!}
                        notify={props.notify}
                        onDirtyChange={onDirty}
                        onSaved={() => saved()}
                      />
                    </div>
                  ) : null;
                })()}
            </div>
          )}
          <div id="matter-work" className="matter-work-grid">
            <section
              className="matter-section"
              aria-labelledby="matter-actions-title"
            >
              <div className="matter-section-heading">
                <h2 id="matter-actions-title">Следующие действия</h2>
                {canEdit && (
                  <button
                    className="button secondary small"
                    disabled={blocked}
                    onClick={() => edit("action")}
                  >
                    <Plus size={14} />
                    Добавить действие
                  </button>
                )}
              </div>
              {!matter.summary.open_actions && (
                <p className="matter-note">
                  {matter.actions.length || matter.tasks.length
                    ? "Открытых действий нет. Завершённые записи доступны ниже."
                    : "Действий пока нет. Назначьте следующий шаг или поручение по документу."}
                </p>
              )}
              <ul className="matter-work-list">
                {matter.actions
                  .filter((a) => !finished(a.status))
                  .map((a) => (
                    <li key={a.id}>
                      <div>
                        <strong>{a.title}</strong>
                        <small>
                          Действие взыскания · {ACTION_STATUSES[a.status]} ·{" "}
                          {a.assignee || "Ответственный не назначен"}
                        </small>
                        {a.proceeding_id && (
                          <small>
                            Производство:{" "}
                            {
                              matter.proceedings.find(
                                (p) => p.id === a.proceeding_id,
                              )?.number
                            }
                          </small>
                        )}
                        {a.comment && <p>{a.comment}</p>}
                      </div>
                      {options &&
                        (options.role !== "lawyer" ||
                          a.assignee === options.actor) && (
                          <button
                            className="button secondary small"
                            disabled={blocked}
                            onClick={() => openAction(a.id)}
                          >
                            Изменить действие
                          </button>
                        )}
                    </li>
                  ))}
                {matter.tasks
                  .filter((t) => !finished(t.status))
                  .map((t) => (
                    <li key={t.id}>
                      <div>
                        <strong>{t.title || "Поручение по документу"}</strong>
                        <small>
                          Поручение документа · {options?.statuses[t.status]} ·{" "}
                          {t.assignee || "Ответственный не назначен"}
                        </small>
                        <small>
                          {shortFilename(
                            matter.documents.find(
                              (d) => d.document.id === t.document_id,
                            )?.document.filename || t.document_id,
                          )}
                        </small>
                      </div>
                      <button
                        className="button secondary small"
                        onClick={() => openTask(t.document_id)}
                      >
                        Открыть поручение
                      </button>
                    </li>
                  ))}
              </ul>
              {(matter.actions.some((a) => finished(a.status)) ||
                matter.tasks.some((t) => finished(t.status))) && (
                <details>
                  <summary>Завершённые и отменённые</summary>
                  <ul className="matter-work-list">
                    {matter.actions
                      .filter((a) => finished(a.status))
                      .map((a) => (
                        <li key={a.id}>
                          <div>
                            <strong>
                              {a.title} · {ACTION_STATUSES[a.status]}
                            </strong>
                            <p>{a.resolution}</p>
                          </div>
                          {options &&
                            (options.role !== "lawyer" ||
                              a.assignee === options.actor) && (
                              <button
                                className="button secondary small"
                                onClick={() => openAction(a.id)}
                              >
                                Открыть действие
                              </button>
                            )}
                        </li>
                      ))}
                    {matter.tasks
                      .filter((t) => finished(t.status))
                      .map((t) => (
                        <li key={t.id}>
                          <div>
                            <strong>
                              {t.title || "Поручение по документу"}
                            </strong>
                            <p>{t.resolution}</p>
                          </div>
                          <button
                            className="button secondary small"
                            onClick={() => openTask(t.document_id)}
                          >
                            Открыть поручение
                          </button>
                        </li>
                      ))}
                  </ul>
                </details>
              )}
            </section>
            <section
              className="matter-section"
              aria-labelledby="matter-deadlines-title"
            >
              <h2 id="matter-deadlines-title">Действующие сроки</h2>
              <p className="matter-note">
                Время показано в часовом поясе браузера. Процессуальные расчёты
                сохраняют исходный пояс суда/органа.
              </p>
              {!matter.deadlines.length ? (
                <p className="matter-note">
                  У открытых действий сроки не назначены.
                </p>
              ) : (
                <ol className="matter-deadline-list">
                  {matter.deadlines.map((d) => (
                    <li key={`${d.origin}:${d.id}`}>
                      <time
                        dateTime={d.due_at}
                        className={
                          new Date(d.due_at).getTime() < Date.now()
                            ? "matter-danger"
                            : ""
                        }
                      >
                        {legalDate(d.due_at)}
                      </time>
                      <strong>{d.title}</strong>
                      <small>
                        {d.assignee || "Ответственный не назначен"} ·{" "}
                        {d.deadline_calculation
                          ? "Процессуальный расчёт"
                          : "Ручной срок"}
                      </small>
                      {d.deadline_calculation && (
                        <small>
                          Получено: {d.deadline_calculation.input.received_on} ·
                          Суд/орган: {d.deadline_calculation.input.timezone}
                          <br />
                          {d.deadline_calculation.rule.basis}
                        </small>
                      )}
                      {d.due_note && <p>{d.due_note}</p>}
                      <button
                        className="link-button"
                        onClick={() =>
                          d.origin === "task" && d.document_id
                            ? openTask(d.document_id)
                            : openAction(d.id)
                        }
                      >
                        Открыть основание и действие
                      </button>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>
          <section id="matter-proceedings" className="matter-section">
            <div className="matter-section-heading">
              <h2>Дела и исполнительные производства</h2>
              {canEdit && (
                <button
                  className="button secondary small"
                  disabled={blocked}
                  onClick={() => edit("proceeding")}
                >
                  <Plus size={14} />
                  Добавить дело или ИП
                </button>
              )}
            </div>
            {!matter.proceedings.length && (
              <p className="matter-note">
                Добавьте номер и суд/орган. Одинаковые номера из разных судов
                могут относиться к разным делам.
              </p>
            )}
            <ul className="matter-record-list">
              {matter.proceedings.map((p) => (
                <li key={p.id}>
                  <div>
                    <small>
                      {p.kind === "court"
                        ? "Судебное дело"
                        : "Исполнительное производство"}{" "}
                      · {p.status === "closed" ? "Завершено" : "Действует"}
                    </small>
                    <strong>{p.number}</strong>
                    <p>{p.authority}</p>
                    {p.stage && <small>{p.stage}</small>}
                    {p.parent_id && (
                      <small>
                        На основании дела{" "}
                        {
                          matter.proceedings.find(
                            (parent) => parent.id === p.parent_id,
                          )?.number
                        }
                      </small>
                    )}
                    {p.source_document_id ? (
                      <button
                        className="link-button"
                        onClick={() => props.onOpen(p.source_document_id!)}
                      >
                        Документ-основание
                        {p.source_changed
                          ? " · сведения обновлены, нужна сверка"
                          : ""}
                      </button>
                    ) : (
                      <small>Реквизиты внесены вручную</small>
                    )}
                  </div>
                  {canEdit && (
                    <button
                      className="button secondary small"
                      disabled={blocked}
                      onClick={() => edit("proceeding", p.id)}
                    >
                      Изменить производство
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
          <section id="matter-documents" className="matter-section">
            <div className="matter-section-heading">
              <h2>Документы взыскания</h2>
              {canEdit && (
                <button
                  className="button secondary small"
                  disabled={blocked}
                  onClick={() => edit("document")}
                >
                  <Plus size={14} />
                  Добавить документ
                </button>
              )}
            </div>
            {!matter.documents.length && (
              <p className="matter-note">
                Добавьте относящиеся к взысканию материалы и подтвердите
                принадлежность.
              </p>
            )}
            <ul className="matter-record-list">
              {matter.documents.map((link) => (
                <li key={link.document.id}>
                  <div>
                    <button
                      className="link-button"
                      onClick={() => props.onOpen(link.document.id)}
                    >
                      <ExternalLink size={14} />
                      {shortFilename(link.document.filename)}
                    </button>
                    <small>
                      {typeLabel(link.document.document_type)} ·{" "}
                      {link.proceeding_id
                        ? matter.proceedings.find(
                            (p) => p.id === link.proceeding_id,
                          )?.number
                        : "Взыскание в целом"}
                    </small>
                    <small>
                      Привязал(а): {link.confirmed_by} ·{" "}
                      {legalDate(link.confirmed_at)}
                    </small>
                    {link.source_changed && (
                      <p className="matter-danger">
                        Сведения обновлены после привязки — нужна сверка.
                      </p>
                    )}
                  </div>
                  <div className="matter-row-actions">
                    <button
                      className="button secondary small"
                      disabled={
                        !options ||
                        ["queued", "processing", "error"].includes(
                          link.document.status,
                        )
                      }
                      onClick={() => openTask(link.document.id)}
                    >
                      Поручение документа
                    </button>
                    {canEdit && (
                      <>
                        <button
                          className="link-button"
                          disabled={blocked}
                          onClick={() => edit("document", link.document.id)}
                        >
                          Изменить привязку
                        </button>
                        <button
                          className="link-button"
                          disabled={blocked}
                          onClick={() =>
                            props.guard(() => {
                              setEditor(null);
                              void unlink(link.document.id);
                            })
                          }
                        >
                          Убрать из взыскания
                        </button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
          <section id="matter-history" className="matter-section">
            <h2>История карточки</h2>
            {matter.audit_truncated && (
              <p className="matter-note">
                Показаны последние 100 записей; полная история сохранена.
              </p>
            )}
            <ol className="matter-history">
              {matter.audit.map((event) => (
                <li key={event.id}>
                  <div>
                    <strong>{AUDIT[event.action] || event.action}</strong>
                    <small>
                      {event.actor} · {legalDate(event.created_at)}
                    </small>
                  </div>
                  <details>
                    <summary>Сведения изменения</summary>
                    <AuditDetails
                      payload={event.payload}
                      matter={matter}
                      onOpen={props.onOpen}
                    />
                  </details>
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </div>
  );
}

function AuditDetails({
  payload,
  matter,
  onOpen,
}: {
  payload: unknown;
  matter: MatterDetail;
  onOpen: (id: string) => void;
}) {
  const raw =
    payload && typeof payload === "object"
      ? (payload as Record<string, unknown>)
      : {};
  const data =
    raw.after && typeof raw.after === "object"
      ? (raw.after as Record<string, unknown>)
      : raw;
  const before =
    raw.before && typeof raw.before === "object"
      ? (raw.before as Record<string, unknown>)
      : null;
  const labels: Record<string, string> = {
    title: "Название",
    company: "Компания",
    company_role: "Роль компании",
    counterparty: "Контрагент",
    account: "Лицевой счёт",
    contract: "Договор",
    owner: "Ответственный",
    assignee: "Исполнитель",
    status: "Статус",
    notes: "Заметки",
    kind: "Вид производства",
    number: "Номер",
    authority: "Суд / орган",
    stage: "Стадия",
    due_at: "Срок",
    due_note: "Основание срока",
    comment: "Рабочая заметка",
    resolution: "Результат",
  };
  function display(key: string, value: unknown): string {
    if (value == null || value === "") return "Не указано";
    if (key === "due_at") return legalDate(String(value));
    if (key === "company_role")
      return MATTER_ROLES[value as keyof typeof MATTER_ROLES] || String(value);
    if (key === "status")
      return (
        ({ ...MATTER_STATUSES, ...ACTION_STATUSES } as Record<string, string>)[
          String(value)
        ] || String(value)
      );
    if (key === "kind")
      return value === "court"
        ? "Судебное дело"
        : "Исполнительное производство";
    return String(value);
  }
  const documentId =
    typeof raw.document_id === "string"
      ? raw.document_id
      : typeof data.source_document_id === "string"
        ? data.source_document_id
        : null;
  const entries = Object.entries(data).filter(
    ([key, value]) => labels[key] && (!before || before[key] !== value),
  );
  return (
    <div className="matter-audit-details">
      {documentId && (
        <button className="link-button" onClick={() => onOpen(documentId)}>
          {shortFilename(
            matter.documents.find((d) => d.document.id === documentId)?.document
              .filename || "Открыть документ",
          )}
        </button>
      )}
      <dl>
        {entries.map(([key, value]) => (
          <div key={key}>
            <dt>{labels[key]}</dt>
            <dd>
              {before ? `${display(key, before[key])} → ` : ""}
              {display(key, value)}
            </dd>
          </div>
        ))}
      </dl>
      {data.proceeding_id != null && (
        <p>
          Производство:{" "}
          {matter.proceedings.find((p) => p.id === data.proceeding_id)
            ?.number || "Указано в карточке"}
        </p>
      )}
    </div>
  );
}
