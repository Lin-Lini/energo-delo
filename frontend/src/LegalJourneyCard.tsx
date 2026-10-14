import { ArrowRight, CalendarClock, Check } from "lucide-react";
import type { QueueItem, WorkspaceOptions } from "./legalTypes";
import { legalDate } from "./legalDates";
import { shortFilename } from "./ui";

export default function LegalJourneyCard({
  item,
  selected,
  canBulk,
  checked,
  options,
  onToggle,
  onOpen,
}: {
  item: QueueItem;
  selected: boolean;
  canBulk: boolean;
  checked: boolean;
  options: WorkspaceOptions | null;
  onToggle: () => void;
  onOpen: () => void;
}) {
  const task = item.task;
  const value = (keys: string[]) =>
    keys
      .map((k) => item.document.facts[k]?.value)
      .find((v) => v !== null && v !== undefined && v !== "");
  const overdue =
    !!task?.due_at &&
    task.status !== "completed" &&
    Date.parse(task.due_at) < Date.now();
  const action = task ? "Открыть поручение" : "Создать поручение";
  return (
    <div className={`journey-record ${selected ? "is-selected" : ""}`}>
      <button
        className="journey-record-open"
        aria-label={`${action}: ${shortFilename(item.document.filename)}`}
        aria-pressed={selected}
        onClick={onOpen}
      >
        <span className="journey-record-case">
          {value(["дело_номер", "IdDeloNo"]) || "Номер дела не установлен"}
          {task && (
            <span className={`legal-priority legal-priority-${task.priority}`}>
              {options?.priorities[task.priority] || task.priority}
            </span>
          )}
        </span>
        <strong>{task?.title || shortFilename(item.document.filename)}</strong>
        <span className="journey-record-person">
          {value(["фио", "DbtrName"]) || "Должник не установлен"}
        </span>
        <span className="journey-record-meta">
          {task && (
            <span className="journey-record-status">
              {options?.statuses[task.status] || task.status}
            </span>
          )}
          <span>{task?.assignee || "Ответственный не назначен"}</span>
          {task?.due_at && (
            <span className={overdue ? "legal-overdue" : ""}>
              <CalendarClock size={13} />
              {legalDate(task.due_at)}
              {overdue ? " · просрочено" : ""}
            </span>
          )}
        </span>
        <span className="journey-record-action">
          {selected ? (
            <>
              <Check size={14} />
              Открыто в карточке
            </>
          ) : (
            <>
              {action}
              <ArrowRight size={14} />
            </>
          )}
        </span>
      </button>
      {canBulk && (
        <label className="journey-record-check">
          <input
            type="checkbox"
            aria-label={`Выбрать документ: ${shortFilename(item.document.filename)}`}
            checked={checked}
            disabled={task?.status === "completed"}
            onChange={onToggle}
          />
          <span>В пакет</span>
        </label>
      )}
    </div>
  );
}
