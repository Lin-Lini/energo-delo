import { ArrowRight } from "lucide-react";

type QueueLensItem = {
  label: string;
  value: number | undefined;
  action: () => void;
  danger?: boolean;
};

/** Быстрый отбор с реальными счётчиками. Одинаковый компонент в сервисе и каталоге. */
export default function QueueLens({ items }: { items: QueueLensItem[] }) {
  return (
    <nav className="journey-overview" aria-label="Быстрый отбор документов">
      {items.map((item) => (
        <button
          type="button"
          key={item.label}
          className={`journey-overview-action ${item.danger && item.value ? "legal-stat-danger" : ""}`}
          onClick={item.action}
        >
          <span>{item.label}</span>
          <strong>{item.value ?? "—"}</strong>
          <span className="journey-overview-verb">
            Показать <ArrowRight size={14} />
          </span>
        </button>
      ))}
    </nav>
  );
}
