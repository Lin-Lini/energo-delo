import { Fragment } from "react";
import {
  Activity,
  LayoutList,
  Mail,
  MessageSquare,
  Settings2,
  ClipboardList,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Overview, PageName } from "./types";
import BrandMark from "./BrandMark";

type NavItem = {
  page: PageName;
  label: string;
  shortLabel: string;
  icon: LucideIcon;
};

export const NAV_ITEMS: NavItem[] = [
  {
    page: "legal",
    label: "Рабочая очередь юриста",
    shortLabel: "Работа",
    icon: ClipboardList,
  },
  {
    page: "registry",
    label: "Реестр документов",
    shortLabel: "Реестр",
    icon: LayoutList,
  },
  {
    page: "copilot",
    label: "Помощник",
    shortLabel: "Помощник",
    icon: MessageSquare,
  },
  { page: "mail", label: "Почта юристу", shortLabel: "Почта", icon: Mail },
  {
    page: "quality",
    label: "Качество извлечения",
    shortLabel: "Качество",
    icon: Activity,
  },
  {
    page: "settings",
    label: "Настройки",
    shortLabel: "Настройки",
    icon: Settings2,
  },
];

export type ServiceStatus = {
  tone: "ok" | "busy" | "error" | "checking";
  label: string;
  mode: string;
};

export function serviceStatus(
  overview: Overview | null,
  connectionError: string,
): ServiceStatus {
  const mode =
    overview && overview.model.provider !== "local"
      ? "OCR + модель через API"
      : "Локальная обработка";
  if (connectionError) return { tone: "error", label: "Нет связи", mode };
  if (!overview)
    return {
      tone: "checking",
      label: "Подключаемся…",
      mode: "Проверяем готовность сервиса",
    };
  if (overview?.processing)
    return { tone: "busy", label: "Идёт обработка", mode };
  return { tone: "ok", label: "Готов к работе", mode };
}

type NavProps = {
  view: PageName;
  onNavigate: (page: PageName) => void;
  /** Счётчики рядом с пунктами меню, например число документов. */
  counters: Partial<Record<PageName, number>>;
  /** Пункты, которым нужно внимание пользователя. */
  alerts: Partial<Record<PageName, boolean>>;
};

export function Sidebar({
  view,
  onNavigate,
  counters,
  alerts,
  status,
}: NavProps & { status: ServiceStatus }) {
  return (
    <aside className="sidebar">
      <button
        className="brand"
        onClick={() => onNavigate("registry")}
        aria-label="ЭнергоДело — на главную"
      >
        <BrandMark />
        <span className="brand-text">
          <strong>ЭнергоДело</strong>
          <small>Судебные документы</small>
        </span>
      </button>

      <nav className="sidebar-nav" aria-label="Основная навигация">
        {NAV_ITEMS.map(({ page, label, icon: Icon }, index) => (
          <Fragment key={page}>
            {(page === "legal" || page === "quality") && (
              <span className="sidebar-group-label">
                {page === "legal" ? "Рабочее пространство" : "Сервис"}
              </span>
            )}
            <button
              className="sidebar-link"
              aria-label={`${label}${counters[page] ? ` ${counters[page]}` : ""}`}
              aria-current={view === page ? "page" : undefined}
              title={label}
              onClick={() => onNavigate(page)}
            >
              <span className="sidebar-link-index" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
              <span className="sidebar-link-icon">
                <Icon size={19} strokeWidth={1.8} />
                {alerts[page] && <i className="alert-dot" />}
              </span>
              <span className="sidebar-link-label">
                {page === "legal" ? "Рабочая очередь" : label}
              </span>
              {!!counters[page] && (
                <span className="sidebar-counter">{counters[page]}</span>
              )}
            </button>
          </Fragment>
        ))}
      </nav>

      <div className={`service-status service-status-${status.tone}`}>
        <span className="status-dot" aria-hidden="true" />
        <span className="service-status-text">
          <strong>{status.label}</strong>
          <small>{status.mode}</small>
        </span>
      </div>
    </aside>
  );
}

export function MobileHeader({ status }: { status: ServiceStatus }) {
  return (
    <header className="mobile-header">
      <span className="brand">
        <BrandMark />
        <span className="brand-text">
          <strong>ЭнергоДело</strong>
        </span>
      </span>
      <span
        className={`mobile-status service-status-${status.tone}`}
        title={status.mode}
      >
        <span className="status-dot" aria-hidden="true" />
        {status.label}
      </span>
    </header>
  );
}

export function BottomNav({ view, onNavigate, alerts }: NavProps) {
  return (
    <nav className="bottom-nav" aria-label="Основная навигация">
      {NAV_ITEMS.map(({ page, shortLabel, icon: Icon }) => (
        <button
          key={page}
          className="bottom-nav-link"
          aria-current={view === page ? "page" : undefined}
          onClick={() => onNavigate(page)}
        >
          <span className="bottom-nav-icon">
            <Icon size={20} strokeWidth={1.8} />
            {alerts[page] && <i className="alert-dot" />}
          </span>
          <span className="bottom-nav-label">{shortLabel}</span>
        </button>
      ))}
    </nav>
  );
}
