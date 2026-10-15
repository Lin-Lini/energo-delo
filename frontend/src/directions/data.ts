import type { QueueItem, TaskStatus } from "../legalTypes";

export type Concept = "route" | "desk" | "index";
export type Stage = "all" | "unassigned" | "active" | "waiting" | "completed";
export const concepts = [
  {
    id: "route",
    number: "01",
    label: "Маршрут",
    description:
      "Работа собрана вокруг переходов поручения: что требует действия, что ожидает ответа, что завершено.",
  },
  {
    id: "desk",
    number: "02",
    label: "Монтажный стол",
    description:
      "Один документ в центре внимания: извлечённый фрагмент, реквизиты и поручение рядом. Переключение документов — по нижней ленте.",
  },
  {
    id: "index",
    number: "03",
    label: "Картотека",
    description:
      "Поиск и сплошной индекс вместо панели карточек. Поручение раскрывается внутри записи; сроки вынесены на отдельное поле.",
  },
] as const;
export const stages: { id: Stage; label: string }[] = [
  { id: "all", label: "Все" },
  { id: "unassigned", label: "Без поручения" },
  { id: "active", label: "В работе" },
  { id: "waiting", label: "Ожидание" },
  { id: "completed", label: "Завершено" },
];
const statusLabels: Record<TaskStatus, string> = {
  open: "Новое",
  in_progress: "В работе",
  waiting: "Ожидание",
  completed: "Завершено",
};
export const taskStatus = (item: QueueItem) =>
  item.task ? statusLabels[item.task.status] : "Без поручения";
export const itemStage = (item: QueueItem): Exclude<Stage, "all"> =>
  !item.task
    ? "unassigned"
    : item.task.status === "completed"
      ? "completed"
      : item.task.status === "waiting"
        ? "waiting"
        : "active";
export function factValue(
  item: QueueItem,
  keys: string[],
  fallback = "Не установлено",
) {
  for (const key of keys) {
    const value = item.document.facts[key]?.value;
    if (value !== undefined && value !== null && value !== "")
      return String(value);
  }
  return fallback;
}
export const caseNo = (item: QueueItem) =>
  factValue(item, ["дело_номер", "IdDeloNo"], "Без номера дела");
export const debtor = (item: QueueItem) =>
  factValue(item, ["фио", "DbtrName"], "Должник не установлен");
export const titleOf = (item: QueueItem) =>
  item.task?.title || item.document.filename;
export const originalUrl = (item: QueueItem) =>
  `/api/documents/${encodeURIComponent(item.document.id)}/file`;
export function selectItems(items: QueueItem[], query: string, stage: Stage) {
  const needle = query.trim().toLocaleLowerCase("ru-RU");
  return items.filter(
    (item) =>
      (stage === "all" || itemStage(item) === stage) &&
      (!needle ||
        [
          item.document.filename,
          item.task?.title,
          item.task?.assignee,
          ...Object.values(item.document.facts).map((f) => f.value),
        ]
          .filter((v) => v !== null && v !== undefined)
          .join(" ")
          .toLocaleLowerCase("ru-RU")
          .includes(needle)),
  );
}
export function shortDate(value: string | null | undefined) {
  if (!value) return "Не указан";
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? value
    : date.toLocaleDateString("ru-RU", {
        day: "numeric",
        month: "short",
        year: "numeric",
      });
}
