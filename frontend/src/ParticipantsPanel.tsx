import { useEffect, useRef, useState } from "react";
import { CheckCheck, ExternalLink, RefreshCw } from "lucide-react";
import { request } from "./api";
import { fieldLabel, messageOf, prettyDate } from "./ui";
import type { SourceTarget } from "./types";

export type ParticipantFact = {
  value: string | null;
  status: string;
  evidence: SourceTarget & { locator?: string | null };
};
export type Participant = {
  id: string;
  kind: string;
  roles: string[];
  selectable: boolean;
  fields: Record<string, ParticipantFact>;
  mentions: { context: string; role: string; source: SourceTarget }[];
  warnings: string[];
};
export type ParticipantPage = {
  revision: number;
  version: string;
  items: Participant[];
  truncated: boolean;
  roles: Record<string, string>;
  labels: Record<string, string>;
  can_select: boolean;
  selection: null | {
    participant_id: string;
    current: boolean;
    actor: string;
    created_at: string;
  };
};
type Preview = {
  revision: number;
  participant_id: string;
  changes: Record<string, { before: { value: unknown }; after: unknown }>;
  corrected_fields: string[];
};
type Props = {
  id: string;
  revision: number;
  hasFieldEdits: boolean;
  onSource: (source: SourceTarget) => void;
  onSaved: () => Promise<void>;
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
  onRefresh: () => Promise<void>;
};
const display = (value: unknown) =>
  value == null || value === "" ? "Не указано" : String(value);

export default function ParticipantsPanel({
  id,
  revision,
  hasFieldEdits,
  onSource,
  onSaved,
  onDirty,
  onBusy,
  onRefresh,
}: Props) {
  const [data, setData] = useState<ParticipantPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [replace, setReplace] = useState(false);
  const [version, setVersion] = useState(0);
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const previewPanel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (preview) {
      previewPanel.current?.focus({ preventScroll: true });
      previewPanel.current?.scrollIntoView?.({ block: "start" });
    }
  }, [preview]);
  useEffect(() => {
    const abort = new AbortController();
    setData(null);
    setError("");
    setLoading(true);
    setPreview(null);
    setReplace(false);
    request<ParticipantPage>(`/documents/${id}/participants`, {
      signal: abort.signal,
    })
      .then((value) => {
        if (!abort.signal.aborted) setData(value);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setError(messageOf(e));
      })
      .finally(() => {
        if (!abort.signal.aborted) setLoading(false);
      });
    return () => abort.abort();
  }, [id, revision, version]);
  useEffect(() => {
    onDirty(!!preview);
    return () => onDirty(false);
  }, [preview, onDirty]);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  async function reload() {
    await onRefresh();
    setVersion((v) => v + 1);
  }
  async function prepare(item: Participant) {
    setBusy(true);
    setError("");
    setReplace(false);
    try {
      setPreview(
        await request<Preview>(`/documents/${id}/participants/preview`, {
          method: "POST",
          body: JSON.stringify({
            revision: data!.revision,
            participant_id: item.id,
          }),
        }),
      );
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  async function apply() {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      await request(`/documents/${id}/participants/selection`, {
        method: "PUT",
        body: JSON.stringify({
          revision: preview.revision,
          participant_id: preview.participant_id,
          confirmed: true,
          replace_corrected: replace,
        }),
      });
      setPreview(null);
      setReplace(false);
      await onSaved();
      setVersion((v) => v + 1);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  const changedVersion = !!data && data.revision !== revision;
  const filtered =
    data?.items.filter(
      (p) =>
        (filter !== "debtor" || p.selectable) &&
        (!query.trim() ||
          Object.values(p.fields).some((f) =>
            String(f.value || "")
              .toLocaleLowerCase()
              .includes(query.trim().toLocaleLowerCase()),
          )),
    ) || [];
  return (
    <section className="participants-panel" aria-label="Карточки участников">
      <div className="participants-heading">
        <h3>Участники по источникам</h3>
        <button
          className="icon-button small"
          aria-label="Обновить карточки участников"
          disabled={busy || loading}
          onClick={() => void reload()}
        >
          <RefreshCw size={15} />
        </button>
      </div>
      <p className="section-hint">
        Записи из карточек, требований и реквизитов документа. Сверьте роль и
        идентификаторы перед выбором должника для реестра.
      </p>
      {error && (
        <p role="alert" className="inline-error">
          {error} Обновите карточки, если документ изменился.
        </p>
      )}
      {loading && <p role="status">Загружаем участников…</p>}
      {changedVersion && (
        <p role="alert" className="inline-error">
          Документ обновился. Обновите карточку перед выбором.
        </p>
      )}
      {hasFieldEdits && (
        <p className="participants-notice">
          В полях есть несохранённые правки. Сохраните их перед выбором
          должника.
        </p>
      )}
      {data?.selection && (
        <p
          className={`participants-selection ${data.selection.current ? "" : "participants-notice"}`}
        >
          {data.selection.current
            ? "Должник для реестра выбран"
            : "Прежний выбор требует повторной сверки"}{" "}
          · {data.selection.actor} · {prettyDate(data.selection.created_at)}
        </p>
      )}
      {data && !data.selection && (
        <p className="section-hint">
          Явный выбор должника ещё не сохранён. В реестре остаются прежние
          извлечённые или исправленные реквизиты.
        </p>
      )}
      {data?.truncated && (
        <p role="alert" className="participants-notice">
          Достигнут предел выдачи. Показаны первые 200 карточек и до 100
          упоминаний каждой. Проверьте полный документ.
        </p>
      )}
      {preview && (
        <section
          ref={previewPanel}
          tabIndex={-1}
          className="participant-preview"
          aria-label="Перенос реквизитов должника"
        >
          <h4>Проверьте перенос в реестр</h4>
          <p>
            Отсутствующие у выбранной записи сведения будут очищены. Суммы,
            номера дел и состав группы останутся прежними.
          </p>
          <dl>
            {Object.entries(preview.changes).map(([key, change]) => (
              <div key={key}>
                <dt>{fieldLabel(key)}</dt>
                <dd>
                  <span>{display(change.before.value)}</span>
                  <span aria-label="будет">→</span>
                  <strong>
                    {change.after == null
                      ? change.before.value == null
                        ? "Останется пустым"
                        : "Нет у выбранной записи — очистить"
                      : display(change.after)}
                  </strong>
                </dd>
              </div>
            ))}
          </dl>
          {preview.corrected_fields.length > 0 && (
            <label className="participant-overwrite">
              <input
                type="checkbox"
                checked={replace}
                onChange={(e) => setReplace(e.target.checked)}
              />
              Заменить ранее исправленные реквизиты:{" "}
              {preview.corrected_fields.map(fieldLabel).join(", ")}
            </label>
          )}
          <p className="section-hint">
            Выбор не подтверждает весь документ и не исключает других должников
            из обязательства.
          </p>
          <div className="participant-preview-actions">
            <button
              className="button primary small"
              disabled={
                busy ||
                (preview.corrected_fields.length > 0 && !replace) ||
                changedVersion ||
                hasFieldEdits
              }
              onClick={() => void apply()}
            >
              {busy ? "Сохраняем…" : "Применить выбор должника"}
            </button>
            <button
              className="button secondary small"
              disabled={busy}
              onClick={() => setPreview(null)}
            >
              Отменить перенос
            </button>
          </div>
        </section>
      )}
      {data && (
        <>
          <div className="participants-filters">
            <label>
              Поиск участника
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="ФИО, наименование, идентификатор"
              />
            </label>
            <label>
              Роль
              <select
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="all">Все записи · {data.items.length}</option>
                <option value="debtor">
                  Должники · {data.items.filter((p) => p.selectable).length}
                </option>
              </select>
            </label>
          </div>
          {!filtered.length && (
            <p className="section-hint">
              {data.items.length
                ? "По этим условиям участников нет."
                : "Уверенные записи участников не найдены. Проверьте оригинал; реквизиты можно уточнить во вкладке «Поля»."}
            </p>
          )}
          <div className="participant-list">
            {filtered.map((item) => {
              const selected =
                data.selection?.current &&
                data.selection.participant_id === item.id;
              const keys = item.roles.every((r) =>
                ["judge", "bailiff"].includes(r),
              )
                ? []
                : item.kind === "person"
                  ? ["birth_date", "inn", "snils", "passport", "address"]
                  : ["inn", "ogrn", "kpp", "address"];
              for (const k of Object.keys(item.fields))
                if (k !== "name" && !keys.includes(k)) keys.push(k);
              function source(f: ParticipantFact) {
                onSource({ ...f.evidence, revision: data!.revision });
              }
              return (
                <article
                  className={`participant-card ${selected ? "is-selected" : ""}`}
                  key={item.id}
                  aria-label={item.fields.name.value || "Участник"}
                >
                  <header>
                    <div className="participant-roles">
                      {item.roles.map((role) => (
                        <span key={role}>{data.roles[role] || role}</span>
                      ))}
                      {selected && (
                        <strong>
                          <CheckCheck size={13} />
                          Для реестра
                        </strong>
                      )}
                    </div>
                    <h4>{item.fields.name.value}</h4>
                    <button
                      className="link-button"
                      onClick={() => source(item.fields.name)}
                    >
                      <ExternalLink size={13} />
                      Источник ФИО / наименования · стр.{" "}
                      {item.fields.name.evidence.page}
                    </button>
                  </header>
                  {item.warnings.map((w) => (
                    <p className="participants-notice" key={w}>
                      {w}
                    </p>
                  ))}
                  <dl>
                    {keys.map((key) => {
                      const f = item.fields[key];
                      return (
                        <div key={key}>
                          <dt>{data.labels[key] || key}</dt>
                          <dd>
                            {f?.evidence ? (
                              <button
                                className="participant-source"
                                aria-label={`Источник: ${data.labels[key] || key}, ${item.fields.name.value}`}
                                onClick={() => source(f)}
                              >
                                <span>
                                  {f.value == null ? "Не прочитано" : f.value}
                                </span>
                                <small>стр. {f.evidence.page} →</small>
                              </button>
                            ) : (
                              <span className="participant-missing">
                                Не найдено
                              </span>
                            )}
                          </dd>
                        </div>
                      );
                    })}
                  </dl>
                  <details>
                    <summary>
                      Упоминания и роли в источнике · {item.mentions.length}
                    </summary>
                    <ul>
                      {item.mentions.map((m, n) => (
                        <li key={`${m.source.page}:${m.source.start}:${n}`}>
                          <button
                            className="link-button"
                            onClick={() =>
                              onSource({ ...m.source, revision: data.revision })
                            }
                          >
                            {m.context} · {data.roles[m.role] || m.role} · стр.{" "}
                            {m.source.page}
                          </button>
                          <blockquote>{m.source.quote}</blockquote>
                        </li>
                      ))}
                    </ul>
                  </details>
                  {item.selectable && data.can_select && (
                    <button
                      className="button secondary small"
                      disabled={
                        busy ||
                        !!preview ||
                        hasFieldEdits ||
                        changedVersion ||
                        !!selected
                      }
                      onClick={() => void prepare(item)}
                    >
                      {selected
                        ? "Выбран для реестра"
                        : "Выбрать должником для реестра"}
                    </button>
                  )}
                </article>
              );
            })}
          </div>
          <p className="section-hint">
            Нечитаемые фрагменты и различия написания могут оставлять пропуски
            или отдельные записи. Полноту списка проверяйте по оригиналу.
          </p>
        </>
      )}
    </section>
  );
}
