import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowDownToLine,
  ChevronRight,
  FileCheck2,
  FlaskConical,
  RefreshCw,
  Scale,
} from "lucide-react";
import { request } from "./api";
import { Empty, Loading, messageOf, prettyDate, prettyNumber } from "./ui";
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

function percentage(value?: number) {
  return value == null
    ? "—"
    : `${(value * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 })}%`;
}
function displayValue(value: unknown) {
  return value == null || value === ""
    ? "∅"
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);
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
  const [showAll, setShowAll] = useState(false);
  const [profile, setProfile] = useState("baseline");
  const refreshEpoch = useRef(0);
  const reload = useCallback(async () => {
    const epoch = ++refreshEpoch.current;
    setLoading(true);
    try {
      const [nextReport, nextDocuments] = await Promise.all([
        request<Evaluation>(`/evaluation?profile=${profile}`),
        request<DocumentSummary[]>("/documents"),
      ]);
      if (epoch !== refreshEpoch.current) return;
      setReport(nextReport);
      setDocuments(nextDocuments);
      setError("");
    } catch (e) {
      if (epoch === refreshEpoch.current) setError(messageOf(e));
    } finally {
      if (epoch === refreshEpoch.current) setLoading(false);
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
  const profileSelector = (
    <select
      className="report-select"
      aria-label="Оценочный профиль"
      value={profile}
      disabled={loading}
      onChange={(event) => {
        setLoading(true);
        setProfile(event.target.value);
        setMismatchPage(1);
      }}
    >
      <option value="baseline">Локальный baseline</option>
      <option value="proxy-qwen">Qwen · исходный прогон</option>
      <option value="proxy-gpt-oss">GPT-OSS · исходный прогон</option>
    </select>
  );
  if (loading)
    return (
      <div>
        {profileSelector}
        <Loading label="Загружаем отчёт оценки…" />
      </div>
    );
  if (error)
    return (
      <div className="notice danger">
        {profileSelector}
        <AlertCircle size={20} />
        <div>
          <strong>Отчёт недоступен</strong>
          <p>{error}</p>
        </div>
        <button className="button secondary" onClick={() => void reload()}>
          Повторить
        </button>
      </div>
    );
  if (!report?.available)
    return (
      <section className="quality-panel">
        {profileSelector}
        <Empty icon={FlaskConical} title="Оценка ещё не выполнена">
          <p>
            Запустите локальный оценщик по инструкции в README. Здесь появятся
            метрики, сверка полей и список расхождений с эталоном.
          </p>
          <button className="button secondary" onClick={() => void reload()}>
            <RefreshCw size={15} />
            Проверить отчёт
          </button>
        </Empty>
      </section>
    );
  const selectedGroup = report.groups?.[group];
  const mismatches =
    report.mismatches?.filter((item) => showAll || !item.normalized_equal) ||
    [];
  const mismatchPages = Math.max(1, Math.ceil(mismatches.length / 12));
  const currentPage = Math.min(mismatchPage, mismatchPages);
  const triage = report.triage;
  return (
    <div className="quality-view">
      <div className="quality-actions">
        <p>
          Отчёт от {prettyDate(report.generated_at)} ·{" "}
          {report.dataset?.documents ?? "—"} файлов ·{" "}
          {report.dataset?.pages ?? "—"} страниц
          {" · Профиль отчёта: "}
          {report.engine || "не указан"}
          {profile !== "baseline" && (
            <>
              <br />
              До обновления контракта 1.2 · вызовов API:{" "}
              {report.inference?.model_calls ?? "—"}
              {" · сбоев: "}
              {report.inference?.model_failures ?? "—"}
            </>
          )}
        </p>
        <div className="heading-actions" style={{ marginTop: 0 }}>
          {profileSelector}
          <button
            className="icon-button"
            aria-label="Обновить отчёт"
            title="Обновить отчёт"
            disabled={loading}
            onClick={() => void reload()}
          >
            <RefreshCw size={16} className={loading ? "spin" : ""} />
          </button>
          <button className="button secondary" onClick={saveReport}>
            <ArrowDownToLine size={15} />
            Скачать отчёт
          </button>
        </div>
      </div>
      <div className="notice info">
        <FlaskConical size={22} />
        <div>
          <strong>Проверка на открытом учебном наборе</strong>
          <p>
            Эти документы использовались при разработке. Результат показывает
            покрытие примеров и ошибки прототипа; качество на новых документах
            требует отдельной оценки.
          </p>
        </div>
      </div>
      <section className="quality-stats">
        <Score
          title="Поля судебных PDF"
          value={percentage(report.groups?.ocr.nonempty_accuracy)}
          icon={FileCheck2}
          note={`${report.groups?.ocr.nonempty_correct ?? 0} из ${report.groups?.ocr.nonempty_expected ?? 0} непустых эталонных значений`}
        />
        <Score
          title="Поля XML ФССП"
          value={percentage(report.groups?.xml.nonempty_accuracy)}
          icon={Activity}
          note={`${report.groups?.xml.nonempty_correct ?? 0} из ${report.groups?.xml.nonempty_expected ?? 0} непустых эталонных значений`}
        />
        <Score
          title="Отбор актов для юриста"
          value={percentage(triage?.document_recall)}
          icon={Scale}
          note={`Полнота отбора · ${triage?.true_positive ?? 0} из ${triage?.positive_documents ?? 0} эталонных актов`}
        />
      </section>
      <section className="quality-panel">
        <div className="panel-title">
          <h2>Классификация и юридический отбор</h2>
          <span className="muted">Метрики по документам</span>
        </div>
        <div className="quality-metric-grid">
          <div>
            <span>Точность классификации</span>
            <strong>{percentage(report.classification?.accuracy)}</strong>
            <small>
              {report.classification?.correct} из {report.classification?.total}{" "}
              файлов
            </small>
          </div>
          <div>
            <span>Точность отбора юристу</span>
            <strong>{percentage(triage?.document_precision)}</strong>
            <small>Ложных направлений: {triage?.false_positive ?? "—"}</small>
          </div>
          <div>
            <span>F1 юридического отбора</span>
            <strong>{percentage(triage?.document_f1)}</strong>
            <small>Пропущенных актов: {triage?.false_negative ?? "—"}</small>
          </div>
        </div>
      </section>
      <section className="quality-panel">
        <div className="registry-header">
          <div
            className="filter-tabs"
            role="tablist"
            aria-label="Группа оценки"
          >
            <button
              role="tab"
              aria-selected={group === "ocr"}
              className={group === "ocr" ? "active" : ""}
              onClick={() => setGroup("ocr")}
            >
              Судебные PDF<span>{report.groups?.ocr.documents ?? 0}</span>
            </button>
            <button
              role="tab"
              aria-selected={group === "xml"}
              className={group === "xml" ? "active" : ""}
              onClick={() => setGroup("xml")}
            >
              XML ФССП<span>{report.groups?.xml.documents ?? 0}</span>
            </button>
          </div>
          <span className="group-total">
            {prettyNumber(selectedGroup?.fields_total || 0)} значений
          </span>
        </div>
        <div className="quality-comparison">
          <div>
            <span>Точное совпадение</span>
            <strong>{percentage(selectedGroup?.exact_accuracy)}</strong>
          </div>
          <div>
            <span>С нормализацией</span>
            <strong>{percentage(selectedGroup?.normalized_accuracy)}</strong>
          </div>
          <div>
            <span>Точность заполненных</span>
            <strong>{percentage(selectedGroup?.populated_precision)}</strong>
          </div>
          <div>
            <span>Ожидались, но пропущены</span>
            <strong>{selectedGroup?.missing_expected ?? "—"}</strong>
          </div>
        </div>
        <details className="field-evaluation-details">
          <summary>
            Результаты по каждому полю <ChevronDownIcon />
          </summary>
          <div className="table-scroll">
            <table className="evaluation-table">
              <thead>
                <tr>
                  <th>Поле образца</th>
                  <th>Верно / непустых</th>
                  <th>Полнота извлечения</th>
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
                          : "Нет непустого эталона"}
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
      <section className="quality-panel">
        <div className="panel-title">
          <h2>
            Расхождения с эталоном{" "}
            <span className="count-chip">{mismatches.length}</span>
          </h2>
          <label className="quality-checkbox">
            <input
              type="checkbox"
              checked={showAll}
              onChange={(event) => {
                setShowAll(event.target.checked);
                setMismatchPage(1);
              }}
            />
            Включая форматирование
          </label>
        </div>
        {mismatches.length ? (
          <>
            <div className="table-scroll">
              <table className="evaluation-table mismatches-table">
                <thead>
                  <tr>
                    <th>Документ / поле</th>
                    <th>Ожидаемое значение</th>
                    <th>Извлечённое значение</th>
                  </tr>
                </thead>
                <tbody>
                  {mismatches
                    .slice((currentPage - 1) * 12, currentPage * 12)
                    .map((item, index) => {
                      const name = item.file.split("/").at(-1) || item.file;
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
                                className="evaluation-filename"
                                onClick={() => onOpen(doc.id)}
                              >
                                {name} ↗
                              </button>
                            ) : (
                              <span>{name}</span>
                            )}
                            <small>{item.field}</small>
                          </td>
                          <td>{displayValue(item.expected)}</td>
                          <td>
                            <span
                              className={
                                item.actual == null ? "missing-value" : ""
                              }
                            >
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
              <span>
                ∅ — значение отсутствует. Эталон сохранён без исправлений.
              </span>
              <div className="table-pagination">
                <button
                  disabled={currentPage <= 1}
                  onClick={() => setMismatchPage(currentPage - 1)}
                >
                  Назад
                </button>
                <span>
                  {currentPage} / {mismatchPages}
                </span>
                <button
                  disabled={currentPage >= mismatchPages}
                  onClick={() => setMismatchPage(currentPage + 1)}
                >
                  Далее
                  <ChevronRight size={13} />
                </button>
              </div>
            </footer>
          </>
        ) : (
          <Empty icon={FileCheck2} title="Расхождений не обнаружено">
            <p>В выбранном режиме значения совпадают с эталоном.</p>
          </Empty>
        )}
      </section>
      <details className="quality-limitations">
        <summary>Ограничения оценки</summary>
        <ul>
          {report.limitations?.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function ChevronDownIcon() {
  return <ChevronRight size={15} />;
}
function Score({
  title,
  value,
  note,
  icon: Icon,
}: {
  title: string;
  value: string;
  note: string;
  icon: typeof Activity;
}) {
  return (
    <div className="quality-score">
      <div>
        <span>{title}</span>
        <Icon size={19} />
      </div>
      <strong>{value}</strong>
      <p>{note}</p>
    </div>
  );
}
