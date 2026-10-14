import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  FileCheck2,
  FileSearch,
  Files,
  FolderOpen,
  LoaderCircle,
  Play,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Send,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { download, request } from "./api";
import Pagination from "./Pagination";
import {
  Empty,
  FileIcon,
  Loading,
  PageHeader,
  StatusBadge,
  isXml,
  messageOf,
  prettyDate,
  prettyNumber,
  shortFilename,
  typeLabel,
  useDebouncedValue,
} from "./ui";
import type { Batch, DocumentSummary, Overview } from "./types";

type StatusFilter = "all" | "review" | "lawyer" | "error";
type DocumentPage = { items: DocumentSummary[]; total: number; page: number };

const PAGE_SIZES = [10, 20, 50];
const FINISHED_BATCH = ["completed", "done", "error", "failed"];

type Props = {
  overview: Overview | null;
  batches: Batch[];
  /** Меняется после каждого обновления сводки — по нему перезагружаем список. */
  lastUpdate: number;
  sendingMail: boolean;
  onOpen: (id: string) => void;
  onUpload: () => void;
  onRefresh: () => void;
  onSendToLawyer: (ids: string[]) => Promise<boolean>;
  notify: (message: string, error?: boolean) => void;
};

export default function RegistryView({
  overview,
  batches,
  lastUpdate,
  sendingMail,
  onOpen,
  onUpload,
  onRefresh,
  onSendToLawyer,
  notify,
}: Props) {
  const [query, setQuery] = useState("");
  const debouncedQuery = useDebouncedValue(query);
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [result, setResult] = useState<DocumentPage | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [selected, setSelected] = useState(
    () => new Map<string, DocumentSummary>(),
  );
  const [startingDemo, setStartingDemo] = useState(false);

  const requestKey = [page, pageSize, debouncedQuery, filter, typeFilter].join(
    "|",
  );

  useEffect(() => {
    let cancelled = false;
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
      query: debouncedQuery,
      status: filter,
      document_type: typeFilter,
    });
    request<DocumentPage>(`/documents?${params}`)
      .then((next) => {
        if (cancelled) return;
        setResult(next);
        setLoadedKey(requestKey);
        if (next.page !== page) setPage(next.page);
      })
      // Ошибку соединения показывает общий баннер приложения.
      .catch(() => !cancelled && setLoadedKey(requestKey));
    return () => {
      cancelled = true;
    };
    // requestKey собран из этих же значений, отдельно его не указываем.
  }, [page, pageSize, debouncedQuery, filter, typeFilter, lastUpdate]);

  const documents = result?.items || [];
  const total = result?.total || 0;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const loading = loadedKey !== requestKey || query !== debouncedQuery;
  const activeBatch = batches.find(
    (batch) =>
      !FINISHED_BATCH.includes(batch.status) && batch.done < batch.total,
  );
  const selectedForLawyer = [...selected.values()].filter(
    (document) => document.needs_lawyer,
  );
  const allOnPageSelected =
    documents.length > 0 && documents.every((doc) => selected.has(doc.id));

  function changeFilter(next: StatusFilter) {
    setFilter(next);
    setPage(1);
  }

  function resetFilters() {
    setQuery("");
    setFilter("all");
    setTypeFilter("all");
    setPage(1);
  }

  function toggleDocument(document: DocumentSummary) {
    setSelected((current) => {
      const next = new Map(current);
      if (next.has(document.id)) next.delete(document.id);
      else next.set(document.id, document);
      return next;
    });
  }

  function togglePage() {
    setSelected((current) => {
      const next = new Map(current);
      documents.forEach((document) => {
        if (allOnPageSelected) next.delete(document.id);
        else next.set(document.id, document);
      });
      return next;
    });
  }

  async function sendSelected() {
    const sent = await onSendToLawyer(
      selectedForLawyer.map((document) => document.id),
    );
    if (sent) setSelected(new Map());
  }

  async function startDemo() {
    setStartingDemo(true);
    try {
      const batch = await request<{ total: number }>("/batches/demo", {
        method: "POST",
      });
      notify(`Учебный пакет принят: ${batch.total} документов`);
      onRefresh();
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setStartingDemo(false);
    }
  }

  const filterTabs: { key: StatusFilter; name: string; count?: number }[] = [
    { key: "all", name: "Все", count: overview?.total },
    { key: "review", name: "На проверку", count: overview?.review },
    { key: "lawyer", name: "Для юриста", count: overview?.lawyer },
  ];
  if (overview?.errors || filter === "error")
    filterTabs.push({ key: "error", name: "Ошибки", count: overview?.errors });

  return (
    <>
      <PageHeader
        title="Реестр документов"
        section={{ index: "02", label: "Документы" }}
        description="Загрузка, проверка и выгрузка судебных документов"
        actions={
          <>
            <button
              className="button ghost"
              disabled={startingDemo || !!overview?.processing}
              onClick={() => void startDemo()}
              title="Загрузить 76 документов из учебного набора"
            >
              {startingDemo ? (
                <LoaderCircle size={16} className="spin" />
              ) : (
                <Play size={16} />
              )}
              Учебный пакет
            </button>
            <ExportMenu disabled={!overview?.processed} notify={notify} />
            <button className="button primary" onClick={onUpload}>
              <Plus size={18} />
              Добавить документы
            </button>
          </>
        }
      />

      <section className="stats-grid" aria-label="Сводка по документам">
        <StatCard
          title="Всего документов"
          value={overview?.total}
          detail={`${prettyNumber(overview?.pages ?? 0)} стр. PDF`}
          icon={Files}
        />
        <StatCard
          title="Обработано"
          value={overview?.processed}
          detail={
            overview?.total
              ? `${Math.round((overview.processed / overview.total) * 100)}% от загруженных`
              : undefined
          }
          icon={FileCheck2}
          tone="success"
        />
        <StatCard
          title="На проверку"
          value={overview?.review}
          detail="Есть спорные поля"
          icon={FileSearch}
          tone="warning"
          active={filter === "review"}
          onClick={() => changeFilter("review")}
        />
        <StatCard
          title="Для юриста"
          value={overview?.lawyer}
          detail={
            overview?.pending_lawyer
              ? `Не отправлено: ${overview.pending_lawyer}`
              : "Найдены фразы-маркеры"
          }
          icon={Scale}
          tone="violet"
          active={filter === "lawyer"}
          onClick={() => changeFilter("lawyer")}
        />
      </section>

      {overview?.processing && activeBatch && (
        <div className="progress-card" role="status">
          <LoaderCircle size={20} className="spin" />
          <div className="progress-card-text">
            <strong>Обрабатываем документы</strong>
            <span>
              {activeBatch.done} из {activeBatch.total}
            </span>
          </div>
          <progress
            value={activeBatch.done}
            max={activeBatch.total}
            aria-label="Прогресс обработки пакета"
          />
        </div>
      )}

      <section className="card registry" aria-label="Список документов">
        <div className="registry-toolbar">
          <div className="segmented" role="tablist" aria-label="Статус">
            {filterTabs.map((tab) => (
              <button
                key={tab.key}
                role="tab"
                aria-selected={filter === tab.key}
                onClick={() => changeFilter(tab.key)}
              >
                {tab.name}
                <span className="segmented-count">{tab.count ?? 0}</span>
              </button>
            ))}
          </div>
          <div className="registry-filters">
            <label className="search-field">
              <Search size={16} aria-hidden="true" />
              <input
                type="search"
                aria-label="Поиск по файлу, делу или должнику"
                placeholder="Файл, номер дела, должник или ИНН"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setPage(1);
                }}
              />
              {query && (
                <button
                  className="icon-button small"
                  onClick={() => setQuery("")}
                  aria-label="Очистить поиск"
                >
                  <X size={14} />
                </button>
              )}
            </label>
            <label className="select-field">
              <select
                aria-label="Тип документа"
                value={typeFilter}
                onChange={(event) => {
                  setTypeFilter(event.target.value);
                  setPage(1);
                }}
              >
                <option value="all">Все типы</option>
                {Object.keys(overview?.by_type || {})
                  .sort()
                  .map((type) => (
                    <option key={type} value={type}>
                      {typeLabel(type)}
                    </option>
                  ))}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </label>
            <button
              className="icon-button bordered"
              onClick={onRefresh}
              aria-label="Обновить реестр"
              title="Обновить реестр"
            >
              <RefreshCw size={16} />
            </button>
          </div>
        </div>

        {selected.size > 0 && (
          <div className="selection-bar" role="status">
            <span>
              Выбрано: <strong>{selected.size}</strong>
            </span>
            <button
              className="button primary small"
              disabled={!selectedForLawyer.length || sendingMail}
              onClick={() => void sendSelected()}
              title={
                selectedForLawyer.length
                  ? undefined
                  : "Среди выбранных нет документов для юриста"
              }
            >
              <Send size={14} />
              Направить юристу ({selectedForLawyer.length})
            </button>
            <button
              className="button ghost small"
              onClick={() => setSelected(new Map())}
            >
              Снять выбор
            </button>
          </div>
        )}

        {/* Пока грузится новая выборка, показываем прежнюю приглушённой — без скачков вёрстки. */}
        <div className={loading ? "is-stale" : undefined} aria-busy={loading}>
          {!result ? (
            loading ? (
              <Loading />
            ) : (
              <Empty icon={FolderOpen} title="Реестр не загрузился">
                <p>Проверьте соединение с сервером и обновите страницу.</p>
              </Empty>
            )
          ) : overview?.total === 0 ? (
            <Empty icon={FolderOpen} title="Документов пока нет">
              <p>
                Загрузите PDF или XML — текстовые и сканированные файлы, либо
                попробуйте учебный пакет.
              </p>
              <div className="empty-actions">
                <button className="button primary" onClick={onUpload}>
                  <Plus size={17} />
                  Добавить документы
                </button>
                <button
                  className="button secondary"
                  disabled={startingDemo}
                  onClick={() => void startDemo()}
                >
                  <Play size={15} />
                  Учебный пакет
                </button>
              </div>
            </Empty>
          ) : documents.length === 0 ? (
            <Empty icon={Search} title="Ничего не найдено">
              <p>Измените запрос или сбросьте фильтры.</p>
              <button className="button secondary" onClick={resetFilters}>
                Сбросить фильтры
              </button>
            </Empty>
          ) : (
            <>
              <div className="table-wrap">
                <table className="documents-table">
                  <thead>
                    <tr>
                      <th className="cell-check">
                        <input
                          type="checkbox"
                          aria-label="Выбрать все документы на странице"
                          checked={allOnPageSelected}
                          onChange={togglePage}
                        />
                      </th>
                      <th>Документ</th>
                      <th className="cell-type">Тип</th>
                      <th>Извлечено полей</th>
                      <th>Статус</th>
                      <th className="cell-lawyer">Юрист</th>
                      <th className="cell-open" aria-label="Открыть" />
                    </tr>
                  </thead>
                  <tbody>
                    {documents.map((document) => (
                      <DocumentRow
                        key={document.id}
                        document={document}
                        selected={selected.has(document.id)}
                        onToggle={() => toggleDocument(document)}
                        onOpen={() => onOpen(document.id)}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
              <footer className="table-footer">
                <span className="table-range" aria-live="polite">
                  {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)}{" "}
                  из {total}
                </span>
                <label className="page-size">
                  На странице
                  <select
                    aria-label="Документов на странице"
                    value={pageSize}
                    onChange={(event) => {
                      setPageSize(Number(event.target.value));
                      setPage(1);
                    }}
                  >
                    {PAGE_SIZES.map((size) => (
                      <option key={size} value={size}>
                        {size}
                      </option>
                    ))}
                  </select>
                </label>
                <Pagination
                  page={page}
                  pageCount={pageCount}
                  onChange={setPage}
                  label="Страницы реестра"
                />
              </footer>
            </>
          )}
        </div>
      </section>
    </>
  );
}

function DocumentRow({
  document,
  selected,
  onToggle,
  onOpen,
}: {
  document: DocumentSummary;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
}) {
  const expected = document.field_count + document.missing_count;
  const mailed =
    document.recipient_status === "local" ||
    document.recipient_status === "sent";
  return (
    <tr className={selected ? "selected" : ""} onClick={onOpen}>
      <td className="cell-check" onClick={(event) => event.stopPropagation()}>
        <input
          type="checkbox"
          checked={selected}
          aria-label={`Выбрать ${document.filename}`}
          onChange={onToggle}
        />
      </td>
      <td className="cell-document">
        <button
          className="document-name"
          onClick={(event) => {
            event.stopPropagation();
            onOpen();
          }}
        >
          <FileIcon
            filename={document.filename}
            type={document.document_type}
          />
          <span>
            <strong title={document.filename}>
              {shortFilename(document.filename)}
            </strong>
            <small>
              {isXml(document.filename) ? "XML" : "PDF"} ·{" "}
              {document.pages_count
                ? `${document.pages_count} стр.`
                : "в очереди"}{" "}
              · {prettyDate(document.created_at)}
            </small>
          </span>
        </button>
      </td>
      <td className="cell-type">{typeLabel(document.document_type)}</td>
      <td className="cell-fields">
        {expected > 0 ? (
          <span className="field-progress">
            <span>
              <strong>{document.field_count}</strong> из {expected}
            </span>
            <span className="field-progress-bar">
              <span
                style={{ width: `${(document.field_count / expected) * 100}%` }}
              />
            </span>
          </span>
        ) : (
          <span className="muted">—</span>
        )}
      </td>
      <td className="cell-status">
        <StatusBadge status={document.status} />
      </td>
      <td className="cell-lawyer">
        {document.needs_lawyer ? (
          <span
            className={`lawyer-mark ${mailed ? "mailed" : ""}`}
            title={
              mailed ? "Письмо юристу сформировано" : "Нужна работа юриста"
            }
          >
            {mailed ? <CheckCheck size={15} /> : <Scale size={15} />}
            <span className="lawyer-mark-label">
              {mailed ? "Отправлено" : "Юристу"}
            </span>
          </span>
        ) : (
          <span className="muted">—</span>
        )}
      </td>
      <td className="cell-open" aria-hidden="true">
        <ChevronRight size={17} />
      </td>
    </tr>
  );
}

function StatCard({
  title,
  value,
  detail,
  icon: Icon,
  tone = "primary",
  active = false,
  onClick,
}: {
  title: string;
  value?: number;
  detail?: string;
  icon: LucideIcon;
  tone?: "primary" | "success" | "warning" | "violet";
  active?: boolean;
  onClick?: () => void;
}) {
  const content = (
    <>
      <span className={`stat-icon tone-${tone}`}>
        <Icon size={18} strokeWidth={1.9} />
      </span>
      <span className="stat-title">{title}</span>
      <strong className="stat-value">
        {value === undefined ? "—" : prettyNumber(value)}
      </strong>
      {detail && <span className="stat-detail">{detail}</span>}
    </>
  );
  if (!onClick) return <div className="stat-card">{content}</div>;
  return (
    <button
      className={`stat-card interactive ${active ? "active" : ""}`}
      aria-pressed={active}
      onClick={onClick}
    >
      {content}
    </button>
  );
}

function ExportMenu({
  disabled,
  notify,
}: {
  disabled: boolean;
  notify: (message: string, error?: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function close(event: MouseEvent | KeyboardEvent) {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (
        event instanceof MouseEvent &&
        container.current?.contains(event.target as Node)
      )
        return;
      setOpen(false);
    }
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  async function exportResults(format: "xlsx" | "csv") {
    setOpen(false);
    setBusy(true);
    try {
      await download(
        `/export?format=${format}`,
        format === "xlsx" ? "ЭнергоДело.xlsx" : "ЭнергоДело-CSV.zip",
      );
      notify("Таблица результатов сформирована");
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="menu" ref={container}>
      <button
        className="button secondary"
        disabled={disabled || busy}
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="menu"
      >
        {busy ? (
          <LoaderCircle size={16} className="spin" />
        ) : (
          <ArrowDownToLine size={16} />
        )}
        Экспорт
        <ChevronDown size={14} />
      </button>
      {open && (
        <div className="menu-list" role="menu">
          <button role="menuitem" onClick={() => void exportResults("xlsx")}>
            <FileCheck2 size={16} />
            <span>
              Таблица Excel
              <small>XLSX по образцу</small>
            </span>
          </button>
          <button role="menuitem" onClick={() => void exportResults("csv")}>
            <Files size={16} />
            <span>
              Таблицы CSV
              <small>ZIP, кодировка UTF-8</small>
            </span>
          </button>
        </div>
      )}
    </div>
  );
}
