import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowUpRight,
  ChevronDown,
  FileCheck2,
  FlaskConical,
  Landmark,
  RefreshCw,
  Scale,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { request } from "./api";
import Pagination from "./Pagination";
import {
  Empty,
  Loading,
  PageHeader,
  messageOf,
  prettyDate,
  prettyNumber,
  shortFilename,
} from "./ui";
import type { DocumentSummary } from "./types";

type Metrics = {
  documents?: number;
  fields_total: number;
  exact_correct: number;
  normalized_correct: number;
  nonempty_expected: number;
  nonempty_correct: number;
  normalized_accuracy: number;
  exact_accuracy: number;
  nonempty_accuracy: number;
  populated_precision: number;
  unexpected_populated: number;
  missing_expected: number;
  per_field?: Record<string, Metrics>;
};
type Evaluation = {
  available: boolean;
  generated_at?: string;
  engine?: string;
  inference?: { model_calls?: number; model_failures?: number };
  dataset?: {
    documents: number;
    pdfs: number;
    xmls: number;
    pages: number;
    page_methods?: { text: number; ocr: number };
  };
  groups?: { ocr: Metrics; xml: Metrics };
  classification?: { accuracy: number; correct: number; total: number };
  triage?: {
    document_precision: number;
    document_recall: number;
    document_f1: number;
    true_positive: number;
    false_positive: number;
    false_negative: number;
    true_negative: number;
    positive_documents: number;
    negative_documents: number;
    marker_covered: number;
    marker_expected: number;
  };
  mismatches?: {
    file: string;
    field: string;
    expected: unknown;
    actual: unknown;
    group: string;
    normalized_equal?: boolean;
  }[];
  limitations?: string[];
};

const MISMATCHES_PER_PAGE = 12;
const PROFILES = [
  { value: "baseline", label: "Локальная обработка" },
  { value: "proxy-qwen", label: "Qwen3.6 35B-A3B" },
  { value: "proxy-qwen-122b", label: "Qwen3.5 122B-A10B" },
  { value: "proxy-qwen-397b", label: "Qwen3.5 397B-A17B" },
  { value: "proxy-gpt-oss", label: "GPT-OSS 120B" },
];

function percentage(value?: number) {
  return value == null
    ? "—"
    : `${(value * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 })}%`;
}

function displayValue(value: unknown) {
  if (value == null || value === "") return "∅";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export default function QualityView({
  onOpen,
}: {
  onOpen: (id: string) => void;
}) {
  const [report, setReport] = useState<Evaluation | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [group, setGroup] = useState<"ocr" | "xml">("ocr");
  const [mismatchPage, setMismatchPage] = useState(1);
  const [showFormatting, setShowFormatting] = useState(false);
  const [profile, setProfile] = useState("baseline");
  const reloadEpoch = useRef(0);

  const reload = useCallback(async () => {
    const epoch = ++reloadEpoch.current;
    setLoading(true);
    try {
      const [nextReport, nextDocuments] = await Promise.all([
        request<Evaluation>(`/evaluation?profile=${profile}`),
        request<DocumentSummary[]>("/documents"),
      ]);
      if (epoch !== reloadEpoch.current) return;
      setReport(nextReport);
      setDocuments(nextDocuments);
      setError("");
    } catch (e) {
      if (epoch === reloadEpoch.current) setError(messageOf(e));
    } finally {
      if (epoch === reloadEpoch.current) setLoading(false);
    }
  }, [profile]);

  useEffect(() => {
    void reload();
  }, [reload]);

  function saveReport() {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "ЭнергоДело-оценка-качества.json";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
  }

  const header = (
    <PageHeader
      title="Качество извлечения"
      section={{ index: "05.1", label: "Диагностика и исследования" }}
      description="Сверка результатов с эталонной разметкой учебного набора"
      actions={
        <>
          <label className="select-field">
            <select
              aria-label="Профиль обработки"
              value={profile}
              disabled={loading}
              onChange={(event) => {
                setProfile(event.target.value);
                setMismatchPage(1);
              }}
            >
              {PROFILES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </label>
          <button
            className="icon-button bordered"
            aria-label="Обновить отчёт"
            title="Обновить отчёт"
            disabled={loading}
            onClick={() => void reload()}
          >
            <RefreshCw size={16} className={loading ? "spin" : ""} />
          </button>
          <button
            className="button secondary"
            disabled={!report?.available}
            onClick={saveReport}
          >
            <ArrowDownToLine size={15} />
            Скачать JSON
          </button>
        </>
      }
    />
  );

  if (loading)
    return (
      <>
        {header}
        <Loading label="Загружаем отчёт…" />
      </>
    );

  if (error)
    return (
      <>
        {header}
        <div className="notice notice-danger" role="alert">
          <AlertCircle size={20} />
          <div>
            <strong>Отчёт недоступен</strong>
            <p>{error}</p>
          </div>
          <button
            className="button secondary small"
            onClick={() => void reload()}
          >
            Повторить
          </button>
        </div>
      </>
    );

  if (!report?.available)
    return (
      <>
        {header}
        <section className="card">
          <Empty icon={FlaskConical} title="Отчёта пока нет">
            <p>
              Запустите оценку по инструкции из README — здесь появятся метрики
              и расхождения с эталоном.
            </p>
            <button className="button secondary" onClick={() => void reload()}>
              <RefreshCw size={15} />
              Проверить снова
            </button>
          </Empty>
        </section>
      </>
    );

  const selectedGroup = report.groups?.[group];
  const triage = report.triage;
  const mismatches =
    report.mismatches?.filter(
      (item) => showFormatting || !item.normalized_equal,
    ) || [];
  const mismatchPages = Math.max(
    1,
    Math.ceil(mismatches.length / MISMATCHES_PER_PAGE),
  );
  const currentPage = Math.min(mismatchPage, mismatchPages);
  const pageItems = mismatches.slice(
    (currentPage - 1) * MISMATCHES_PER_PAGE,
    currentPage * MISMATCHES_PER_PAGE,
  );

  return (
    <>
      {header}
      <p className="report-meta">
        Отчёт от {prettyDate(report.generated_at)} ·{" "}
        {report.dataset?.documents ?? "—"} файлов ·{" "}
        {report.dataset?.pages ?? "—"} страниц
        {report.engine && <> · {report.engine}</>}
        {profile !== "baseline" && (
          <>
            {" "}
            · вызовов модели: {report.inference?.model_calls ?? "—"}, сбоев:{" "}
            {report.inference?.model_failures ?? "—"}
          </>
        )}
      </p>

      <section className="stats-grid stats-grid-3">
        <ScoreCard
          title="Поля судебных PDF"
          value={percentage(report.groups?.ocr.nonempty_accuracy)}
          note={`${report.groups?.ocr.nonempty_correct ?? 0} из ${report.groups?.ocr.nonempty_expected ?? 0} заполненных значений эталона`}
          icon={FileCheck2}
          tone="primary"
        />
        <ScoreCard
          title="Поля XML ФССП"
          value={percentage(report.groups?.xml.nonempty_accuracy)}
          note={`${report.groups?.xml.nonempty_correct ?? 0} из ${report.groups?.xml.nonempty_expected ?? 0} заполненных значений эталона`}
          icon={Landmark}
          tone="success"
        />
        <ScoreCard
          title="Отбор актов юристу"
          value={percentage(triage?.document_recall)}
          note={`Найдено ${triage?.true_positive ?? 0} из ${triage?.positive_documents ?? 0} актов эталона`}
          icon={Scale}
          tone="violet"
        />
      </section>

      <section className="card section">
        <h2 className="section-title">Классификация и отбор юристу</h2>
        <div className="metric-row">
          <Metric
            label="Точность классификации"
            value={percentage(report.classification?.accuracy)}
            note={`${report.classification?.correct ?? "—"} из ${report.classification?.total ?? "—"} файлов`}
          />
          <Metric
            label="Точность отбора"
            value={percentage(triage?.document_precision)}
            note={`Лишних направлений: ${triage?.false_positive ?? "—"}`}
          />
          <Metric
            label="F1 отбора"
            value={percentage(triage?.document_f1)}
            note={`Пропущено актов: ${triage?.false_negative ?? "—"}`}
          />
        </div>
      </section>

      <section className="card section">
        <div className="section-head">
          <h2 className="section-title">Точность по полям</h2>
          <div
            className="segmented"
            role="tablist"
            aria-label="Группа документов"
          >
            <button
              role="tab"
              aria-selected={group === "ocr"}
              onClick={() => setGroup("ocr")}
            >
              Судебные PDF
              <span className="segmented-count">
                {report.groups?.ocr.documents ?? 0}
              </span>
            </button>
            <button
              role="tab"
              aria-selected={group === "xml"}
              onClick={() => setGroup("xml")}
            >
              XML ФССП
              <span className="segmented-count">
                {report.groups?.xml.documents ?? 0}
              </span>
            </button>
          </div>
        </div>
        <div className="metric-row metric-row-4">
          <Metric
            label="Точное совпадение"
            value={percentage(selectedGroup?.exact_accuracy)}
          />
          <Metric
            label="С учётом нормализации"
            value={percentage(selectedGroup?.normalized_accuracy)}
          />
          <Metric
            label="Точность заполненных"
            value={percentage(selectedGroup?.populated_precision)}
          />
          <Metric
            label="Пропущено значений"
            value={String(selectedGroup?.missing_expected ?? "—")}
            note={`из ${prettyNumber(selectedGroup?.fields_total || 0)}`}
          />
        </div>
        <details className="disclosure">
          <summary>Результаты по каждому полю</summary>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Поле</th>
                  <th>Верно / ожидалось</th>
                  <th>Полнота</th>
                  <th>Точность заполненных</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(selectedGroup?.per_field || {}).map(
                  ([field, metric]) => (
                    <tr key={field}>
                      <td>{field}</td>
                      <td>
                        {metric.nonempty_correct} / {metric.nonempty_expected}
                      </td>
                      <td>
                        {metric.nonempty_expected
                          ? percentage(metric.nonempty_accuracy)
                          : "—"}
                      </td>
                      <td>{percentage(metric.populated_precision)}</td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>
        </details>
      </section>

      <section className="card section">
        <div className="section-head">
          <h2 className="section-title">
            Расхождения с эталоном{" "}
            <span className="segmented-count">{mismatches.length}</span>
          </h2>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={showFormatting}
              onChange={(event) => {
                setShowFormatting(event.target.checked);
                setMismatchPage(1);
              }}
            />
            Показывать различия в форматировании
          </label>
        </div>
        {mismatches.length ? (
          <>
            <div className="table-wrap">
              <table className="data-table mismatches">
                <thead>
                  <tr>
                    <th>Документ и поле</th>
                    <th>Эталон</th>
                    <th>Извлечено</th>
                  </tr>
                </thead>
                <tbody>
                  {pageItems.map((item, index) => {
                    const name = shortFilename(item.file);
                    const doc = documents.find(
                      (document) =>
                        document.filename === name ||
                        document.filename === item.file,
                    );
                    return (
                      <tr key={`${item.file}-${item.field}-${index}`}>
                        <td>
                          {doc && profile === "baseline" ? (
                            <button
                              className="link-button"
                              onClick={() => onOpen(doc.id)}
                            >
                              {name}
                              <ArrowUpRight size={13} />
                            </button>
                          ) : (
                            <span>{name}</span>
                          )}
                          <small>{item.field}</small>
                        </td>
                        <td>{displayValue(item.expected)}</td>
                        <td>
                          <span className={item.actual == null ? "muted" : ""}>
                            {displayValue(item.actual)}
                          </span>
                          {item.normalized_equal && (
                            <small>Совпадает после нормализации</small>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <footer className="table-footer">
              <span className="muted">∅ — значение отсутствует</span>
              <Pagination
                page={currentPage}
                pageCount={mismatchPages}
                onChange={setMismatchPage}
                label="Страницы расхождений"
              />
            </footer>
          </>
        ) : (
          <Empty icon={FileCheck2} title="Расхождений нет">
            <p>Все значения совпадают с эталоном.</p>
          </Empty>
        )}
      </section>

      {!!report.limitations?.length && (
        <details className="card disclosure limitations">
          <summary>Ограничения оценки</summary>
          <ul>
            {report.limitations.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function ScoreCard({
  title,
  value,
  note,
  icon: Icon,
  tone,
}: {
  title: string;
  value: string;
  note: string;
  icon: LucideIcon;
  tone: "primary" | "success" | "violet";
}) {
  return (
    <div className="stat-card">
      <span className={`stat-icon tone-${tone}`}>
        <Icon size={18} strokeWidth={1.9} />
      </span>
      <span className="stat-title">{title}</span>
      <strong className="stat-value">{value}</strong>
      <span className="stat-detail">{note}</span>
    </div>
  );
}

function Metric({
  label,
  value,
  note,
}: {
  label: string;
  value: string;
  note?: string;
}) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </div>
  );
}
