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
  ArrowRight,
  Plus,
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
import LegalJourneyCard from "./LegalJourneyCard";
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
};
export default function LegalWorkspace({
  lastUpdate,
  initialDocumentId,
  onOpen,
  notify,
  guard = runDirectly,
  onDirtyChange,
  onUpload,
}: Props) {
  const [filters, setFilters] = useState(defaults);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<QueuePage | null>(null);
  const [options, setOptions] = useState<WorkspaceOptions | null>(null);
  const [selected, setSelected] = useState<QueueItem | null>(null);
  const detailRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!selected) return;
    // Открытое поручение сразу становится видимым; обновления той же записи
    // не повторяют переход и не отбирают фокус у формы.
    detailRef.current?.focus({ preventScroll: true });
    detailRef.current?.scrollIntoView?.({
      block: "start",
      behavior: "instant",
    });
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
    <>
      <PageHeader
        title="Рабочая очередь юриста"
        section={{ index: "01", label: "Юридическая работа" }}
        description="Выберите документ, сверьте источник и сохраните результат работы"
        actions={
          <>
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
        }
      />
      <div className="journey-overview">
        {[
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
        ].map((stat) => (
          <button
            key={stat.label}
            className={`journey-overview-action ${stat.danger && stat.value ? "legal-stat-danger" : ""}`}
            onClick={stat.action}
          >
            <span>{stat.label}</span>
            <strong>{stat.value ?? "—"}</strong>
            <span className="journey-overview-verb">
              Показать <ArrowRight size={12} />
            </span>
          </button>
        ))}
      </div>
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
      <div className="legal-layout legal-has-selection journey-layout">
        <section
          className="legal-queue"
          aria-label="Документы в рабочей очереди"
          aria-busy={loading}
        >
          <div className="legal-queue-heading">
            <h2>
              Документы <span className="legal-count">{data?.total ?? 0}</span>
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
                      {entries.map((item) => (
                        <LegalJourneyCard
                          key={item.document.id}
                          item={item}
                          selected={selected?.document.id === item.document.id}
                          canBulk={canBulk}
                          checked={!!checked[item.document.id]}
                          options={options}
                          onToggle={() => toggle(item)}
                          onOpen={() => {
                            if (
                              selected?.document.id === item.document.id &&
                              tab === "task"
                            )
                              return;
                            guard(() => {
                              setSelected(item);
                              setTab("task");
                            });
                          }}
                        />
                      ))}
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
        {!selected ? (
          <aside className="journey-welcome" aria-label="Как начать работу">
            <span className="eyebrow">Следующий шаг</span>
            <h2>Начните с документа</h2>
            <p>
              Выберите поручение в очереди. Здесь откроется карточка с
              оригиналом, источниками и формой работы.
            </p>
            <ol>
              <li>
                <strong>Выберите документ</strong>
                <span>
                  Нажмите «Открыть поручение» или «Создать поручение».
                </span>
              </li>
              <li>
                <strong>Сверьте и заполните</strong>
                <span>
                  Откройте оригинал, отметьте проверки, укажите срок и
                  результат.
                </span>
              </li>
              <li>
                <strong>Сохраните работу</strong>
                <span>
                  Нажмите «Сохранить поручение». Только после этого изменения
                  попадут в журнал.
                </span>
              </li>
            </ol>
            <button
              className="button primary"
              disabled={!data?.items.length || loading}
              onClick={() => {
                if (data?.items[0]) {
                  setSelected(data.items[0]);
                  setTab("task");
                }
              }}
            >
              Открыть первый документ
              <ArrowRight size={16} />
            </button>
          </aside>
        ) : (
          <section
            className="legal-detail"
            aria-label="Карточка юридической работы"
            ref={detailRef}
            tabIndex={-1}
          >
            <div className="legal-detail-heading">
              <div>
                <span className="eyebrow">
                  {typeLabel(selected.document.document_type)}
                </span>
                <h2>{selected.task?.title || "Новое поручение"}</h2>
                <small className="legal-muted">
                  {shortFilename(selected.document.filename)}
                </small>
              </div>
              <button
                className="button secondary small"
                aria-label="Закрыть поручение"
                title="Вернуться к выбору документа"
                onClick={() => guard(() => setSelected(null))}
              >
                <X size={14} /> К списку
              </button>
            </div>
            <div className="legal-detail-tools">
              <button
                className="button secondary small"
                onClick={() => onOpen(selected.document.id)}
              >
                <ExternalLink size={14} />
                Открыть оригинал и поля
              </button>
              <span className="legal-muted">
                {selected.document.reviewed
                  ? "Реквизиты проверены сотрудником"
                  : "Реквизиты требуют сверки"}
              </span>
            </div>
            <details className="journey-facts-disclosure">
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
          </section>
        )}
      </div>
    </>
  );
}
