import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  FileCheck2,
  FileSearch,
  Files,
  FolderOpen,
  LayoutDashboard,
  LoaderCircle,
  Mail,
  MessageSquare,
  Play,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Send,
  Settings2,
  SlidersHorizontal,
  X,
  Zap,
} from "lucide-react";
import { download, request } from "./api";
import DocumentViewer from "./DocumentViewer";
import CopilotView from "./CopilotView";
import UploadDialog from "./UploadDialog";
import QualityView from "./QualityView";
import MailView from "./MailView";
import SettingsView from "./SettingsView";
import {
  Empty,
  FileIcon,
  Loading,
  StatusBadge,
  messageOf,
  prettyDate,
  prettyNumber,
  typeLabel,
} from "./ui";
import type {
  Batch,
  DocumentSummary,
  MailItem,
  Overview,
  PageName,
} from "./types";

const PAGE_INFO: Record<PageName, { label: string; title: string }> = {
  copilot: { label: "Работа с документами", title: "Помощник" },
  registry: {
    label: "Рабочее пространство",
    title: "Реестр документов",
  },
  mail: {
    label: "Юридическая работа",
    title: "Почтовый ящик",
  },
  quality: {
    label: "Контроль результатов",
    title: "Качество извлечения",
  },
  settings: {
    label: "Система",
    title: "Среда обработки",
  },
};

export default function App() {
  const [view, setView] = useState<PageName>("registry");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [mail, setMail] = useState<MailItem[]>([]);
  const [connectionError, setConnectionError] = useState("");
  const [initialLoading, setInitialLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [copilotDocumentId, setCopilotDocumentId] = useState<string | null>(
    null,
  );
  const [uploadOpen, setUploadOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query), 250);
    return () => window.clearTimeout(timer);
  }, [query]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view]);
  const [filter, setFilter] = useState<
    "all" | "review" | "lawyer" | "ready" | "error"
  >("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [toast, setToast] = useState<{
    message: string;
    error: boolean;
  } | null>(null);
  const [tablePage, setTablePage] = useState(1);
  const [documentTotal, setDocumentTotal] = useState(0);
  const [loadedRegistryKey, setLoadedRegistryKey] = useState("");
  const selectedRecords = useRef(new Map<string, DocumentSummary>());
  const [pageSize, setPageSize] = useState(10);
  const registryKey = JSON.stringify([
    tablePage,
    pageSize,
    debouncedQuery,
    filter,
    typeFilter,
  ]);

  const notify = useCallback(
    (message: string, error = false) => setToast({ message, error }),
    [],
  );
  const refreshEpoch = useRef(0);
  const refresh = useCallback(async () => {
    const epoch = ++refreshEpoch.current;
    try {
      const [nextOverview, nextDocuments, nextBatches, nextMail] =
        await Promise.all([
          request<Overview>("/overview"),
          request<{ items: DocumentSummary[]; total: number; page: number }>(
            `/documents?${new URLSearchParams({ page: String(tablePage), page_size: String(pageSize), query: debouncedQuery, status: filter, document_type: typeFilter })}`,
          ),
          request<Batch[]>("/batches"),
          request<MailItem[]>("/outbox"),
        ]);
      if (epoch !== refreshEpoch.current) return;
      setOverview(nextOverview);
      setDocuments(nextDocuments.items);
      setDocumentTotal(nextDocuments.total);
      setTablePage(nextDocuments.page);
      setLoadedRegistryKey(
        JSON.stringify([
          nextDocuments.page,
          pageSize,
          debouncedQuery,
          filter,
          typeFilter,
        ]),
      );
      nextDocuments.items.forEach((doc) => {
        if (selectedRecords.current.has(doc.id))
          selectedRecords.current.set(doc.id, doc);
      });
      setBatches(nextBatches);
      setMail(nextMail);
      setConnectionError("");
    } catch (error) {
      if (epoch === refreshEpoch.current) setConnectionError(messageOf(error));
    } finally {
      setInitialLoading(false);
    }
  }, [tablePage, pageSize, debouncedQuery, filter, typeFilter]);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(
      () => void refresh(),
      overview?.processing ? 1800 : 8000,
    );
    return () => window.clearInterval(timer);
  }, [refresh, overview?.processing]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 6500);
    return () => window.clearTimeout(timer);
  }, [toast]);
  useEffect(() => setTablePage(1), [query, filter, typeFilter, pageSize]);

  const closeDocument = useCallback(() => setSelectedId(null), []);
  const closeUpload = useCallback(() => setUploadOpen(false), []);
  const documentChanged = useCallback(() => {
    void refresh();
  }, [refresh]);
  const filtered = documents;
  const tablePageCount = Math.max(1, Math.ceil(documentTotal / pageSize));
  const currentTablePage = Math.min(tablePage, tablePageCount);
  useEffect(() => {
    setTablePage((current) => Math.min(current, tablePageCount));
  }, [tablePageCount]);
  const pageNumbers = Array.from(
    { length: tablePageCount },
    (_, index) => index + 1,
  ).filter(
    (page) =>
      tablePageCount <= 7 ||
      page === 1 ||
      page === tablePageCount ||
      Math.abs(page - currentTablePage) <= 1,
  );
  const visibleDocuments = filtered;
  const selectedLawyer = [...selected]
    .map((id) => selectedRecords.current.get(id))
    .filter((doc): doc is DocumentSummary => !!doc?.needs_lawyer);
  const pendingLawyerCount = overview?.pending_lawyer || 0;
  const activeBatch = batches.find(
    (batch) =>
      !["completed", "done", "error", "failed"].includes(batch.status) &&
      batch.done < batch.total,
  );

  async function startDemo() {
    setBusy("demo");
    try {
      const batch = await request<{ id: string; total: number }>(
        "/batches/demo",
        { method: "POST" },
      );
      notify(`Учебный пакет принят: ${batch.total} документов`);
      await refresh();
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setBusy(null);
    }
  }

  async function exportResults(format: "xlsx" | "csv") {
    setExportOpen(false);
    setBusy("export");
    try {
      await download(
        `/export?format=${format}`,
        format === "xlsx" ? "ЭнергоДело.xlsx" : "ЭнергоДело-CSV.zip",
      );
      notify("Таблица результатов сформирована");
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setBusy(null);
    }
  }

  async function sendMail(ids?: string[]) {
    setBusy("mail");
    try {
      const result = await request<{
        sent: number;
        skipped: number;
        errors: unknown[] | number;
      }>("/outbox/send", {
        method: "POST",
        body: JSON.stringify(ids ? { document_ids: ids } : {}),
      });
      const errors = Array.isArray(result.errors)
        ? result.errors.length
        : Number(result.errors || 0);
      notify(
        `Писем сформировано: ${result.sent}${result.skipped ? `. Уже отправлено: ${result.skipped}` : ""}${errors ? `. Ошибок: ${errors}` : ""}`,
        errors > 0,
      );
      setSelected(new Set());
      selectedRecords.current.clear();
      await refresh();
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setBusy(null);
    }
  }

  function toggleSelection(id: string) {
    const doc = documents.find((item) => item.id === id);
    if (doc) selectedRecords.current.set(id, doc);
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) {
        next.delete(id);
        selectedRecords.current.delete(id);
      } else next.add(id);
      return next;
    });
  }
  function toggleAll() {
    const all =
      visibleDocuments.length > 0 &&
      visibleDocuments.every((document) => selected.has(document.id));
    setSelected((current) => {
      const next = new Set(current);
      visibleDocuments.forEach((document) => {
        selectedRecords.current.set(document.id, document);
        if (all) {
          next.delete(document.id);
          selectedRecords.current.delete(document.id);
        } else next.add(document.id);
      });
      return next;
    });
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button
          className="brand"
          onClick={() => setView("registry")}
          aria-label="ЭнергоДело — главная"
        >
          <span className="brand-mark">
            <Zap size={25} strokeWidth={1.7} fill="currentColor" />
          </span>
          <span>
            ЭнергоДело<small>СУДЕБНЫЕ ДОКУМЕНТЫ</small>
          </span>
        </button>
        <nav className="main-nav" aria-label="Основная навигация">
          <button
            className={view === "registry" ? "active" : ""}
            onClick={() => setView("registry")}
            title="Реестр документов"
          >
            <LayoutDashboard size={19} />
            <span>Реестр документов</span>
            {overview && overview.total > 0 && <b>{overview.total}</b>}
          </button>
          <button
            className={view === "copilot" ? "active" : ""}
            onClick={() => setView("copilot")}
          >
            <MessageSquare size={18} />
            Помощник
          </button>
          <button
            className={view === "mail" ? "active" : ""}
            onClick={() => setView("mail")}
            title="Почтовый ящик"
          >
            <Mail size={19} />
            <span>Почтовый ящик</span>
            {pendingLawyerCount > 0 && <i className="nav-dot" />}
          </button>
          <button
            className={view === "quality" ? "active" : ""}
            onClick={() => setView("quality")}
            title="Качество извлечения"
          >
            <Activity size={19} />
            <span>Качество извлечения</span>
          </button>
          <button
            className={view === "settings" ? "active" : ""}
            onClick={() => setView("settings")}
            title="Среда обработки"
          >
            <Settings2 size={19} />
            <span>Среда обработки</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="local-card">
            <strong>
              {overview?.model.provider && overview.model.provider !== "local"
                ? "OCR + API модели"
                : "Локальный контур"}
            </strong>
            <span className="local-state">
              <i />
              {overview?.processing
                ? "Идёт обработка"
                : connectionError
                  ? "Сервис недоступен"
                  : "Готов к работе"}
            </span>
          </div>
          <div className="sidebar-footer">
            <div>
              <strong>ЭнергоДело</strong>
              <span>Версия 0.1.0</span>
            </div>
          </div>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumbs">
            ЭнергоДело <ChevronRight size={13} />
            <span>{PAGE_INFO[view].label}</span>
          </div>
          <div className="topbar-right">
            <span className="environment">
              <span />
              {overview?.model.provider && overview.model.provider !== "local"
                ? "Модель через API"
                : "Локальный режим"}
            </span>
            <span className="topbar-divider" />
            <button
              className="icon-button"
              aria-label="Информация о прототипе"
              title="Информация о прототипе"
              onClick={() => setView("settings")}
            >
              <CircleHelp size={18} />
            </button>
            <span className="user-avatar" title="Рабочее место оператора">
              ОП
            </span>
          </div>
        </header>
        <main>
          <div className="page-heading">
            <div>
              <h1>{PAGE_INFO[view].title}</h1>
            </div>
            <div className="heading-actions">
              {view === "registry" && (
                <>
                  <div className="export-control">
                    <button
                      className="button secondary"
                      disabled={!overview?.processed || busy === "export"}
                      onClick={() => setExportOpen(!exportOpen)}
                      aria-expanded={exportOpen}
                    >
                      {busy === "export" ? (
                        <LoaderCircle size={16} className="spin" />
                      ) : (
                        <ArrowDownToLine size={16} />
                      )}
                      Экспорт
                      <ChevronDown size={14} />
                    </button>
                    {exportOpen && (
                      <>
                        <button
                          className="menu-dismiss"
                          aria-label="Закрыть меню экспорта"
                          onClick={() => setExportOpen(false)}
                        />
                        <div className="dropdown-menu">
                          <button onClick={() => void exportResults("xlsx")}>
                            <FileCheck2 size={16} />
                            <span>
                              Таблица Excel<small>XLSX · по образцу</small>
                            </span>
                          </button>
                          <button onClick={() => void exportResults("csv")}>
                            <Files size={16} />
                            <span>
                              Таблицы CSV<small>ZIP · UTF-8</small>
                            </span>
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                  <button
                    className="button primary"
                    onClick={() => setUploadOpen(true)}
                  >
                    <Plus size={18} />
                    Добавить документы
                  </button>
                </>
              )}
              {view === "mail" && (
                <button
                  className="button primary"
                  disabled={!pendingLawyerCount || busy === "mail"}
                  onClick={() => void sendMail()}
                >
                  {busy === "mail" ? (
                    <LoaderCircle size={17} className="spin" />
                  ) : (
                    <Send size={17} />
                  )}
                  {overview?.mail_mode === "smtp"
                    ? "Отправить юристу"
                    : "Сформировать письма"}
                  {pendingLawyerCount > 0 && (
                    <span className="button-counter">{pendingLawyerCount}</span>
                  )}
                </button>
              )}
            </div>
          </div>
          {connectionError && (
            <div className="notice danger connection-notice" role="alert">
              <AlertCircle size={19} />
              <div>
                <strong>Нет соединения с сервисом обработки</strong>
                <p>{connectionError}. Убедитесь, что backend запущен.</p>
              </div>
              <button
                className="button secondary"
                onClick={() => void refresh()}
              >
                <RefreshCw size={15} />
                Повторить
              </button>
            </div>
          )}
          {view === "registry" && (
            <>
              <section className="stats-grid" aria-label="Сводка по документам">
                <MetricCard
                  title="Всего документов"
                  value={overview?.total}
                  detail={`${overview?.pages ?? 0} страниц PDF`}
                  icon={Files}
                />
                <MetricCard
                  title="Обработано"
                  value={overview?.processed}
                  icon={FileCheck2}
                  color="green"
                />
                <MetricCard
                  title="Требуют проверки"
                  value={overview?.review}
                  icon={FileSearch}
                  color="amber"
                  onClick={() => setFilter("review")}
                />
                <MetricCard
                  title="Для юриста"
                  value={overview?.lawyer}
                  icon={Scale}
                  color="purple"
                  onClick={() => setFilter("lawyer")}
                />
              </section>
              {overview?.processing && activeBatch ? (
                <div className="processing-banner">
                  <span className="processing-symbol">
                    <LoaderCircle size={20} className="spin" />
                  </span>
                  <div>
                    <strong>Обрабатываем документы</strong>
                  </div>
                  <div className="batch-progress">
                    <span>
                      {activeBatch.done}{" "}
                      <span className="muted">из {activeBatch.total}</span>
                    </span>
                    <progress
                      value={activeBatch.done}
                      max={activeBatch.total}
                      aria-label="Обработка пакета"
                    />
                  </div>
                </div>
              ) : (
                <div className="demo-banner">
                  <div>
                    <strong>
                      {overview?.total ? "Учебный пакет" : "Учебный пакет"}
                    </strong>
                    <p>76 документов</p>
                  </div>
                  <button
                    className="text-button"
                    disabled={busy === "demo" || !!overview?.processing}
                    onClick={() => void startDemo()}
                  >
                    {busy === "demo" ? (
                      <LoaderCircle size={15} className="spin" />
                    ) : (
                      <Play size={14} />
                    )}
                    Запустить демо
                    <ArrowRight size={16} />
                  </button>
                </div>
              )}
              <section
                className="registry-panel"
                aria-label="Список документов"
              >
                <div className="registry-header">
                  <div
                    className="filter-tabs"
                    role="tablist"
                    aria-label="Фильтр документов"
                  >
                    {(
                      [
                        {
                          key: "all",
                          name: "Все документы",
                          count: overview?.total,
                        },
                        {
                          key: "review",
                          name: "На проверку",
                          count: overview?.review,
                        },
                        {
                          key: "lawyer",
                          name: "Для юриста",
                          count: overview?.lawyer,
                        },
                      ] as const
                    ).map((item) => (
                      <button
                        role="tab"
                        aria-selected={filter === item.key}
                        className={filter === item.key ? "active" : ""}
                        key={item.key}
                        onClick={() => setFilter(item.key)}
                      >
                        {item.name}
                        <span>{item.count ?? 0}</span>
                      </button>
                    ))}
                  </div>
                  <button
                    className="icon-button refresh-button"
                    onClick={() => void refresh()}
                    aria-label="Обновить реестр"
                    title="Обновить реестр"
                  >
                    <RefreshCw size={16} />
                  </button>
                </div>
                <div className="registry-toolbar">
                  <div className="search-field">
                    <Search size={17} />
                    <input
                      aria-label="Поиск по названию документа"
                      placeholder="Поиск по названию документа…"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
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
                  </div>
                  <label className="type-select">
                    <SlidersHorizontal size={15} />
                    <select
                      aria-label="Тип документа"
                      value={typeFilter}
                      onChange={(event) => setTypeFilter(event.target.value)}
                    >
                      <option value="all">Все типы</option>
                      {[...new Set(Object.keys(overview?.by_type || {}))]
                        .sort()
                        .map((type) => (
                          <option key={type} value={type}>
                            {typeLabel(type)}
                          </option>
                        ))}
                    </select>
                    <ChevronDown size={14} />
                  </label>
                  {selected.size > 0 && (
                    <button
                      className="button small-button secondary selected-send"
                      disabled={!selectedLawyer.length || busy === "mail"}
                      onClick={() =>
                        void sendMail(
                          selectedLawyer.map((document) => document.id),
                        )
                      }
                    >
                      <Send size={14} />
                      Юристу ({selectedLawyer.length})
                    </button>
                  )}
                </div>
                {initialLoading ||
                loadedRegistryKey !== registryKey ||
                query !== debouncedQuery ? (
                  <Loading />
                ) : overview?.total === 0 ? (
                  <div className="registry-empty">
                    <Empty icon={FolderOpen} title="Нет документов">
                      <p>Загрузите PDF или XML.</p>
                      <button
                        className="button primary"
                        onClick={() => setUploadOpen(true)}
                      >
                        <Plus size={17} />
                        Добавить документы
                      </button>
                      <span className="empty-formats">
                        PDF с текстом · Сканированные PDF · XML ФССП
                      </span>
                    </Empty>
                  </div>
                ) : filtered.length === 0 ? (
                  <Empty icon={Search} title="Документы не найдены">
                    <p>Измените поисковый запрос или параметры фильтра.</p>
                    <button
                      className="button secondary"
                      onClick={() => {
                        setQuery("");
                        setFilter("all");
                        setTypeFilter("all");
                      }}
                    >
                      Сбросить фильтры
                    </button>
                  </Empty>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table className="documents-table">
                        <thead>
                          <tr>
                            <th className="checkbox-cell">
                              <input
                                type="checkbox"
                                aria-label="Выбрать все документы на странице"
                                checked={
                                  visibleDocuments.length > 0 &&
                                  visibleDocuments.every((document) =>
                                    selected.has(document.id),
                                  )
                                }
                                onChange={toggleAll}
                              />
                            </th>
                            <th>Документ</th>
                            <th>Тип документа</th>
                            <th>Извлечено</th>
                            <th>Статус</th>
                            <th className="lawyer-column">Юрист</th>
                            <th aria-label="Открыть документ" />
                          </tr>
                        </thead>
                        <tbody>
                          {visibleDocuments.map((document) => (
                            <tr
                              key={document.id}
                              className={
                                selected.has(document.id) ? "selected-row" : ""
                              }
                            >
                              <td className="checkbox-cell">
                                <input
                                  type="checkbox"
                                  checked={selected.has(document.id)}
                                  aria-label={`Выбрать ${document.filename}`}
                                  onChange={() => toggleSelection(document.id)}
                                />
                              </td>
                              <td className="filename-cell">
                                <button
                                  className="document-name-button"
                                  onClick={() => setSelectedId(document.id)}
                                >
                                  <FileIcon
                                    filename={document.filename}
                                    type={document.document_type}
                                  />
                                  <span>
                                    <strong title={document.filename}>
                                      {document.filename.split("/").at(-1)}
                                    </strong>
                                    <small>
                                      {document.filename
                                        .toLowerCase()
                                        .endsWith(".xml")
                                        ? "XML"
                                        : "PDF"}
                                      <i>·</i>
                                      {document.pages_count
                                        ? `${document.pages_count} стр.`
                                        : "В очереди"}
                                      <i>·</i>
                                      {prettyDate(document.created_at)}
                                    </small>
                                  </span>
                                </button>
                              </td>
                              <td>
                                <span className="document-type">
                                  {typeLabel(document.document_type)}
                                </span>
                              </td>
                              <td>
                                <div className="field-count">
                                  {document.field_count +
                                    document.missing_count >
                                  0 ? (
                                    <>
                                      <strong>{document.field_count}</strong>
                                      <span>
                                        {" "}
                                        /{" "}
                                        {document.field_count +
                                          document.missing_count}
                                      </span>
                                      <div className="field-mini-progress">
                                        <span
                                          style={{
                                            width: `${Math.max(0, (document.field_count / (document.field_count + document.missing_count)) * 100)}%`,
                                          }}
                                        />
                                      </div>
                                    </>
                                  ) : (
                                    <span className="muted">—</span>
                                  )}
                                </div>
                              </td>
                              <td>
                                <StatusBadge status={document.status} />
                              </td>
                              <td className="lawyer-column">
                                {document.needs_lawyer ? (
                                  <span
                                    className={`lawyer-indicator ${document.recipient_status === "local" || document.recipient_status === "sent" ? "mailed" : ""}`}
                                    title={
                                      document.recipient_status === "local" ||
                                      document.recipient_status === "sent"
                                        ? "Письмо сформировано"
                                        : "Требуется работа юриста"
                                    }
                                  >
                                    {document.recipient_status === "local" ||
                                    document.recipient_status === "sent" ? (
                                      <CheckCheck size={16} />
                                    ) : (
                                      <Scale size={16} />
                                    )}
                                  </span>
                                ) : (
                                  <span className="muted">—</span>
                                )}
                              </td>
                              <td>
                                <button
                                  className="icon-button"
                                  aria-label={`Открыть ${document.filename}`}
                                  onClick={() => setSelectedId(document.id)}
                                >
                                  <ChevronRight size={17} />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <footer className="table-footer">
                      <span
                        className="table-range"
                        role="status"
                        aria-live="polite"
                      >
                        {selected.size ? `Выбрано: ${selected.size} · ` : ""}
                        Показано {(currentTablePage - 1) * pageSize + 1}–
                        {Math.min(currentTablePage * pageSize, documentTotal)}{" "}
                        из {documentTotal}
                      </span>
                      <label className="page-size-select">
                        На странице
                        <select
                          aria-label="Документов на странице"
                          value={pageSize}
                          onChange={(event) =>
                            setPageSize(Number(event.target.value))
                          }
                        >
                          {[10, 20, 50].map((size) => (
                            <option key={size} value={size}>
                              {size}
                            </option>
                          ))}
                        </select>
                      </label>
                      <nav
                        className="table-pagination"
                        aria-label="Страницы документов"
                      >
                        <button
                          aria-label="Предыдущая страница документов"
                          disabled={currentTablePage <= 1}
                          onClick={() => setTablePage(currentTablePage - 1)}
                        >
                          <ChevronLeft size={15} />
                        </button>
                        {pageNumbers.map((page, index) => (
                          <span className="pagination-item" key={page}>
                            {index > 0 && page - pageNumbers[index - 1] > 1 && (
                              <span
                                className="pagination-gap"
                                aria-hidden="true"
                              >
                                …
                              </span>
                            )}
                            <button
                              aria-label={`Страница ${page}`}
                              aria-current={
                                page === currentTablePage ? "page" : undefined
                              }
                              onClick={() => setTablePage(page)}
                            >
                              {page}
                            </button>
                          </span>
                        ))}
                        <button
                          aria-label="Следующая страница документов"
                          disabled={currentTablePage >= tablePageCount}
                          onClick={() => setTablePage(currentTablePage + 1)}
                        >
                          <ChevronRight size={15} />
                        </button>
                      </nav>
                    </footer>
                  </>
                )}
              </section>
              <div className="registry-footnote">
                <button
                  className="text-button"
                  onClick={() => setView("quality")}
                >
                  Метрики
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </>
          )}
          {view === "mail" && (
            <MailView
              mail={mail}
              pendingCount={pendingLawyerCount}
              busy={busy === "mail"}
              local={overview?.mail_mode !== "smtp"}
              onSend={() => void sendMail()}
              onOpen={setSelectedId}
              notify={notify}
            />
          )}
          {view === "quality" && <QualityView onOpen={setSelectedId} />}
          {view === "settings" && <SettingsView overview={overview} />}
          {view === "copilot" && (
            <CopilotView
              initialDocumentId={copilotDocumentId}
              onOpen={setSelectedId}
              onMail={() => setView("mail")}
            />
          )}
        </main>
      </div>
      {selectedId && (
        <DocumentViewer
          id={selectedId}
          onClose={closeDocument}
          onChange={documentChanged}
          notify={notify}
          onCopilot={() => {
            setCopilotDocumentId(selectedId);
            setSelectedId(null);
            setView("copilot");
          }}
        />
      )}
      {uploadOpen && (
        <UploadDialog
          onClose={closeUpload}
          onUploaded={documentChanged}
          notify={notify}
        />
      )}
      {toast && (
        <div
          className={`toast ${toast.error ? "error" : ""}`}
          role={toast.error ? "alert" : "status"}
        >
          {toast.error ? <AlertCircle size={18} /> : <Check size={18} />}
          <span>{toast.message}</span>
          <button
            className="icon-button small"
            onClick={() => setToast(null)}
            aria-label="Закрыть уведомление"
          >
            <X size={15} />
          </button>
        </div>
      )}
    </div>
  );
}

function MetricCard({
  title,
  value,
  detail,
  icon: Icon,
  color = "blue",
  onClick,
}: {
  title: string;
  value?: number;
  detail?: string;
  icon: typeof Files;
  color?: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      <div className="metric-title">
        <span>{title}</span>
        <span className={`metric-icon ${color}`}>
          <Icon size={19} strokeWidth={1.7} />
        </span>
      </div>
      <div className="metric-value">
        {value === undefined ? "—" : prettyNumber(value)}
        {onClick && <ArrowUpRight size={16} />}
      </div>
      {detail && <p>{detail}</p>}
    </>
  );
  return onClick ? (
    <button
      className={`metric-card metric-${color} metric-interactive`}
      onClick={onClick}
    >
      {content}
    </button>
  ) : (
    <div className={`metric-card metric-${color}`}>{content}</div>
  );
}
