import { useEffect } from "react";
import type { RefObject } from "react";
import {
  AlertCircle,
  Check,
  Clock3,
  FileText,
  Landmark,
  LoaderCircle,
  ScrollText,
} from "lucide-react";
import type { DocumentStatus, DocumentType } from "./types";

export const TYPE_LABELS: Record<string, string> = {
  court_order: "Судебный приказ",
  writ: "Исполнительный лист",
  execution_writ: "Исполнительный лист",
  enforcement_writ: "Исполнительный лист",
  fssp: "Постановление ФССП",
  fssp_order: "Постановление ФССП",
  legal_act: "Судебный акт",
  other: "Судебный акт",
  unknown: "Тип не определён",
};

export const typeLabel = (type: DocumentType) =>
  TYPE_LABELS[type] || type || "Определяется";

const FIELD_LABELS: Record<string, string> = {
  "тип документа": "Тип документа",
  улица: "Улица",
  дом: "Дом",
  кв: "Квартира",
  фамилия: "Фамилия",
  имя: "Имя",
  отчетство: "Отчество",
  фио: "ФИО должника",
  "дата рождения": "Дата рождения",
  паспорт: "Паспорт",
  снилс: "СНИЛС",
  инн: "ИНН",
  дело_номер: "Номер дела",
  дело_дата: "Дата судебного акта",
  период_дз_начало: "Начало периода задолженности",
  период_дз_оконч: "Конец периода задолженности",
  дз_осн: "Основной долг, ₽",
  дз_пени: "Пени, ₽",
  дз_пошлина: "Госпошлина, ₽",
  "соответчики_кол-во": "Количество соответчиков",
  соответчики_фио: "ФИО соответчиков",
  FileName: "Имя файла",
  DocType: "Код типа постановления",
  DocType2: "Тип постановления",
  DebtorType: "Тип должника",
  DocDate: "Дата постановления",
  IdDebtText: "Содержание требования",
  IdDocNo: "Номер исполнительного документа",
  IdDocDate: "Дата исполнительного документа",
  IdDeloNo: "Номер дела",
  IdDeloDate: "Дата судебного акта",
  IdDebtSum: "Сумма взыскания, ₽",
  IpNo: "Номер исполнительного производства",
  IdType: "Тип исполнительного документа",
  DbtrAdr: "Адрес должника",
  street: "Улица",
  dom: "Дом",
  kv: "Квартира",
  DbtrName: "Наименование / ФИО должника",
  date_start: "Начало периода задолженности",
  date_end: "Конец периода задолженности",
  rub_deb: "Основной долг, ₽",
  rub_peni: "Пени, ₽",
  rub_poshlina: "Госпошлина, ₽",
  rub_post: "Почтовые расходы, ₽",
};

export const fieldLabel = (column: string) => FIELD_LABELS[column] || column;
export const prettyDate = (date?: string) => {
  if (!date) return "—";
  const parsed = new Date(date);
  if (Number.isNaN(parsed.valueOf())) return date;
  return parsed.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
};
export const prettyNumber = (value: number) => value.toLocaleString("ru-RU");
export const percent = (value: number) =>
  `${Math.round(value <= 1 ? value * 100 : value)}%`;
export const messageOf = (error: unknown) =>
  error instanceof Error
    ? error.message
    : "Произошла ошибка. Попробуйте ещё раз.";

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const options = {
    ready: { label: "Готово", Icon: Check },
    review: { label: "На проверку", Icon: AlertCircle },
    processing: { label: "Обработка", Icon: LoaderCircle },
    queued: { label: "В очереди", Icon: Clock3 },
    error: { label: "Ошибка", Icon: AlertCircle },
  };
  const { label, Icon } = options[status] || options.queued;
  return (
    <span className={`status-badge status-${status}`}>
      <Icon size={12} className={status === "processing" ? "spin" : ""} />
      {label}
    </span>
  );
}

export function FileIcon({
  filename,
  type,
}: {
  filename: string;
  type?: string;
}) {
  const xml = filename.toLowerCase().endsWith(".xml");
  const writ = ["writ", "enforcement_writ", "execution_writ"].includes(
    type || "",
  );
  const fssp = ["fssp", "fssp_order"].includes(type || "");
  const Icon = fssp ? Landmark : writ ? ScrollText : FileText;
  return (
    <span
      className={`file-icon ${fssp ? "fssp" : writ ? "writ" : xml ? "xml" : ""}`}
    >
      <Icon size={21} strokeWidth={1.6} aria-hidden="true" />
    </span>
  );
}

export function Loading({ label = "Загружаем данные…" }: { label?: string }) {
  return (
    <div className="loading">
      <LoaderCircle size={23} className="spin" />
      <span>{label}</span>
    </div>
  );
}

export function Empty({
  icon: Icon = FileText,
  title,
  children,
}: {
  icon?: typeof FileText;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <Icon size={31} strokeWidth={1.35} />
      </div>
      <h3>{title}</h3>
      <div className="empty-description">{children}</div>
    </div>
  );
}

export function useDialog(
  ref: RefObject<HTMLDivElement | null>,
  onClose: () => void,
) {
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    ref.current?.focus();
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab" || !ref.current) return;
      const focusable = Array.from(
        ref.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]',
        ),
      );
      const first = focusable[0];
      const last = focusable.at(-1);
      if (!first || !last) return;
      if (
        event.shiftKey &&
        (document.activeElement === first ||
          document.activeElement === ref.current)
      ) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", handleKey);
    return () => {
      document.body.style.overflow = oldOverflow;
      document.removeEventListener("keydown", handleKey);
      previous?.focus();
    };
  }, [ref, onClose]);
}
