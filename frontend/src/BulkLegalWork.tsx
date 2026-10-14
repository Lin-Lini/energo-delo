import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCheck, Download, X } from "lucide-react";
import { request } from "./api";
import { legalDate } from "./legalDates";
import { messageOf, useDialog } from "./ui";
import type { WorkspaceOptions } from "./legalTypes";

export interface BulkSelection {
  document_id: string;
  task_id: string | null;
  revision: number | null;
}
export interface BulkEntry {
  document_id: string;
  filename: string;
  status: "ready" | "blocked" | "unchanged" | "applied";
  action: "create" | "update" | null;
  message: string;
  changes: Record<string, { before: unknown; after: unknown }>;
}
export interface BulkPlan {
  id: string;
  expires_at: string;
  entries: BulkEntry[];
  ready: number;
}
export interface BulkResult {
  id: string;
  completed_at: string;
  entries: BulkEntry[];
  applied: number;
}
export const bulkHistoryKey = (actor: string) =>
  `energodelo.legal-bulk.last.${actor}`;
const statuses = {
  ready: "Готово",
  blocked: "Без изменений",
  unchanged: "Уже совпадает",
  applied: "Применено",
};
const fields: Record<string, string> = {
  assignee: "Ответственный",
  priority: "Приоритет",
  kind: "Вид работы",
  tags: "Метки",
  due_at: "Внутренний срок",
  due_note: "Основание срока",
  title: "Название",
};
function csvCell(value: unknown) {
  let text = String(value ?? "");
  if (/^[\s]*[=+\-@]/.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}

export default function BulkLegalWork({
  selections,
  options,
  resumeId,
  onClose,
  onApplied,
}: {
  selections: BulkSelection[];
  options: WorkspaceOptions;
  resumeId?: string;
  onClose: () => void;
  onApplied: () => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [busy, setBusy] = useState(!!resumeId);
  const [error, setError] = useState("");
  const [plan, setPlan] = useState<BulkPlan | null>(null);
  const [result, setResult] = useState<BulkResult | null>(null);
  const [form, setForm] = useState({
    assigneeMode: "keep",
    assignee: "",
    priority: "",
    kind: "",
    tags: "",
    due_mode: "keep",
    due: "",
    due_note: "",
    create_missing: false,
    new_title: "",
    reason: "",
    checklist_preset: "basic",
  });
  const close = useCallback(() => {
    if (!busy) onClose();
  }, [busy, onClose]);
  useDialog(panel, close);
  useEffect(() => {
    if (!resumeId) return;
    let live = true;
    void request<{ preview: BulkPlan; result: BulkResult | null }>(
      `/legal-bulk/${resumeId}`,
    )
      .then((data) => {
        if (live) {
          setPlan(data.preview);
          setResult(data.result);
        }
      })
      .catch((e) => {
        if (live) setError(messageOf(e));
      })
      .finally(() => {
        if (live) setBusy(false);
      });
    return () => {
      live = false;
    };
  }, [resumeId]);
  function change<K extends keyof typeof form>(
    key: K,
    value: (typeof form)[K],
  ) {
    setForm((old) => ({ ...old, [key]: value }));
  }
  async function preview(event: React.FormEvent) {
    event.preventDefault();
    if (form.assigneeMode === "set" && !form.assignee.trim()) {
      setError("Введите имя юриста для назначения");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const payload = {
        selections,
        ...(form.assigneeMode !== "keep"
          ? {
              assignee:
                form.assigneeMode === "clear" ? "" : form.assignee.trim(),
            }
          : {}),
        ...(form.priority ? { priority: form.priority } : {}),
        ...(form.kind ? { kind: form.kind } : {}),
        add_tags: form.tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        due_mode: form.due_mode,
        ...(form.due_mode === "set"
          ? { due_at: new Date(form.due).toISOString() }
          : {}),
        due_note: form.due_mode === "keep" ? "" : form.due_note,
        create_missing: form.create_missing,
        new_title: form.new_title,
        reason: form.reason,
        checklist_preset: form.checklist_preset,
      };
      const data = await request<BulkPlan>("/legal-bulk/preview", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setPlan(data);
      try {
        window.localStorage.setItem(bulkHistoryKey(options.actor), data.id);
      } catch {
        /* The server keeps the operation even without local browser storage. */
      }
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  async function apply() {
    if (!plan) return;
    setError("");
    setBusy(true);
    try {
      const data = await request<BulkResult>(`/legal-bulk/${plan.id}/apply`, {
        method: "POST",
      });
      setResult(data);
      onApplied();
    } catch (e) {
      setError(
        `${messageOf(e)}. Можно повторить запрос этого пакета: повторные изменения не выполняются.`,
      );
    } finally {
      setBusy(false);
    }
  }
  function display(key: string, value: unknown) {
    if (value === null || value === undefined || value === "") return "—";
    if (key === "priority")
      return (
        options.priorities[value as keyof typeof options.priorities] ||
        String(value)
      );
    if (key === "kind")
      return (
        options.kinds[value as keyof typeof options.kinds] || String(value)
      );
    if (key === "due_at") return legalDate(String(value));
    return Array.isArray(value) ? value.join(", ") || "—" : String(value);
  }
  function exportReport() {
    if (!result) return;
    const rows = [
      ["Файл", "Исход", "Пояснение", "Изменения"],
      ...result.entries.map((entry) => [
        entry.filename,
        statuses[entry.status],
        entry.message,
        Object.entries(entry.changes)
          .map(
            ([key, value]) =>
              `${fields[key] || key}: ${display(key, value.before)} → ${display(key, value.after)}`,
          )
          .join("; "),
      ]),
    ];
    const raw =
      "\ufeff" +
      rows.map((r) => r.map(csvCell).join(";")).join("\r\n") +
      "\r\n";
    const url = URL.createObjectURL(
      new Blob([raw], { type: "text/csv;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = `пакет-${result.id}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const entries = result?.entries || plan?.entries;
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div
        className="bulk-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bulk-title"
        ref={panel}
        tabIndex={-1}
      >
        <header className="bulk-header">
          <div>
            <h2 id="bulk-title">
              {result
                ? "Итог пакетной операции"
                : plan
                  ? "Проверьте изменения"
                  : "Пакетная работа"}
            </h2>
            <p>
              {entries
                ? `${entries.length} документов`
                : `Выбрано ${selections.length} документов · максимум 100`}
            </p>
          </div>
          <button
            className="icon-button"
            disabled={busy}
            aria-label="Закрыть пакетную работу"
            onClick={close}
          >
            <X size={20} />
          </button>
        </header>
        {error && (
          <div className="notice notice-danger" role="alert">
            {error}
          </div>
        )}
        {!plan && !resumeId && (
          <form
            onSubmit={(e) => void preview(e)}
            aria-label="Параметры пакетного действия"
          >
            <fieldset disabled={busy}>
              <div className="legal-form-grid">
                <label>
                  Ответственный в пакете
                  <select
                    value={form.assigneeMode}
                    onChange={(e) => change("assigneeMode", e.target.value)}
                  >
                    <option value="keep">Не менять</option>
                    <option value="set">Назначить юриста</option>
                    <option value="clear">Снять назначение</option>
                  </select>
                </label>
                {form.assigneeMode === "set" && (
                  <label>
                    Назначить юриста
                    {options.assignees ? (
                      <select
                        required
                        value={form.assignee}
                        onChange={(e) => change("assignee", e.target.value)}
                      >
                        <option value="">Выберите юриста</option>
                        {options.assignees.map((name) => (
                          <option key={name}>{name}</option>
                        ))}
                      </select>
                    ) : (
                      <input
                        required
                        minLength={1}
                        maxLength={120}
                        value={form.assignee}
                        onChange={(e) => change("assignee", e.target.value)}
                      />
                    )}
                  </label>
                )}
                <label>
                  Приоритет в пакете
                  <select
                    value={form.priority}
                    onChange={(e) => change("priority", e.target.value)}
                  >
                    <option value="">Не менять</option>
                    {Object.entries(options.priorities).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Вид работы в пакете
                  <select
                    value={form.kind}
                    onChange={(e) => change("kind", e.target.value)}
                  >
                    <option value="">Не менять</option>
                    {Object.entries(options.kinds).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Добавить метки через запятую
                <input
                  maxLength={490}
                  value={form.tags}
                  onChange={(e) => change("tags", e.target.value)}
                  placeholder="Существующие метки сохранятся"
                />
              </label>
              <label>
                Внутренний срок в пакете
                <select
                  value={form.due_mode}
                  onChange={(e) => change("due_mode", e.target.value)}
                >
                  <option value="keep">Не менять сроки</option>
                  <option value="set">Установить внутренний срок</option>
                  <option value="clear">Снять внутренний срок</option>
                </select>
              </label>
              {form.due_mode !== "keep" && (
                <>
                  <p className="notice">
                    Поручения с процессуальным расчётом будут исключены из этого
                    действия целиком. Их даты меняются в карточке.
                  </p>
                  {form.due_mode === "set" && (
                    <label>
                      Дата внутреннего контроля
                      <input
                        type="datetime-local"
                        required
                        value={form.due}
                        onChange={(e) => change("due", e.target.value)}
                      />
                      <small>
                        Часовой пояс браузера:{" "}
                        {Intl.DateTimeFormat().resolvedOptions().timeZone}
                      </small>
                    </label>
                  )}
                  <label>
                    Основание изменения срока
                    <input
                      required
                      minLength={3}
                      maxLength={500}
                      value={form.due_note}
                      onChange={(e) => change("due_note", e.target.value)}
                    />
                  </label>
                </>
              )}
              <label className="legal-checkbox">
                <input
                  type="checkbox"
                  checked={form.create_missing}
                  onChange={(e) => change("create_missing", e.target.checked)}
                />
                Создать поручения, если их ещё нет
              </label>
              {form.create_missing && (
                <div className="bulk-create">
                  <label>
                    Название новых поручений
                    <input
                      maxLength={200}
                      value={form.new_title}
                      onChange={(e) => change("new_title", e.target.value)}
                      placeholder="По умолчанию — проверить файл"
                    />
                  </label>
                  <label>
                    Основание направления юристу
                    <textarea
                      maxLength={1500}
                      value={form.reason}
                      onChange={(e) => change("reason", e.target.value)}
                      placeholder="Обязательно, если документ не был автоматически направлен юристу"
                    />
                  </label>
                  <label>
                    Список проверки новых поручений
                    <select
                      value={form.checklist_preset}
                      onChange={(e) =>
                        change("checklist_preset", e.target.value)
                      }
                    >
                      {options.checklists.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="legal-muted">
                    Для новых поручений неуказанные параметры: обычный
                    приоритет, проверка документа, без ответственного и срока.
                  </p>
                </div>
              )}
              <p className="legal-muted">
                Завершённые поручения, результаты проверки и распознанные факты
                не меняются.
              </p>
              <button
                className="button primary"
                disabled={
                  busy ||
                  !selections.length ||
                  !(
                    form.create_missing ||
                    form.assigneeMode !== "keep" ||
                    form.priority ||
                    form.kind ||
                    form.tags.trim() ||
                    form.due_mode !== "keep"
                  )
                }
                type="submit"
              >
                {busy ? "Готовим просмотр…" : "Показать изменения"}
              </button>
            </fieldset>
          </form>
        )}
        {entries && (
          <>
            <div className="bulk-summary" role="status">
              {result
                ? `Применено к ${result.applied} из ${entries.length} документов`
                : `Готово к применению: ${plan!.ready} из ${entries.length}`}
              <small>
                {result
                  ? `Завершено ${legalDate(result.completed_at)}`
                  : `Просмотр действует до ${legalDate(plan!.expires_at)}`}
              </small>
            </div>
            <ol className="bulk-entries">
              {entries.map((entry) => (
                <li key={entry.document_id}>
                  <div className="bulk-entry-heading">
                    <strong>{entry.filename}</strong>
                    <span className={`bulk-status bulk-status-${entry.status}`}>
                      {statuses[entry.status]}
                    </span>
                  </div>
                  <p>{entry.message}</p>
                  {(entry.status === "ready" || entry.status === "applied") && (
                    <dl>
                      {Object.entries(entry.changes).map(([key, values]) => (
                        <div key={key}>
                          <dt>{fields[key] || key}</dt>
                          <dd>
                            {display(key, values.before)}{" "}
                            <span aria-label="станет">→</span>{" "}
                            <strong>{display(key, values.after)}</strong>
                          </dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </li>
              ))}
            </ol>
            <footer className="bulk-footer">
              {result ? (
                <>
                  <button className="button secondary" onClick={exportReport}>
                    <Download size={16} /> Скачать отчёт CSV
                  </button>
                  <button className="button primary" onClick={close}>
                    Готово
                  </button>
                </>
              ) : (
                <>
                  {!resumeId && (
                    <button
                      className="button secondary"
                      disabled={busy}
                      onClick={() => {
                        setPlan(null);
                        setError("");
                      }}
                    >
                      Изменить параметры
                    </button>
                  )}
                  <button
                    className="button primary"
                    disabled={busy || !plan?.ready}
                    onClick={() => void apply()}
                  >
                    <CheckCheck size={16} />
                    {busy
                      ? "Применяем…"
                      : `Применить к ${plan?.ready} документам`}
                  </button>
                </>
              )}
            </footer>
          </>
        )}
        {resumeId && !plan && busy && (
          <p role="status">Загружаем последнюю операцию…</p>
        )}
      </div>
    </div>
  );
}
