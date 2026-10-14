import { useEffect, useState } from "react";
import { CalendarClock, Plus, Trash2 } from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import type {
  DeadlineInput,
  DeadlineCalculation,
  DeadlineOptions,
} from "./legalTypes";

export function cleanDeadline(value: DeadlineInput): DeadlineInput {
  return {
    ...value,
    receipt_note: value.receipt_note.trim(),
    additional_nonworking: value.additional_nonworking.map((d) => ({
      ...d,
      reason: d.reason.trim(),
    })),
  };
}
export function calendarDate(value: string) {
  return new Date(value + "T12:00:00Z").toLocaleDateString("ru-RU", {
    timeZone: "UTC",
  });
}

type Props = {
  value: DeadlineInput;
  result: DeadlineCalculation | null;
  onChange: (value: DeadlineInput) => void;
  onResult: (result: DeadlineCalculation | null) => void;
  saved: boolean;
};

export default function DeadlineCalculator({
  value,
  result,
  onChange,
  onResult,
  saved,
}: Props) {
  const [options, setOptions] = useState<DeadlineOptions | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let live = true;
    setError("");
    void request<DeadlineOptions>("/deadlines/options")
      .then((data) => {
        if (live) setOptions(data);
      })
      .catch((e) => {
        if (live) setError(messageOf(e));
      });
    return () => {
      live = false;
    };
  }, [retry]);
  const normalized = JSON.stringify(cleanDeadline(value));
  useEffect(() => {
    if (saved) {
      setPending(false);
      return;
    }
    let live = true;
    onResult(null);
    const input = JSON.parse(normalized) as DeadlineInput;
    if (
      !input.rule_id ||
      !input.received_on ||
      input.receipt_note.length < 3 ||
      input.additional_nonworking.some((d) => !d.date || d.reason.length < 3)
    ) {
      setPending(false);
      return;
    }
    setPending(true);
    setError("");
    const timer = setTimeout(() => {
      void request<DeadlineCalculation>("/deadlines/calculate", {
        method: "POST",
        body: normalized,
      })
        .then((data) => {
          if (live) onResult(data);
        })
        .catch((e) => {
          if (live) setError(messageOf(e));
        })
        .finally(() => {
          if (live) setPending(false);
        });
    }, 250);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [normalized, onResult, saved]);
  function change<K extends keyof DeadlineInput>(
    key: K,
    next: DeadlineInput[K],
  ) {
    onChange({
      ...value,
      [key]: next,
      confirmed: key === "confirmed" ? Boolean(next) : false,
    });
  }
  const rule =
    saved && result
      ? result.rule
      : options?.rules.find((r) => r.id === value.rule_id);
  return (
    <section
      className="deadline-calculator"
      aria-label="Расчёт процессуального срока"
    >
      <div className="legal-section-heading">
        <h3>
          <CalendarClock size={20} /> Процессуальный срок
        </h3>
      </div>
      <p className="deadline-intro">
        Укажите подтверждённое событие. Срок пересчитывается автоматически,
        начиная со следующего дня.
      </p>
      {error && (
        <div className="notice notice-danger" role="alert">
          {error}
          {!options && (
            <button
              type="button"
              className="button ghost small"
              onClick={() => setRetry((n) => n + 1)}
            >
              Повторить загрузку правил
            </button>
          )}
        </div>
      )}
      {!options && !error && <p role="status">Загрузка правил…</p>}
      {options && (
        <>
          <label>
            Правило расчёта
            <select
              value={value.rule_id}
              onChange={(e) => change("rule_id", e.target.value)}
              required
            >
              <option value="">Выберите действие и вид производства</option>
              {options.rules.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          {rule && (
            <div className="deadline-rule">
              <strong>{rule.basis}</strong>
              <p>{rule.condition}</p>
            </div>
          )}
          <div className="legal-form-grid">
            <label>
              {rule?.anchor_label || "Дата получения / исходного события"}
              <input
                type="date"
                required
                min="2026-01-01"
                max="2027-12-31"
                value={value.received_on}
                onChange={(e) => change("received_on", e.target.value)}
              />
            </label>
            <label>
              Часовой пояс суда или органа
              <select
                value={value.timezone}
                onChange={(e) => change("timezone", e.target.value)}
              >
                {Object.entries(options.timezones).map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            Чем подтверждена дата
            <input
              required
              minLength={3}
              maxLength={500}
              value={value.receipt_note}
              placeholder="Например, уведомление о вручении, страница 1"
              onChange={(e) => change("receipt_note", e.target.value)}
            />
          </label>
          <details className="deadline-details">
            <summary>
              Региональные и дополнительные нерабочие дни (
              {value.additional_nonworking.length})
            </summary>
            <p>
              Добавляйте только дни, применимые к этому суду или органу, с
              указанием нормативного основания.
            </p>
            {value.additional_nonworking.map((d, index) => (
              <div className="deadline-extra" key={index}>
                <label>
                  Нерабочая дата {index + 1}
                  <input
                    type="date"
                    required
                    min="2026-01-01"
                    max="2027-12-31"
                    value={d.date}
                    onChange={(e) =>
                      change(
                        "additional_nonworking",
                        value.additional_nonworking.map((old, i) =>
                          i === index ? { ...old, date: e.target.value } : old,
                        ),
                      )
                    }
                  />
                </label>
                <label>
                  Основание нерабочего дня {index + 1}
                  <input
                    required
                    minLength={3}
                    maxLength={200}
                    value={d.reason}
                    onChange={(e) =>
                      change(
                        "additional_nonworking",
                        value.additional_nonworking.map((old, i) =>
                          i === index
                            ? { ...old, reason: e.target.value }
                            : old,
                        ),
                      )
                    }
                  />
                </label>
                <button
                  type="button"
                  className="button ghost small"
                  aria-label={`Удалить нерабочий день ${index + 1}`}
                  onClick={() =>
                    change(
                      "additional_nonworking",
                      value.additional_nonworking.filter((_, i) => i !== index),
                    )
                  }
                >
                  <Trash2 size={16} />
                </button>
              </div>
            ))}
            <button
              type="button"
              className="button secondary small"
              disabled={value.additional_nonworking.length >= 30}
              onClick={() =>
                change("additional_nonworking", [
                  ...value.additional_nonworking,
                  { date: "", reason: "" },
                ])
              }
            >
              <Plus size={16} /> Добавить день
            </button>
          </details>
          <label className="deadline-confirm">
            <input
              type="checkbox"
              checked={value.confirmed}
              onChange={(e) => change("confirmed", e.target.checked)}
            />
            <span>
              Подтверждаю исходную дату, применимость правила и календаря;
              исключения проверены
            </span>
          </label>
          {pending && <p role="status">Пересчитываем срок…</p>}
          {result && (
            <div className="deadline-result" aria-live="polite">
              <span>Последний день</span>
              <strong className="deadline-date">
                {calendarDate(result.due_date)}
              </strong>
              <p>
                {result.counted_days} рабочих дней · пропущено{" "}
                {result.skipped_days} нерабочих ·{" "}
                {options.timezones[value.timezone]}
              </p>
              <p>
                Начало отсчёта: {calendarDate(result.starts_on)}. Первый
                учтённый день: {calendarDate(result.first_counted_on)}.
              </p>
              {!value.confirmed && (
                <p className="deadline-unconfirmed">
                  Предварительный расчёт. Для сохранения подтвердите исходные
                  сведения.
                </p>
              )}
              <details className="deadline-details">
                <summary>Как получена дата</summary>
                <ol className="deadline-trace">
                  {result.trace.map((d) => (
                    <li
                      key={d.date}
                      className={d.counted ? "" : "deadline-skipped"}
                    >
                      <time dateTime={d.date}>{calendarDate(d.date)}</time>
                      <span>
                        {d.counted
                          ? `${d.number}. ${d.reason}`
                          : `Пропуск · ${d.reason}`}
                      </span>
                    </li>
                  ))}
                </ol>
              </details>
            </div>
          )}
          <details className="deadline-details">
            <summary>Источники, календарь и границы расчёта</summary>
            <p>
              Правила проверены{" "}
              {result ? calendarDate(result.verified_on) : "14.10.2026"} ·
              версия {result?.version || options.version} · календарь РФ
              2026–2027.
            </p>
            <ul>
              {(result?.limits || options.limits).map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
            <ul>
              {(result?.sources || options.sources).map((s) => (
                <li key={s.url}>
                  <a href={s.url} target="_blank" rel="noreferrer">
                    {s.title}
                  </a>
                </li>
              ))}
            </ul>
          </details>
          <p className="deadline-cutoff">
            При личной подаче учитывайте часы работы суда или органа. Расчёт и
            сведения о получении сохранятся вместе с поручением.
          </p>
        </>
      )}
    </section>
  );
}
