import { useEffect, useRef } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { ReviewStep } from "./reviewPlan";

export default function ReviewChecklist({
  steps,
  activeId,
  hasSource,
  reviewed,
  onSelect,
  onSearch,
  onParticipants,
}: {
  steps: ReviewStep[];
  activeId: string | null;
  hasSource: boolean;
  reviewed: boolean;
  onSelect: (step: ReviewStep | null) => void;
  onSearch: () => void;
  onParticipants?: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const index = steps.findIndex((s) => s.id === activeId);
  const active = steps[index];
  useEffect(() => {
    if (activeId) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [activeId]);
  if (!steps.length) return null;
  return (
    <section className="review-route" aria-labelledby="review-route-title">
      <header>
        <h3 id="review-route-title">Что сверить</h3>
        <span>Пунктов: {steps.length}</span>
      </header>
      {reviewed && (
        <p className="review-route-note">
          Документ подтверждён сотрудником. Замечания обработки сохранены для
          истории.
        </p>
      )}
      {active ? (
        <>
          <div
            className="review-route-navigation"
            role="group"
            aria-label="Переход между пунктами сверки"
          >
            <button
              className="icon-button small"
              aria-label="Предыдущий пункт сверки"
              disabled={index === 0}
              onClick={() => onSelect(steps[index - 1])}
            >
              <ChevronLeft size={16} />
            </button>
            <span>
              Пункт {index + 1} из {steps.length}
            </span>
            <button
              className="icon-button small"
              aria-label="Следующий пункт сверки"
              disabled={index === steps.length - 1}
              onClick={() => onSelect(steps[index + 1])}
            >
              <ChevronRight size={16} />
            </button>
            <button className="link-button" onClick={() => onSelect(null)}>
              Все пункты
            </button>
          </div>
          <h4 tabIndex={-1} ref={heading}>
            {active.title}
          </h4>
          <ul className="review-route-reasons">
            {active.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
          <div className="review-route-guidance">
            {active.guidance.map((hint) => (
              <p key={hint}>{hint}</p>
            ))}
          </div>
          {!hasSource && (
            <p className="review-route-note">
              Точная цитата для этого пункта не привязана. Найдите нужный
              фрагмент поиском по всем страницам.
            </p>
          )}
          <button className="link-button" onClick={onSearch}>
            <Search size={14} />
            Поиск по всем страницам
          </button>
          {onParticipants &&
            (active.id === "participants" ||
              active.fields.some((k) =>
                ["фио", "инн", "дата рождения", "DbtrName"].includes(k),
              )) && (
              <button className="link-button" onClick={onParticipants}>
                Открыть карточки участников →
              </button>
            )}
        </>
      ) : (
        <ol className="review-route-list">
          {steps.map((step, n) => (
            <li key={step.id}>
              <button onClick={() => onSelect(step)}>
                <span className="review-route-number" aria-hidden="true">
                  {n + 1}
                </span>
                <span>
                  <strong>{step.title}</strong>
                  <small>{step.reasons[0]}</small>
                </span>
                <ChevronRight size={16} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ol>
      )}
      <p className="review-route-note">
        Переходы между пунктами не подтверждают документ. После сверки сохраните
        правки и нажмите «Проверено».
      </p>
    </section>
  );
}

export function BackToReview({ onClick }: { onClick: () => void }) {
  return (
    <button className="link-button" onClick={onClick}>
      <ArrowLeft size={14} />
      Вернуться к пункту сверки
    </button>
  );
}
