import { useCallback, useEffect, useMemo, useState } from "react";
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
  Play,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Send,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { download, request } from "./api";
import DocumentViewer from "./DocumentViewer";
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

const PAGE_INFO: Record<
  PageName,
  { label: string; title: string; description: string }
> = {
  registry: {
    label: "Рабочее пространство",
    title: "Реестр документов",
    description: "От входящего документа до проверенных данных.",
  },
  mail: {
    label: "Юридическая работа",
    title: "Почтовый ящик",
    description: "Судебные акты, отобранные для ответственного сотрудника.",
  },
  quality: {
    label: "Контроль результатов",
    title: "Качество извлечения",
    description: "Сверка с эталонными ответами и прозрачный разбор ошибок.",
  },
  settings: {
    label: "Система",
    title: "Среда обработки",
    description: "Конфигурация прототипа и доступные возможности.",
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
  const [uploadOpen, setUploadOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [query, setQuery] = useState("");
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
  const [pageSize, setPageSize] = useState(10);

  const notify = useCallback(
    (message: string, error = false) => setToast({ message, error }),
    [],
  );
  const refresh = useCallback(async () => {
    try {
      const [nextOverview, nextDocuments, nextBatches, nextMail] =
        await Promise.all([
          request<Overview>("/overview"),
          request<DocumentSummary[]>("/documents"),
          request<Batch[]>("/batches"),
          request<MailItem[]>("/outbox"),
        ]);
      setOverview(nextOverview);
      setDocuments(nextDocuments);
      setBatches(nextBatches);
      setMail(nextMail);
      setConnectionError("");
    } catch (error) {
      setConnectionError(messageOf(error));
    } finally {
      setInitialLoading(false);
    }
  }, []);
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
  const filtered = useMemo(
    () =>
      documents.filter((document) => {
        const matchesQuery =
          `${document.filename} ${typeLabel(document.document_type)}`
            .toLowerCase()
            .includes(query.toLowerCase());
        const matchesFilter =
          filter === "all" ||
          (filter === "lawyer"
            ? document.needs_lawyer
            : document.status === filter);
        return (
          matchesQuery &&
          matchesFilter &&
          (typeFilter === "all" || document.document_type === typeFilter)
        );
      }),
    [documents, query, filter, typeFilter],
  );
  const tablePageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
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
  const visibleDocuments = filtered.slice(
    (currentTablePage - 1) * pageSize,
    currentTablePage * pageSize,
  );
  const selectedLawyer = documents.filter(
    (document) => selected.has(document.id) && document.needs_lawyer,
  );
  const pendingLawyer = documents.filter(
    (document) =>
      document.needs_lawyer &&
      !["local", "sent", "sending", "uncertain"].includes(
        document.recipient_status || "",
      ),
  );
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
      await refresh();
    } catch (error) {
      notify(messageOf(error), true);
    } finally {
      setBusy(null);
    }
  }

  function toggleSelection(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  function toggleAll() {
    const all =
      visibleDocuments.length > 0 &&
      visibleDocuments.every((document) => selected.has(document.id));
    setSelected((current) => {
      const next = new Set(current);
      visibleDocuments.forEach((document) =>
        all ? next.delete(document.id) : next.add(document.id),
      );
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
            ЭнергоДело<small>ИНТЕЛЛЕКТУАЛЬНЫЙ ПОМОЩНИК</small>
          </span>
        </button>
        <div className="workspace-label">РАБОЧЕЕ ПРОСТРАНСТВО</div>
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
            className={view === "mail" ? "active" : ""}
            onClick={() => setView("mail")}
            title="Почтовый ящик"
          >
            <Mail size={19} />
            <span>Почтовый ящик</span>
            {pendingLawyer.length > 0 && <i className="nav-dot" />}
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
            <span className="local-card-icon">
              <ShieldCheck size={21} />
            </span>
            <strong>Локальный контур</strong>
            <p>
              Документы обрабатываются
              <br />
              на вашем устройстве.
            </p>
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
            <span className="team-avatar">Э</span>
            <div>
              <strong>Энергетика · хакатон</strong>
              <span>Рабочий прототип / v0.1.0</span>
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
              Локальный режим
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
              <div className="page-eyebrow">
                {view === "registry"
                  ? "ДОКУМЕНТЫ ПОД КОНТРОЛЕМ"
                  : PAGE_INFO[view].label.toUpperCase()}
              </div>
              <h1>{PAGE_INFO[view].title}</h1>
              <p>{PAGE_INFO[view].description}</p>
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
                  disabled={!pendingLawyer.length || busy === "mail"}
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
                  {pendingLawyer.length > 0 && (
                    <span className="button-counter">
                      {pendingLawyer.length}
                    </span>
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
                  detail="Данные извлечены и сохранены"
                  icon={FileCheck2}
                  color="green"
                />
                <MetricCard
                  title="Требуют проверки"
                  value={overview?.review}
                  detail="Пропуски и замечания к полям"
                  icon={FileSearch}
                  color="amber"
                  onClick={() => setFilter("review")}
                />
                <MetricCard
                  title="Для юриста"
                  value={overview?.lawyer}
                  detail="Выявлены фразы-маркеры"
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
                    <p>Классификация, извлечение полей и поиск фраз-маркеров</p>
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
                  <span className="demo-symbol">
                    <Sparkles size={21} strokeWidth={1.7} />
                  </span>
                  <div>
                    <strong>
                      {overview?.total
                        ? "Проверьте весь путь на учебном наборе"
                        : "Познакомьтесь с помощником на реальных примерах"}
                    </strong>
                    <p>Обезличенные PDF, сканы и XML из материалов хакатона</p>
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
                      {[
                        ...new Set(
                          documents.map((document) => document.document_type),
                        ),
                      ]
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
                {initialLoading ? (
                  <Loading />
                ) : documents.length === 0 ? (
                  <div className="registry-empty">
                    <Empty
                      icon={FolderOpen}
                      title="Первый документ — начало порядка"
                    >
                      <p>
                        Добавьте PDF или XML, и помощник соберёт сведения
                        <br />в таблицу, отметит пропуски и найдёт акты для
                        юриста.
                      </p>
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
                                      {document.filename}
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
                        {Math.min(currentTablePage * pageSize, filtered.length)}{" "}
                        из {filtered.length}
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
                <ShieldCheck size={15} />
                <span>
                  Каждое значение связано с источником. Сомнительные данные
                  остаются на проверке.
                </span>
                <button
                  className="text-button"
                  onClick={() => setView("quality")}
                >
                  Посмотреть качество
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </>
          )}
          {view === "mail" && (
            <MailView
              mail={mail}
              documents={pendingLawyer}
              busy={busy === "mail"}
              local={overview?.mail_mode !== "smtp"}
              onSend={() => void sendMail()}
              onOpen={setSelectedId}
              notify={notify}
            />
          )}
          {view === "quality" && <QualityView onOpen={setSelectedId} />}
          {view === "settings" && <SettingsView overview={overview} />}
        </main>
        <footer className="workspace-footer">
          <span>
            ЭнергоДело <i>·</i> ИИ-ассистенты для энергетики
          </span>
          <span>Человек принимает решение. Помощник готовит данные.</span>
        </footer>
      </div>
      {selectedId && (
        <DocumentViewer
          id={selectedId}
          onClose={closeDocument}
          onChange={documentChanged}
          notify={notify}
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
  detail: string;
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
      <p>{detail}</p>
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
