import { ArrowRight, CalendarClock } from "lucide-react";
import type { QueueItem, WorkspaceOptions } from "./legalTypes";
import DocumentStamp from "./DocumentStamp";
import { legalDate } from "./legalDates";
import { shortFilename, typeLabel } from "./ui";

/** Строка рабочего журнала. Действие и пакетный выбор — отдельные элементы. */
export default function LegalJournalRow({
  item,
  canBulk,
  checked,
  options,
  onToggle,
  onOpen,
}: {
  item: QueueItem;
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
    <tr className="journal-row">
      {canBulk && (
        <td className="journal-select">
          <input
            type="checkbox"
            aria-label={`Выбрать документ: ${shortFilename(item.document.filename)}`}
            checked={checked}
            disabled={task?.status === "completed"}
            onChange={onToggle}
          />
        </td>
      )}
      <th scope="row" data-label="Документ и дело" className="journal-document">
        <DocumentStamp type={item.document.document_type} />
        <div className="journal-document-text">
          <span className="journal-case">
            {value(["дело_номер", "IdDeloNo"]) || "Номер дела не установлен"}
          </span>
          <strong>
            {value(["фио", "DbtrName"]) ||
              shortFilename(item.document.filename)}
          </strong>
          <small>
            {typeLabel(item.document.document_type)} ·{" "}
            {shortFilename(item.document.filename)}
          </small>
        </div>
      </th>
      <td data-label="Поручение" className="journal-task">
        <strong>
          {task?.title || "Назначьте ответственного и вид работы"}
        </strong>
        <span>
          {task
            ? options?.statuses[task.status] || task.status
            : "Без поручения"}
          {task && (
            <span className={`legal-priority legal-priority-${task.priority}`}>
              {options?.priorities[task.priority] || task.priority}
            </span>
          )}
        </span>
      </td>
      <td data-label="Ответственный и срок" className="journal-deadline">
        <span>{task?.assignee || "Не назначен"}</span>
        {task?.due_at ? (
          <span className={overdue ? "legal-overdue" : ""}>
            <CalendarClock size={13} />
            {legalDate(task.due_at)}
            {overdue ? " · просрочено" : ""}
          </span>
        ) : (
          <small>Срок не указан</small>
        )}
      </td>
      <td className="journal-action">
        <button
          className="button secondary"
          data-open-document={item.document.id}
          aria-label={`${action}: ${shortFilename(item.document.filename)}`}
          onClick={onOpen}
        >
          {task ? "Открыть" : "Назначить"}
          <ArrowRight size={15} />
        </button>
      </td>
    </tr>
  );
}
