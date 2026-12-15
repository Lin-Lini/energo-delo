import { useEffect, useState } from "react";
import type { ReactNode, RefObject } from "react";
import {
  AlertCircle,
  Check,
  Clock3,
  FileText,
  Landmark,
  LoaderCircle,
  ScrollText,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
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
  "соответчики_кол-во": "Должников в группе",
  соответчики_фио: "ФИО должников группы",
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

export const messageOf = (error: unknown) =>
  error instanceof Error
    ? error.message
    : "Произошла ошибка. Попробуйте ещё раз.";

export const shortFilename = (filename: string) =>
  filename.split("/").at(-1) || filename;

export const isXml = (filename: string) =>
  filename.toLowerCase().endsWith(".xml");

/** Значение, которое обновляется только после паузы во вводе. */
export function useDebouncedValue<T>(value: T, delay = 250) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

const STATUS_OPTIONS: Record<
  DocumentStatus,
  { label: string; Icon: LucideIcon }
> = {
  ready: { label: "Готово", Icon: Check },
  review: { label: "На проверку", Icon: AlertCircle },
  processing: { label: "Обработка", Icon: LoaderCircle },
  queued: { label: "В очереди", Icon: Clock3 },
  error: { label: "Ошибка", Icon: AlertCircle },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const { label, Icon } = STATUS_OPTIONS[status] || STATUS_OPTIONS.queued;
  return (
    <span className={`badge badge-${status}`}>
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
  const writ = ["writ", "enforcement_writ", "execution_writ"].includes(
    type || "",
  );
  const fssp = ["fssp", "fssp_order"].includes(type || "") || isXml(filename);
  const Icon = fssp ? Landmark : writ ? ScrollText : FileText;
  const tone = fssp ? "fssp" : writ ? "writ" : "court";
  return (
    <span className={`file-icon file-icon-${tone}`}>
      <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
    </span>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  section,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  section?: { index: string; label: string };
}) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        {section && (
          <div className="page-kicker">
            <span>{section.index}</span>
            <i aria-hidden="true" />
            {section.label}
          </div>
        )}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </header>
  );
}

export function Loading({ label = "Загружаем данные…" }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <LoaderCircle size={22} className="spin" />
      <span>{label}</span>
    </div>
  );
}

export function Empty({
  icon: Icon = FileText,
  title,
  children,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon">
        <Icon size={26} strokeWidth={1.6} />
      </span>
      <h3>{title}</h3>
      {children && <div className="empty-body">{children}</div>}
    </div>
  );
}

/** Фокус внутри модального окна, закрытие по Escape и блокировка прокрутки страницы. */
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
      // A nested Radix alert handles Escape itself and may synchronously unmount.
      // Do not let the parent dialog immediately reopen it or steal its Tab key.
      if (
        event.defaultPrevented ||
        (event.target instanceof Element &&
          event.target.closest('[role="alertdialog"]'))
      )
        return;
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
