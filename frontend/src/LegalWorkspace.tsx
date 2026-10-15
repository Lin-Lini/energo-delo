import * as Tabs from "@radix-ui/react-tabs";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ClipboardList,
  ChevronDown,
  ExternalLink,
  Filter,
  RefreshCw,
  Search,
  X,
  Plus,
  ArrowLeft,
} from "lucide-react";
import { download, request } from "./api";
import {
  Empty,
  fieldLabel,
  messageOf,
  PageHeader,
  shortFilename,
  typeLabel,
  useDebouncedValue,
} from "./ui";
import QueueLens from "./QueueLens";
import CaseIdentity from "./CaseIdentity";
import LegalJournalRow from "./LegalJournalRow";
import Pagination from "./Pagination";
import LegalTaskEditor from "./LegalTaskEditor";
import LegalCasePanel from "./LegalCasePanel";
import BulkLegalWork, {
  bulkHistoryKey,
  type BulkSelection,
} from "./BulkLegalWork";
import SavedLegalViews from "./SavedLegalViews";
import { legalDefaults as defaults } from "./legalViews";
import type {
  LegalTask,
  QueueItem,
  QueuePage,
  WorkspaceOptions,
} from "./legalTypes";

const journeyGroups = [
  {
    id: "unassigned",
    label: "Назначить работу",
    note: "Документы без поручения",
  },
  { id: "active", label: "В работе", note: "Новые и выполняемые поручения" },
  {
    id: "waiting",
    label: "Ожидание",
    note: "Нужно дождаться ответа или материалов",
  },
  { id: "completed", label: "Завершено", note: "Сохранён результат работы" },
] as const;
function journeyStage(item: QueueItem) {
  return !item.task
    ? "unassigned"
    : item.task.status === "completed"
      ? "completed"
      : item.task.status === "waiting"
        ? "waiting"
        : "active";
}
const runDirectly = (action: () => void) => action();

type Props = {
  lastUpdate: number;
  initialDocumentId: string | null;
  onOpen: (id: string) => void;
  notify: (message: string, error?: boolean) => void;
  guard?: (action: () => void) => void;
  onDirtyChange?: (dirty: boolean) => void;
  onUpload?: () => void;
  onRecoveries?: (documentId?: string) => void;
};
export default function LegalWorkspace({
  lastUpdate,
  initialDocumentId,
  onOpen,
  notify,
  guard = runDirectly,
  onDirtyChange,
  onUpload,
  onRecoveries,
}: Props) {
  const [filters, setFilters] = useState(defaults);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<QueuePage | null>(null);
  const [options, setOptions] = useState<WorkspaceOptions | null>(null);
  const [selected, setSelected] = useState<QueueItem | null>(null);
  const detailRef = useRef<HTMLElement>(null);
  const factsRef = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (!selected) return;
    // Открытое поручение сразу становится видимым; обновления той же записи
    // не повторяют переход и не отбирают фокус у формы.
    detailRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [selected?.document.id]);
  const [error, setError] = useState("");
  const [optionsError, setOptionsError] = useState("");
  const [selectionError, setSelectionError] = useState("");
  const [tab, setTab] = useState<"task" | "case">("task");
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [version, setVersion] = useState(0);
  const [checked, setChecked] = useState<Record<string, BulkSelection>>({});
  const [bulkOpen, setBulkOpen] = useState(false);
  const [resumeId, setResumeId] = useState<string | undefined>();
  const canBulk = !!options && options.role !== "lawyer";
  const checkedCount = Object.keys(checked).length;
  function toggle(item: QueueItem) {
    const id = item.document.id;
    if (!checked[id] && checkedCount >= 100) {
      notify("В пакете может быть до 100 документов", true);
      return;
    }
    setChecked((old) => {
      if (old[id]) {
        const next = { ...old };
        delete next[id];
        return next;
      }
      if (Object.keys(old).length >= 100) return old;
      return {
        ...old,
        [id]: {
          document_id: id,
          task_id: item.task?.id || null,
          revision: item.task?.revision ?? null,
        },
      };
    });
  }
  const query = useDebouncedValue(filters.query);
  const params = new URLSearchParams({
    ...filters,
    query,
    only_issues: String(filters.only_issues),
    page: String(page),
    page_size: "20",
  });
  const parameters = params.toString();
  useEffect(() => {
    let cancelled = false;
    request<WorkspaceOptions>("/legal-workspace/options")
      .then((result) => {
        if (!cancelled) {
          setOptions(result);
          setOptionsError("");
        }
      })
      .catch((e) => !cancelled && setOptionsError(messageOf(e)));
    return () => {
      cancelled = true;
    };
  }, [version]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    request<QueuePage>(`/legal-workspace?${parameters}`)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError("");
        setPage(result.page);
        setSelected((current) => {
          if (!current) return null;
          const next = result.items.find(
            (i) => i.document.id === current.document.id,
          );
          if (
            !next ||
            (current.task &&
              (!next.task || current.task.revision > next.task.revision))
          )
            return current;
          return next;
        });
      })
      .catch((e) => !cancelled && setError(messageOf(e)))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [parameters, lastUpdate, version]);
  const select = useCallback(async (id: string) => {
    setSelectionError("");
    setTab("task");
    try {
      const result = await request<QueuePage>(
        `/legal-workspace?status=all&document_id=${encodeURIComponent(id)}`,
      );
      if (!result.items[0]) throw new Error("Обработанный документ не найден");
      setSelected(result.items[0]);
    } catch (e) {
      setSelectionError(messageOf(e));
    }
  }, []);
  useEffect(() => {
    if (initialDocumentId) void select(initialDocumentId);
  }, [initialDocumentId, select]);
  function filter<K extends keyof typeof defaults>(
    key: K,
    value: (typeof defaults)[K],
  ) {
    setFilters((old) => ({ ...old, [key]: value }));
    setPage(1);
  }
  function reset() {
    setFilters(defaults);
    setPage(1);
  }
  async function exportQueue() {
    setExporting(true);
    try {
      await download(
        `/legal-workspace/export?${parameters}`,
        "legal-workspace.csv",
      );
    } catch (e) {
      notify(messageOf(e), true);
    } finally {
      setExporting(false);
    }
  }
  function saved(task: LegalTask) {
    setSelected((current) => (current ? { ...current, task } : null));
    setVersion((v) => v + 1);
  }
  const summary = data?.summary;
  const activeFilters = (
    Object.keys(defaults) as (keyof typeof defaults)[]
  ).filter((key) => filters[key] !== defaults[key]);
  const advancedCount = activeFilters.filter((key) =>
    ["priority", "kind", "tag", "document_type", "only_issues"].includes(key),
  ).length;
  function filterDescription(key: keyof typeof defaults): string {
    switch (key) {
      case "query":
        return `Поиск: ${filters.query}`;
      case "status":
        return `Статус: ${({ all: "Все документы", unassigned: "Без поручения" } as Record<string, string>)[filters.status] || (options?.statuses as Record<string, string> | undefined)?.[filters.status] || filters.status}`;
      case "assignee":
        return `Ответственный: ${filters.assignee === "unassigned" ? "Не назначен" : filters.assignee}`;
      case "priority":
        return `Приоритет: ${(options?.priorities as Record<string, string> | undefined)?.[filters.priority] || filters.priority}`;
      case "kind":
        return `Вид работы: ${(options?.kinds as Record<string, string> | undefined)?.[filters.kind] || filters.kind}`;
      case "due":
        return `Срок: ${({ overdue: "Просроченные", week: "Ближайшие 7 дней", none: "Не указан" } as Record<string, string>)[filters.due] || filters.due}`;
      case "tag":
        return `Метка: ${filters.tag}`;
      case "document_type":
        return `Тип: ${typeLabel(filters.document_type)}`;
      case "only_issues":
        return "С замечаниями к извлечению";
      case "sort":
        return filters.sort === "due"
          ? "По ближайшему сроку"
          : "Сначала новые документы";
    }
  }
  function leaveDocument() {
    const id = selected?.document.id;
    guard(() => {
      setSelected(null);
      requestAnimationFrame(() => {
        const button = Array.from(
          document.querySelectorAll<HTMLButtonElement>("[data-open-document]"),
        ).find((el) => el.dataset.openDocument === id);
        button?.focus({ preventScroll: true });
        button?.scrollIntoView?.({ block: "center", behavior: "instant" });
      });
    });
  }
  function tabKey(
    event: React.KeyboardEvent<HTMLButtonElement>,
    next: "task" | "case",
  ) {
    if (event.key !== "Enter" && event.key !== " ") return;
    // Останавливаем стандартный click на keyup: после открытия диалога он
    // иначе может попасть в автоматически сфокусированную кнопку отмены.
    event.preventDefault();
    if (next !== tab) guard(() => setTab(next));
  }
  return (
    <div className={`workboard ${selected ? "is-document-open" : ""}`}>
      {selected && (
        <button className="journey-back" onClick={leaveDocument}>
          <ArrowLeft size={16} />
          Рабочая очередь
        </button>
      )}
      <PageHeader
        title={
          selected
            ? selected.task?.title || "Новое поручение"
            : "Работа с документами"
        }
        section={{ index: "01", label: "Юридическая служба" }}
        description={
          selected
            ? `${typeLabel(selected.document.document_type)} · ${shortFilename(selected.document.filename)}`
            : "Проверяйте реквизиты, назначайте работу и контролируйте сроки."
        }
        actions={
          selected ? (
            <>
              {onRecoveries && (
                <button
                  className="button secondary"
                  onClick={() => onRecoveries(selected.document.id)}
                >
                  Карточка взыскания
                </button>
              )}
              <button
                className="button secondary"
                onClick={() => onOpen(selected.document.id)}
              >
                <ExternalLink size={16} />
                Открыть оригинал и поля
              </button>
            </>
          ) : (
            <>
              {onRecoveries && (
                <button
                  className="button secondary"
                  onClick={() => onRecoveries()}
                >
                  Взыскания
                </button>
              )}
              {onUpload && (
                <button className="button primary" onClick={onUpload}>
                  <Plus size={16} />
                  Добавить документы
                </button>
              )}
              <button
                className="button secondary"
                disabled={exporting || !data?.total || loading}
                onClick={() => void exportQueue()}
              >
                <ArrowDownToLine size={16} />
                {exporting ? "Выгрузка…" : "Выгрузить очередь"}
              </button>
              <button
                className="button secondary"
                onClick={() => setVersion((v) => v + 1)}
              >
                <RefreshCw size={16} />
                Обновить
              </button>
            </>
          )
        }
      />
      <div hidden={!!selected} className="journey-list-tools">
        <QueueLens
          items={[
            {
              label: "Всего документов",
              value: summary?.total,
              action: () => {
                setFilters({ ...defaults, status: "all" });
                setPage(1);
              },
            },
            {
              label: "Без поручения",
              value: summary?.unassigned,
              action: () => {
                setFilters({ ...defaults, status: "unassigned" });
                setPage(1);
              },
            },
            {
              label: "Просрочено",
              value: summary?.overdue,
              action: () => {
                setFilters({ ...defaults, due: "overdue" });
                setPage(1);
              },
              danger: true,
            },
            {
              label: "Ожидают ответа",
              value: summary?.waiting,
              action: () => {
                setFilters({ ...defaults, status: "waiting" });
                setPage(1);
              },
            },
          ]}
        />
        <section className="legal-filters" aria-label="Фильтры рабочей очереди">
          <div className="legal-filter-top">
            <label className="legal-search">
              <Search size={17} />
              <input
                aria-label="Поиск в очереди"
                value={filters.query}
                onChange={(e) => filter("query", e.target.value)}
                placeholder="Номер дела, должник, файл, заметки…"
              />
            </label>
            <button
              className="button ghost small"
              onClick={reset}
              disabled={!activeFilters.length}
            >
              <X size={15} />
              Сбросить
            </button>
          </div>
          <details className="journey-filter-disclosure">
            <summary>
              Фильтры и подборки
              {activeFilters.length > 0 && (
                <span className="legal-count">{activeFilters.length}</span>
              )}
              <ChevronDown size={15} />
            </summary>
            <div className="legal-filter-grid">
              <label>
                Статус
                <select
                  value={filters.status}
                  onChange={(e) => filter("status", e.target.value)}
                >
                  <option value="active">Все незавершённые</option>
                  <option value="all">Все поручения и документы</option>
                  <option value="unassigned">Без поручения</option>
                  {options &&
                    Object.entries(options.statuses).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                Ответственный
                <input
                  list="legal-assignees"
                  value={filters.assignee === "all" ? "" : filters.assignee}
                  onChange={(e) => filter("assignee", e.target.value || "all")}
                  placeholder="Все сотрудники"
                />
                <datalist id="legal-assignees">
                  <option value="unassigned">Не назначен</option>
                  {options?.assignees?.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </datalist>
              </label>
              <label>
                Срок
                <select
                  value={filters.due}
                  onChange={(e) => filter("due", e.target.value)}
                >
                  <option value="all">Любой</option>
                  <option value="overdue">Просроченные</option>
                  <option value="week">Ближайшие 7 дней</option>
                  <option value="none">Не указан</option>
                </select>
              </label>
              <label>
                Порядок
                <select
                  value={filters.sort}
                  onChange={(e) => filter("sort", e.target.value)}
                >
                  <option value="priority">Сначала приоритетные</option>
                  <option value="due">По ближайшему сроку</option>
                  <option value="newest">Сначала новые документы</option>
                </select>
              </label>
            </div>
            <details className="legal-advanced-filters">
              <summary>
                <Filter size={15} aria-hidden="true" />
                Дополнительные фильтры
                {advancedCount > 0 && (
                  <span className="legal-count">{advancedCount}</span>
                )}
                <ChevronDown
                  size={15}
                  className="disclosure-chevron"
                  aria-hidden="true"
                />
              </summary>
              <div className="legal-filter-grid">
                <label>
                  Приоритет
                  <select
                    value={filters.priority}
                    onChange={(e) => filter("priority", e.target.value)}
                  >
                    <option value="all">Любой</option>
                    {options &&
                      Object.entries(options.priorities).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Вид работы
                  <select
                    value={filters.kind}
                    onChange={(e) => filter("kind", e.target.value)}
                  >
                    <option value="all">Любой</option>
                    {options &&
                      Object.entries(options.kinds).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Метка
                  <input
                    maxLength={40}
                    value={filters.tag}
                    onChange={(e) => filter("tag", e.target.value)}
                    placeholder="Любая"
                  />
                </label>
                <label>
                  Тип документа
                  <select
                    value={filters.document_type}
                    onChange={(e) => filter("document_type", e.target.value)}
                  >
                    <option value="all">Любой</option>
                    {[
                      "court_order",
                      "execution_writ",
                      "fssp",
                      "legal_act",
                      "unknown",
                    ].map((t) => (
                      <option key={t} value={t}>
                        {typeLabel(t)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label className="legal-checkbox">
                <input
                  type="checkbox"
                  checked={filters.only_issues}
                  onChange={(e) => filter("only_issues", e.target.checked)}
                />
                С замечаниями к извлечению
              </label>
            </details>
            {options && (
              <SavedLegalViews
                key={options.actor}
                actor={options.actor}
                filters={filters}
                onApply={(next) => {
                  setFilters(next);
                  setPage(1);
                }}
                notify={notify}
              />
            )}
          </details>
          {!!activeFilters.length && (
            <div
              className="legal-active-filters"
              aria-label="Применённые фильтры"
            >
              {activeFilters.map((key) => (
                <button
                  key={key}
                  type="button"
                  title="Убрать условие"
                  onClick={() => filter(key, defaults[key])}
                  aria-label={`Убрать фильтр: ${filterDescription(key)}`}
                >
                  <span>{filterDescription(key)}</span>
                  <X size={13} aria-hidden="true" />
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
      {bulkOpen && options && (
        <BulkLegalWork
          selections={Object.values(checked)}
          options={options}
          resumeId={resumeId}
          onClose={() => setBulkOpen(false)}
          onApplied={() => {
            setChecked({});
            setVersion((v) => v + 1);
          }}
        />
      )}
      {(error || optionsError) && (
        <div className="notice notice-danger" role="alert">
          <AlertCircle size={18} />
          {error || optionsError}
          <button
            className="button secondary small"
            onClick={() => setVersion((v) => v + 1)}
          >
            Повторить
          </button>
        </div>
      )}
      {selectionError && (
        <div className="notice notice-danger" role="alert">
          {selectionError}
        </div>
      )}
      <div
        className={`legal-layout journey-layout journal-layout ${selected ? "journal-detail-view" : ""}`}
      >
        {!selected && (
          <section
            className="legal-queue"
            aria-label="Документы в рабочей очереди"
            aria-busy={loading}
          >
            <div className="legal-queue-heading">
              <h2>
                Документы{" "}
                <span className="legal-count">{data?.total ?? 0}</span>
              </h2>
              <small>
                {data
                  ? `${filters.status === "active" ? "Незавершённые · " : ""}Показано ${data.items.length} из ${data.total}`
                  : "Загружаем документы…"}
              </small>
            </div>
            {canBulk && (
              <details
                className="journey-bulk-disclosure"
                open={checkedCount > 0 || undefined}
              >
                <summary>
                  Пакетная работа
                  {checkedCount > 0 ? ` · выбрано ${checkedCount}` : ""}
                  <ChevronDown size={14} />
                </summary>
                <section
                  className={`legal-bulk-toolbar ${checkedCount ? "has-selection" : ""}`}
                  aria-label="Выбор для пакетной работы"
                >
                  <strong>Выбрано: {checkedCount} / 100</strong>
                  <span>
                    На этой странице:{" "}
                    {data?.items.filter((i) => checked[i.document.id]).length ||
                      0}
                  </span>
                  <button
                    className="button secondary small"
                    disabled={!data?.items.length || loading}
                    onClick={() => {
                      const next = { ...checked };
                      for (const item of data?.items || [])
                        if (
                          item.task?.status !== "completed" &&
                          Object.keys(next).length < 100 &&
                          !next[item.document.id]
                        )
                          next[item.document.id] = {
                            document_id: item.document.id,
                            task_id: item.task?.id || null,
                            revision: item.task?.revision ?? null,
                          };
                      setChecked(next);
                    }}
                  >
                    Выбрать страницу
                  </button>
                  <button
                    className="button ghost small"
                    disabled={!checkedCount}
                    onClick={() => setChecked({})}
                  >
                    Снять выбор
                  </button>
                  <button
                    className="button primary small"
                    disabled={!checkedCount}
                    onClick={() => {
                      setResumeId(undefined);
                      setBulkOpen(true);
                    }}
                  >
                    Пакетное действие
                  </button>
                  <button
                    className="button ghost small"
                    onClick={() => {
                      try {
                        const id = window.localStorage.getItem(
                          bulkHistoryKey(options!.actor),
                        );
                        if (!id) {
                          notify("Пакетных операций в этом браузере ещё нет");
                          return;
                        }
                        setResumeId(id);
                        setBulkOpen(true);
                      } catch {
                        notify("Не удалось прочитать последнюю операцию", true);
                      }
                    }}
                  >
                    Последняя операция
                  </button>
                  {checkedCount > 0 && (
                    <small>
                      Выбор сохраняется при смене страниц и фильтров. Перед
                      применением проверьте полный список.
                    </small>
                  )}
                </section>
              </details>
            )}
            {loading && !data ? (
              <p role="status" className="legal-muted">
                Загрузка очереди…
              </p>
            ) : error && !data ? (
              <Empty icon={AlertCircle} title="Не удалось загрузить очередь">
                <p>
                  Проверьте соединение и нажмите «Повторить» в сообщении выше.
                </p>
              </Empty>
            ) : !data?.items.length ? (
              <Empty
                icon={Filter}
                title={
                  data?.summary.total === 0
                    ? "Добавьте первый документ"
                    : "По этим условиям документов нет"
                }
              >
                <p>
                  {data?.summary.total === 0
                    ? "Загрузите документ, чтобы сверить реквизиты и назначить поручение."
                    : "Измените условия поиска или сбросьте фильтры."}
                </p>
                {data?.summary.total === 0 && onUpload ? (
                  <button className="button primary" onClick={onUpload}>
                    Добавить документы
                  </button>
                ) : (
                  <button className="button secondary" onClick={reset}>
                    Сбросить фильтры
                  </button>
                )}
              </Empty>
            ) : (
              <div className="journey-track">
                {journeyGroups.map((group, index) => {
                  const entries = data.items.filter(
                    (item) => journeyStage(item) === group.id,
                  );
                  if (!entries.length) return null;
                  return (
                    <section
                      className="journey-step"
                      key={group.id}
                      aria-label={group.label}
                    >
                      <div className="journey-step-axis" aria-hidden="true">
                        <span>{String(index + 1).padStart(2, "0")}</span>
                        <i />
                      </div>
                      <div className="journey-step-content">
                        <header>
                          <h3>{group.label}</h3>
                          <span>{entries.length} на странице</span>
                          <p>{group.note}</p>
                        </header>
                        <table
                          className="journal-table"
                          aria-label={`Документы: ${group.label}`}
                        >
                          <thead>
                            <tr>
                              {canBulk && (
                                <th scope="col" className="journal-select">
                                  <span className="sr-only">В пакет</span>
                                </th>
                              )}
                              <th scope="col">Документ и дело</th>
                              <th scope="col">Поручение</th>
                              <th scope="col">Ответственный и срок</th>
                              <th scope="col">
                                <span className="sr-only">Действие</span>
                              </th>
                            </tr>
                          </thead>
                          <tbody>
                            {entries.map((item) => (
                              <LegalJournalRow
                                key={item.document.id}
                                item={item}
                                canBulk={canBulk}
                                checked={!!checked[item.document.id]}
                                options={options}
                                onToggle={() => toggle(item)}
                                onOpen={() => {
                                  guard(() => {
                                    setSelected(item);
                                    setTab("task");
                                  });
                                }}
                              />
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  );
                })}
              </div>
            )}
            {data && (
              <Pagination
                page={data.page}
                pageCount={Math.max(1, Math.ceil(data.total / 20))}
                onChange={setPage}
                label="Страницы рабочей очереди"
              />
            )}
          </section>
        )}
        {selected && (
          <section
            className="legal-detail"
            aria-label="Карточка юридической работы"
            ref={detailRef}
            tabIndex={-1}
          >
            <CaseIdentity item={selected} />
            <nav
              className="journey-section-nav"
              aria-label="Разделы работы по документу"
            >
              <button
                onClick={() => {
                  if (factsRef.current) {
                    factsRef.current.open = true;
                    factsRef.current.scrollIntoView?.({
                      block: "start",
                      behavior: "instant",
                    });
                    factsRef.current
                      .querySelector("summary")
                      ?.focus({ preventScroll: true });
                  }
                }}
              >
                <span>01</span>
                <strong>Сверить реквизиты</strong>
                <small>Источник и извлечённые значения</small>
              </button>
              <button
                onClick={() => {
                  (tab === "task" ? runDirectly : guard)(() => {
                    setTab("task");
                    requestAnimationFrame(() =>
                      document
                        .getElementById("task-parameters")
                        ?.scrollIntoView?.({
                          block: "start",
                          behavior: "instant",
                        }),
                    );
                  });
                }}
              >
                <span>02</span>
                <strong>Настроить поручение</strong>
                <small>Ответственный, вид работы и срок</small>
              </button>
              <button
                onClick={() => {
                  (tab === "task" ? runDirectly : guard)(() => {
                    setTab("task");
                    requestAnimationFrame(() =>
                      document.getElementById("task-result")?.scrollIntoView?.({
                        block: "start",
                        behavior: "instant",
                      }),
                    );
                  });
                }}
              >
                <span>03</span>
                <strong>Зафиксировать результат</strong>
                <small>Проверки, заметки и вывод</small>
              </button>
            </nav>
            <div className="journal-document-status">
              <strong>Документ-основание</strong>
              <span>
                {selected.document.reviewed
                  ? "Реквизиты проверены сотрудником"
                  : "Реквизиты требуют сверки"}
              </span>
            </div>
            <details className="journey-facts-disclosure" ref={factsRef}>
              <summary>
                Сверить реквизиты и источники
                <ChevronDown size={15} />
              </summary>
              <div className="legal-facts">
                {[
                  "дело_номер",
                  "IdDeloNo",
                  "фио",
                  "DbtrName",
                  "дело_дата",
                  "IdDeloDate",
                  "дз_осн",
                  "rub_deb",
                  "дз_пени",
                  "rub_peni",
                  "дз_пошлина",
                  "rub_poshlina",
                  "IpNo",
                ]
                  .filter((k) => selected.document.facts[k])
                  .map((key) => {
                    const fact = selected.document.facts[key];
                    return (
                      <div key={key}>
                        <small>{fieldLabel(key)}</small>
                        <strong>
                          {fact.value === null
                            ? "Не установлено"
                            : String(fact.value)}
                        </strong>
                        {fact.status === "uncertain" && (
                          <span className="legal-warning">
                            Требует проверки
                          </span>
                        )}
                        {fact.evidence?.quote && (
                          <details>
                            <summary>
                              Показать источник
                              {fact.evidence.page
                                ? ` · стр. ${fact.evidence.page}`
                                : ""}
                            </summary>
                            <p>{fact.evidence.quote}</p>
                          </details>
                        )}
                      </div>
                    );
                  })}
              </div>
            </details>
            {!!selected.document.issues.length && (
              <details className="legal-issues">
                <summary>
                  Замечания к данным: {selected.document.issues.length}
                </summary>
                <ul>
                  {selected.document.issues.map((issue, i) => (
                    <li key={i}>{issue.message}</li>
                  ))}
                </ul>
              </details>
            )}
            <Tabs.Root
              activationMode="manual"
              value={tab}
              onValueChange={(next) =>
                guard(() => setTab(next as "task" | "case"))
              }
            >
              <Tabs.List className="legal-tabs" aria-label="Юридическая работа">
                <Tabs.Trigger
                  value="task"
                  onKeyDown={(event) => tabKey(event, "task")}
                >
                  <ClipboardList size={16} />
                  Поручение
                </Tabs.Trigger>
                <Tabs.Trigger
                  value="case"
                  onKeyDown={(event) => tabKey(event, "case")}
                >
                  Документы дела
                </Tabs.Trigger>
              </Tabs.List>
              <Tabs.Content value="task">
                {tab === "task" && options && (
                  <LegalTaskEditor
                    key={
                      selected.document.id + ":" + (selected.task?.id || "new")
                    }
                    item={selected}
                    options={options}
                    onSaved={saved}
                    notify={notify}
                    onDirtyChange={onDirtyChange}
                  />
                )}
              </Tabs.Content>
              <Tabs.Content value="case">
                {tab === "case" && (
                  <LegalCasePanel
                    key={selected.document.id}
                    id={selected.document.id}
                    canLink={
                      options?.role === "admin" || options?.role === "operator"
                    }
                    onOpen={onOpen}
                    notify={notify}
                  />
                )}
              </Tabs.Content>
            </Tabs.Root>
            <button
              className="journey-back journey-back-bottom"
              aria-label="Закрыть поручение"
              onClick={leaveDocument}
            >
              <ArrowLeft size={16} />
              Вернуться в рабочую очередь
            </button>
          </section>
        )}
      </div>
    </div>
  );
}
