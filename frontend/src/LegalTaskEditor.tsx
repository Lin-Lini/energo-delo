import { useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  ClipboardCheck,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import { localDateInput, legalDate } from "./legalDates";
import DeadlineCalculator, { cleanDeadline } from "./DeadlineCalculator";
import type {
  LegalTask,
  QueueItem,
  TaskKind,
  TaskPriority,
  TaskStatus,
  WorkspaceOptions,
  DeadlineInput,
  DeadlineCalculation,
} from "./legalTypes";

type Props = {
  item: QueueItem;
  options: WorkspaceOptions;
  onSaved: (task: LegalTask) => void;
  notify: (message: string, error?: boolean) => void;
  onDirtyChange?: (dirty: boolean) => void;
};
export default function LegalTaskEditor({
  item,
  options,
  onSaved,
  notify,
  onDirtyChange,
}: Props) {
  const task = item.task;
  const initial = () => ({
    title: task?.title || "",
    kind: task?.kind || ("review" as TaskKind),
    priority: task?.priority || ("normal" as TaskPriority),
    status: task?.status || ("open" as TaskStatus),
    assignee: task?.assignee || "",
    due: localDateInput(task?.due_at || null),
    due_note: task?.due_note || "",
    automatic: !!task?.deadline_calculation,
    deadline:
      task?.deadline_calculation?.input ||
      ({
        rule_id: "",
        received_on: "",
        timezone: "Europe/Moscow",
        receipt_note: "",
        confirmed: false,
        additional_nonworking: [],
      } as DeadlineInput),
    tags: task?.tags.join(", ") || "",
    comment: task?.comment || "",
    resolution: task?.resolution || "",
    reason: task?.reason || "",
    checklist:
      task?.checklist.map((i) => ({ ...i })) ||
      options.checklists[0]?.items.map((i) => ({ ...i })) ||
      [],
  });
  const [form, setForm] = useState(initial);
  const [baseline, setBaseline] = useState(() => JSON.stringify(form));
  const [revision, setRevision] = useState(task?.revision ?? 0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [calculation, setCalculation] = useState<DeadlineCalculation | null>(
    task?.deadline_calculation || null,
  );
  const [deadlineDirty, setDeadlineDirty] = useState(false);
  const [point, setPoint] = useState("");
  const dirty = JSON.stringify(form) !== baseline || !!point.trim();
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const [preset, setPreset] = useState(options.checklists[0]?.id || "empty");
  const canWork =
    options.role === "admin" ||
    (options.role === "lawyer" && task?.assignee === options.actor);
  const canAssign = options.role !== "lawyer";
  const editable = task ? canWork || canAssign : canAssign;
  const completionMissing = form.checklist.filter(
    (i) => i.required && !i.done,
  ).length;
  const hasConflict = !!task && task.revision !== revision;
  const deadlineReady =
    !form.automatic ||
    (!deadlineDirty && !!task?.deadline_calculation) ||
    (!!calculation &&
      form.deadline.confirmed &&
      JSON.stringify(calculation.input) ===
        JSON.stringify(cleanDeadline(form.deadline)));
  function change<K extends keyof typeof form>(
    key: K,
    value: (typeof form)[K],
  ) {
    setForm((old) => ({ ...old, [key]: value }));
  }
  function reload() {
    const fresh = initial();
    setForm(fresh);
    setBaseline(JSON.stringify(fresh));
    setPoint("");
    setRevision(task?.revision ?? 0);
    setError("");
    setCalculation(task?.deadline_calculation || null);
    setDeadlineDirty(false);
  }
  function addPoint() {
    if (!point.trim() || form.checklist.length >= 30) return;
    change("checklist", [
      ...form.checklist,
      {
        id: "custom-" + crypto.randomUUID(),
        label: point.trim(),
        done: false,
        required: true,
      },
    ]);
    setPoint("");
  }
  function addPreset() {
    const entries =
      options.checklists.find((p) => p.id === preset)?.items || [];
    change(
      "checklist",
      [
        ...form.checklist,
        ...entries
          .filter((i) => !form.checklist.some((c) => c.id === i.id))
          .map((i) => ({ ...i })),
      ].slice(0, 30),
    );
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (point.trim()) {
      setError(
        "Нажмите «Добавить» у нового пункта проверки или очистите его перед сохранением.",
      );
      return;
    }
    if (!deadlineReady) {
      setError("Дождитесь расчёта и подтвердите исходные сведения о сроке");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const deadlineParameters = form.automatic
        ? deadlineDirty
          ? { deadline: cleanDeadline(form.deadline) }
          : {}
        : {
            due_at: form.due ? new Date(form.due).toISOString() : null,
            deadline: null,
          };
      const parameters = {
        title: form.title,
        kind: form.kind,
        priority: form.priority,
        tags: form.tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        assignee: form.assignee,
        ...deadlineParameters,
        due_note: form.due_note,
      };
      const progress = {
        status: form.status,
        comment: form.comment,
        resolution: form.resolution,
        checklist: form.checklist,
      };
      const body = task
        ? {
            revision,
            ...(canAssign
              ? parameters
              : {
                  title: form.title,
                  kind: form.kind,
                  priority: form.priority,
                  tags: parameters.tags,
                  ...deadlineParameters,
                  due_note: form.due_note,
                }),
            ...(canWork ? progress : {}),
          }
        : {
            document_id: item.document.id,
            ...parameters,
            checklist: form.checklist.map((i) => ({
              ...i,
              done: options.role === "operator" ? false : i.done,
            })),
            reason: form.reason,
          };
      const saved = await request<LegalTask>(
        task ? `/legal-tasks/${task.id}` : "/legal-tasks",
        { method: task ? "PATCH" : "POST", body: JSON.stringify(body) },
      );
      setRevision(saved.revision);
      setCalculation(saved.deadline_calculation || null);
      setDeadlineDirty(false);
      setBaseline(JSON.stringify(form));
      onSaved(saved);
      notify(task ? "Поручение сохранено" : "Поручение создано");
    } catch (e) {
      const message = messageOf(e);
      setError(message);
      notify(message, true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="legal-editor"
      aria-label="Поручение юристу"
      onSubmit={(e) => void save(e)}
    >
      <div className="legal-section-heading" id="task-parameters">
        <div>
          <h3>{task ? "Параметры поручения" : "Новое поручение"}</h3>
          <p>
            {task
              ? `Изменено ${legalDate(task.updated_at)}`
              : "Назначьте работу и выберите пункты проверки"}
          </p>
        </div>
        <ClipboardCheck size={22} />
      </div>
      {hasConflict && (
        <div className="notice notice-warning" role="alert">
          <AlertCircle size={18} />
          <span>
            Поручение изменено другим сотрудником. Ваши правки сохранены в
            форме.
          </span>
          <button
            type="button"
            className="button secondary small"
            onClick={reload}
          >
            Загрузить актуальное
          </button>
        </div>
      )}
      {error && (
        <div className="notice notice-danger" role="alert">
          {error}
          <button type="button" className="button ghost small" onClick={reload}>
            Перечитать поручение
          </button>
        </div>
      )}
      {!editable && (
        <p className="notice">
          Редактировать может назначенный юрист или администратор.
        </p>
      )}
      <fieldset disabled={busy || !editable}>
        <label>
          Название поручения
          <input
            maxLength={200}
            value={form.title}
            onChange={(e) => change("title", e.target.value)}
            placeholder="Например, сверить основания возврата документа"
          />
        </label>
        <div className="legal-form-grid">
          <label>
            Вид работы
            <select
              value={form.kind}
              onChange={(e) => change("kind", e.target.value as TaskKind)}
            >
              {Object.entries(options.kinds).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Приоритет
            <select
              value={form.priority}
              onChange={(e) =>
                change("priority", e.target.value as TaskPriority)
              }
            >
              {Object.entries(options.priorities).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Ответственный
            {options.assignees ? (
              <select
                disabled={!canAssign}
                value={form.assignee}
                onChange={(e) => change("assignee", e.target.value)}
              >
                <option value="">Не назначен</option>
                {options.assignees.map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            ) : (
              <input
                maxLength={120}
                disabled={!canAssign}
                value={form.assignee}
                onChange={(e) => change("assignee", e.target.value)}
                placeholder="Имя юриста"
              />
            )}
          </label>
          <label>
            Статус
            <select
              disabled={!task || !canWork}
              value={form.status}
              onChange={(e) => change("status", e.target.value as TaskStatus)}
            >
              {Object.entries(options.statuses).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Режим срока
            <select
              value={form.automatic ? "automatic" : "manual"}
              onChange={(e) => {
                const automatic = e.target.value === "automatic";
                setForm((old) => ({
                  ...old,
                  automatic,
                  due:
                    !automatic && calculation
                      ? localDateInput(calculation.due_at)
                      : old.due,
                }));
                setDeadlineDirty(true);
              }}
            >
              <option value="manual">Вручную / внутренний контроль</option>
              <option value="automatic">
                Рассчитать по процессуальному правилу
              </option>
            </select>
          </label>
          {!form.automatic && (
            <label>
              Срок исполнения
              <input
                type="datetime-local"
                value={form.due}
                onChange={(e) => change("due", e.target.value)}
              />
              <small>
                Часовой пояс: {Intl.DateTimeFormat().resolvedOptions().timeZone}
              </small>
            </label>
          )}
          <label>
            Основание срока
            <input
              maxLength={500}
              value={form.due_note}
              onChange={(e) => change("due_note", e.target.value)}
              placeholder="Внутренний контроль или проверенное основание"
            />
          </label>
        </div>
        {form.automatic && (
          <DeadlineCalculator
            value={form.deadline}
            result={calculation}
            onResult={setCalculation}
            saved={!deadlineDirty && !!task?.deadline_calculation}
            onChange={(value) => {
              change("deadline", value);
              setDeadlineDirty(true);
              setCalculation(null);
            }}
          />
        )}
        <label>
          Метки через запятую
          <input
            maxLength={490}
            value={form.tags}
            onChange={(e) => change("tags", e.target.value)}
            placeholder="Отопление, требуется оригинал"
          />
          <small>До 12 меток, до 40 символов в каждой</small>
        </label>
        {!task && !item.document.needs_lawyer && (
          <label>
            Основание ручного поручения
            <textarea
              required
              minLength={3}
              maxLength={1500}
              value={form.reason}
              onChange={(e) => change("reason", e.target.value)}
              placeholder="Что требуется проверить юристу"
            />
          </label>
        )}
        {task?.reason && (
          <p className="legal-reason">
            <strong>Основание:</strong> {task.reason}
          </p>
        )}
        <div className="legal-check-heading" id="task-result">
          <h3>Проверка по пунктам</h3>
          <span>
            {form.checklist.filter((i) => i.done).length} /{" "}
            {form.checklist.length}
          </span>
        </div>
        <div className="legal-checklist">
          {form.checklist.map((entry, index) => (
            <div className="legal-check-row" key={entry.id}>
              <label>
                <input
                  type="checkbox"
                  disabled={(!!task && !canWork) || options.role === "operator"}
                  checked={entry.done}
                  onChange={(e) =>
                    change(
                      "checklist",
                      form.checklist.map((c, i) =>
                        i === index ? { ...c, done: e.target.checked } : c,
                      ),
                    )
                  }
                />
                <span>
                  {entry.label}
                  {entry.required && <small>Обязательный пункт</small>}
                </span>
              </label>
              {(!task || canWork) && (
                <button
                  type="button"
                  className="icon-button small"
                  aria-label={`Удалить пункт: ${entry.label}`}
                  onClick={() =>
                    change(
                      "checklist",
                      form.checklist.filter((_, i) => i !== index),
                    )
                  }
                >
                  <Trash2 size={14} />
                </button>
              )}
            </div>
          ))}
        </div>
        {(!task || canWork) && (
          <>
            <div className="legal-inline">
              <input
                aria-label="Новый пункт проверки"
                maxLength={300}
                value={point}
                onChange={(e) => setPoint(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addPoint();
                  }
                }}
                placeholder="Добавить свой обязательный пункт"
              />
              <button
                type="button"
                className="button secondary small"
                disabled={!point.trim() || form.checklist.length >= 30}
                onClick={addPoint}
              >
                <Plus size={14} />
                Добавить
              </button>
            </div>
            <div className="legal-inline">
              <select
                aria-label="Шаблон проверки"
                value={preset}
                onChange={(e) => setPreset(e.target.value)}
              >
                {options.checklists.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="button ghost small"
                onClick={addPreset}
              >
                Добавить из шаблона
              </button>
            </div>
          </>
        )}
        <label>
          Рабочие заметки
          <textarea
            maxLength={3000}
            disabled={!task || !canWork}
            value={form.comment}
            onChange={(e) => change("comment", e.target.value)}
            placeholder={
              task
                ? "Проверенные обстоятельства, вопросы и следующие действия"
                : "Доступны после создания поручения"
            }
          />
        </label>
        <label>
          Результат юридической работы
          <textarea
            maxLength={3000}
            disabled={!task || !canWork}
            value={form.resolution}
            onChange={(e) => change("resolution", e.target.value)}
            placeholder="Вывод, подготовленный документ или согласованное следующее действие"
          />
        </label>
        {form.status === "completed" && completionMissing > 0 && (
          <p className="legal-warning">
            Для завершения осталось обязательных пунктов: {completionMissing}
          </p>
        )}
        <div className="legal-save">
          <small role="status">
            {busy
              ? "Сохраняем изменения…"
              : dirty
                ? "Есть несохранённые изменения"
                : task
                  ? "Изменения сохранены"
                  : "Поручение ещё не создано"}
          </small>
          <button
            className="button primary"
            disabled={busy || hasConflict || !editable || !deadlineReady}
          >
            {task ? <Save size={16} /> : <Check size={16} />}
            {busy
              ? "Сохранение…"
              : task
                ? "Сохранить поручение"
                : "Создать поручение"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
