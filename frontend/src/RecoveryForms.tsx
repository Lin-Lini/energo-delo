import { useEffect, useRef, useState, type ReactNode } from "react";
import { request } from "./api";
import { messageOf, shortFilename } from "./ui";
import { localDateInput } from "./legalDates";
import type { WorkspaceOptions } from "./legalTypes";
import {
  documentChoice,
  ACTION_STATUSES,
  MATTER_ROLES,
  MATTER_STATUSES,
  type DocumentChoice,
  type MatterDetail,
  type MatterAction,
  type Proceeding,
} from "./recoveryTypes";

type FormProps = {
  options: WorkspaceOptions;
  onSaved: (id?: string) => void;
  onCancel: () => void;
  onDirty: (value: boolean) => void;
  onOpen?: (id: string) => void;
};
function useDraft<T extends object>(initial: () => T, props: FormProps) {
  const [form, setForm] = useState(initial);
  const [baseline, setBaseline] = useState(() => JSON.stringify(form));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(form) !== baseline;
  useEffect(() => props.onDirty(dirty), [dirty, props.onDirty]);
  useEffect(() => () => props.onDirty(false), [props.onDirty]);
  const change = <K extends keyof T>(name: K, value: T[K]) =>
    setForm((old) => ({ ...old, [name]: value }));
  async function save(send: () => Promise<{ id?: string }>) {
    setBusy(true);
    setError("");
    try {
      const result = await send();
      setBaseline(JSON.stringify(form));
      props.onDirty(false);
      props.onSaved(result.id);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return { form, change, save, error, busy, dirty };
}
function Shell({
  title,
  error,
  busy,
  stale,
  readOnly = false,
  onSave,
  onCancel,
  children,
}: {
  title: string;
  error: string;
  busy: boolean;
  stale?: boolean;
  readOnly?: boolean;
  onSave: () => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  return (
    <form
      className="matter-editor"
      aria-label={title}
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy && !stale && !readOnly) onSave();
      }}
    >
      <h3>{title}</h3>
      {error && (
        <p className="notice notice-danger" role="alert">
          {error}
        </p>
      )}
      {stale && (
        <p className="notice notice-warning">
          Карточка обновлена. Правки остались в форме. Для новой версии закройте
          и снова откройте редактирование.
        </p>
      )}
      <fieldset disabled={busy || readOnly} className="matter-form-grid">
        {children}
      </fieldset>
      <div className="matter-editor-actions">
        <button className="button primary" disabled={busy || stale || readOnly}>
          {busy ? "Сохраняем…" : "Сохранить"}
        </button>
        <button
          type="button"
          className="button secondary"
          disabled={busy}
          onClick={onCancel}
        >
          Отменить
        </button>
      </div>
    </form>
  );
}
function Assignee({
  value,
  onChange,
  options,
  disabled = false,
  label = "Ответственный",
}: {
  value: string;
  onChange: (value: string) => void;
  options: WorkspaceOptions;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <label>
      {label}
      {options.assignees ? (
        <select
          disabled={disabled}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">Не назначен</option>
          {options.assignees.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      ) : (
        <input
          disabled={disabled}
          value={value}
          maxLength={120}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </label>
  );
}
function ProceedingSelect({
  matter,
  value,
  onChange,
  label = "Дело или ИП",
}: {
  matter: MatterDetail;
  value: string | null;
  onChange: (value: string | null) => void;
  label?: string;
}) {
  return (
    <label>
      {label}
      <select
        value={value || ""}
        onChange={(e) => onChange(e.target.value || null)}
      >
        <option value="">Взыскание в целом</option>
        {matter.proceedings.map((p) => (
          <option key={p.id} value={p.id}>
            {p.kind === "court" ? "Дело" : "ИП"} {p.number} · {p.authority}
          </option>
        ))}
      </select>
    </label>
  );
}

export function MatterForm(
  props: FormProps & { matter?: MatterDetail; seed?: DocumentChoice | null },
) {
  const [revision] = useState(props.matter?.revision);
  const [requestId] = useState(() => crypto.randomUUID().replaceAll("-", ""));
  const draft = useDraft(
    () => ({
      title:
        props.matter?.title ||
        (props.seed ? `Взыскание · ${shortFilename(props.seed.filename)}` : ""),
      company: props.matter?.company || "",
      company_role: props.matter?.company_role || "",
      counterparty: props.matter?.counterparty || "",
      account: props.matter?.account || "",
      contract: props.matter?.contract || "",
      owner:
        props.matter?.owner ||
        (props.options.role === "lawyer" ? props.options.actor : ""),
      status: props.matter?.status || "active",
      notes: props.matter?.notes || "",
      confirmed: false,
    }),
    props,
  );
  const { form, change } = draft;
  useEffect(() => {
    change("confirmed", false);
  }, [props.seed?.id, props.seed?.revision]);
  return (
    <Shell
      title={props.matter ? "Реквизиты взыскания" : "Новое взыскание"}
      {...draft}
      stale={!!props.matter && revision !== props.matter.revision}
      onCancel={props.onCancel}
      onSave={() =>
        void draft.save(() => {
          const { confirmed, ...fields } = form;
          return request(
            props.matter ? `/recoveries/${props.matter.id}` : "/recoveries",
            {
              method: props.matter ? "PUT" : "POST",
              body: JSON.stringify(
                props.matter
                  ? { ...fields, revision }
                  : {
                      ...fields,
                      request_id: requestId,
                      ...(props.seed
                        ? {
                            document_id: props.seed.id,
                            document_revision: props.seed.revision,
                            confirmed,
                          }
                        : {}),
                    },
              ),
            },
          );
        })
      }
    >
      <label className="matter-wide">
        Название взыскания
        <input
          required
          minLength={3}
          maxLength={200}
          value={form.title}
          onChange={(e) => change("title", e.target.value)}
        />
      </label>
      <label>
        Компания
        <input
          required
          minLength={2}
          maxLength={200}
          value={form.company}
          onChange={(e) => change("company", e.target.value)}
        />
      </label>
      <label>
        Роль компании
        <select
          required
          value={form.company_role}
          onChange={(e) =>
            change("company_role", e.target.value as typeof form.company_role)
          }
        >
          <option value="">Выберите роль</option>
          {Object.entries(MATTER_ROLES).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Контрагент
        <input
          maxLength={200}
          value={form.counterparty}
          onChange={(e) => change("counterparty", e.target.value)}
        />
      </label>
      <Assignee
        value={form.owner}
        onChange={(v) => change("owner", v)}
        options={props.options}
        disabled={props.options.role === "lawyer"}
      />
      <label>
        Лицевой счёт
        <input
          maxLength={100}
          value={form.account}
          onChange={(e) => change("account", e.target.value)}
        />
      </label>
      <label>
        Договор
        <input
          maxLength={200}
          value={form.contract}
          onChange={(e) => change("contract", e.target.value)}
        />
      </label>
      <label>
        Статус взыскания
        <select
          value={form.status}
          onChange={(e) =>
            change("status", e.target.value as typeof form.status)
          }
        >
          {Object.entries(MATTER_STATUSES).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <p className="matter-note">
        Статус карточки не завершает поручения и не приостанавливает сроки.
      </p>
      <label className="matter-wide">
        Заметки по взысканию
        <textarea
          rows={3}
          maxLength={3000}
          value={form.notes}
          onChange={(e) => change("notes", e.target.value)}
        />
      </label>
      {props.seed && !props.matter && (
        <div className="matter-picked matter-wide">
          {props.onOpen && (
            <button
              type="button"
              className="link-button"
              onClick={() => props.onOpen!(props.seed!.id)}
            >
              Сверить документ перед привязкой
            </button>
          )}
          <label className="checkbox matter-wide">
            <input
              type="checkbox"
              required
              checked={form.confirmed}
              onChange={(e) => change("confirmed", e.target.checked)}
            />
            Подтверждаю принадлежность документа «
            {shortFilename(props.seed.filename)}» этому взысканию
          </label>
        </div>
      )}
    </Shell>
  );
}

export function ProceedingForm(
  props: FormProps & { matter: MatterDetail; entry?: Proceeding },
) {
  const [revision] = useState(props.matter.revision);
  const draft = useDraft(
    () => ({
      kind: props.entry?.kind || "court",
      number: props.entry?.number || "",
      authority: props.entry?.authority || "",
      stage: props.entry?.stage || "",
      status: props.entry?.status || "active",
      parent_id: props.entry?.parent_id || null,
      source_document_id: props.entry?.source_document_id || null,
      source_document_revision: props.entry?.source_document_revision ?? null,
      source_confirmed:
        !!props.entry?.source_document_id && !props.entry.source_changed,
    }),
    props,
  );
  const { form, change } = draft;
  return (
    <Shell
      title={props.entry ? "Изменить производство" : "Добавить дело или ИП"}
      {...draft}
      stale={revision !== props.matter.revision}
      onCancel={props.onCancel}
      onSave={() =>
        void draft.save(() =>
          request(
            `/recoveries/${props.matter.id}/proceedings${props.entry ? `/${props.entry.id}` : ""}`,
            {
              method: props.entry ? "PUT" : "POST",
              body: JSON.stringify({ ...form, revision }),
            },
          ),
        )
      }
    >
      <label>
        Вид производства
        <select
          value={form.kind}
          onChange={(e) => {
            change("kind", e.target.value as typeof form.kind);
            change("source_confirmed", false);
          }}
        >
          <option value="court">Судебное дело</option>
          <option value="enforcement">Исполнительное производство</option>
        </select>
      </label>
      <label>
        Номер производства
        <input
          required
          maxLength={120}
          value={form.number}
          onChange={(e) => {
            change("number", e.target.value);
            change("source_confirmed", false);
          }}
        />
      </label>
      <label className="matter-wide">
        Суд или орган ФССП
        <input
          required
          minLength={2}
          maxLength={250}
          value={form.authority}
          onChange={(e) => {
            change("authority", e.target.value);
            change("source_confirmed", false);
          }}
        />
      </label>
      <label>
        Стадия / описание
        <input
          maxLength={200}
          value={form.stage}
          onChange={(e) => change("stage", e.target.value)}
        />
      </label>
      <label>
        Состояние производства
        <select
          value={form.status}
          onChange={(e) =>
            change("status", e.target.value as typeof form.status)
          }
        >
          <option value="active">Действует</option>
          <option value="closed">Завершено</option>
        </select>
      </label>
      <label className="matter-wide">
        Предшествующее судебное дело
        <select
          value={form.parent_id || ""}
          onChange={(e) => change("parent_id", e.target.value || null)}
        >
          <option value="">Не указано</option>
          {props.matter.proceedings
            .filter((p) => p.kind === "court" && p.id !== props.entry?.id)
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.number} · {p.authority}
              </option>
            ))}
        </select>
      </label>
      <label className="matter-wide">
        Документ-основание
        <select
          value={form.source_document_id || ""}
          onChange={(e) => {
            const doc = props.matter.documents.find(
              (d) => d.document.id === e.target.value,
            )?.document;
            change("source_document_id", doc?.id || null);
            change("source_document_revision", doc?.revision ?? null);
            change("source_confirmed", false);
          }}
        >
          <option value="">Реквизиты внесены вручную</option>
          {props.matter.documents.map((d) => (
            <option key={d.document.id} value={d.document.id}>
              {shortFilename(d.document.filename)}
            </option>
          ))}
        </select>
      </label>
      {form.source_document_id && (
        <div className="matter-picked matter-wide">
          {props.onOpen && (
            <button
              type="button"
              className="link-button"
              onClick={() => props.onOpen!(form.source_document_id!)}
            >
              Открыть выбранное основание
            </button>
          )}
          <label className="checkbox matter-wide">
            <input
              type="checkbox"
              required
              checked={form.source_confirmed}
              onChange={(e) => {
                change("source_confirmed", e.target.checked);
                if (e.target.checked)
                  change(
                    "source_document_revision",
                    props.matter.documents.find(
                      (d) => d.document.id === form.source_document_id,
                    )?.document.revision ?? null,
                  );
              }}
            />
            Сверил(а) номер и суд/орган по выбранному документу
          </label>
        </div>
      )}
    </Shell>
  );
}

export function ActionForm(
  props: FormProps & { matter: MatterDetail; entry?: MatterAction },
) {
  const [revision] = useState(props.matter.revision);
  const draft = useDraft(
    () => ({
      title: props.entry?.title || "",
      assignee:
        props.entry?.assignee ||
        (props.options.role === "lawyer" ? props.options.actor : ""),
      status: props.entry?.status || "open",
      due: localDateInput(props.entry?.due_at || null),
      due_note: props.entry?.due_note || "",
      proceeding_id: props.entry?.proceeding_id || null,
      comment: props.entry?.comment || "",
      resolution: props.entry?.resolution || "",
    }),
    props,
  );
  const { form, change } = draft;
  const canWork = props.options.role !== "operator";
  return (
    <Shell
      title={props.entry ? "Изменить действие" : "Следующее действие"}
      readOnly={
        props.options.role === "lawyer" &&
        !!props.entry &&
        props.entry.assignee !== props.options.actor
      }
      {...draft}
      stale={revision !== props.matter.revision}
      onCancel={props.onCancel}
      onSave={() =>
        void draft.save(() => {
          const { due, ...fields } = form;
          return request(
            `/recoveries/${props.matter.id}/actions${props.entry ? `/${props.entry.id}` : ""}`,
            {
              method: props.entry ? "PUT" : "POST",
              body: JSON.stringify({
                ...fields,
                due_at: due ? new Date(due).toISOString() : null,
                revision,
              }),
            },
          );
        })
      }
    >
      <label className="matter-wide">
        Что нужно сделать
        <input
          required
          minLength={3}
          maxLength={250}
          value={form.title}
          onChange={(e) => change("title", e.target.value)}
        />
      </label>
      <Assignee
        value={form.assignee}
        onChange={(v) => change("assignee", v)}
        options={props.options}
        disabled={props.options.role === "lawyer"}
      />
      <label>
        Статус действия
        <select
          disabled={!props.entry || !canWork}
          value={form.status}
          onChange={(e) =>
            change("status", e.target.value as typeof form.status)
          }
        >
          {Object.entries(ACTION_STATUSES).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <ProceedingSelect
        matter={props.matter}
        value={form.proceeding_id}
        onChange={(v) => change("proceeding_id", v)}
      />
      <label>
        Рабочий срок (время браузера)
        <input
          type="datetime-local"
          value={form.due}
          onChange={(e) => change("due", e.target.value)}
        />
      </label>
      <label className="matter-wide">
        Основание / пояснение срока
        <input
          maxLength={500}
          value={form.due_note}
          onChange={(e) => change("due_note", e.target.value)}
        />
      </label>
      <p className="matter-note matter-wide">
        Дата задаётся вручную. Процессуальные сроки документов доступны в их
        поручениях вместе с расчётом и подтверждением получения.
      </p>
      <label className="matter-wide">
        Рабочая заметка
        <textarea
          disabled={!canWork}
          rows={2}
          maxLength={2000}
          value={form.comment}
          onChange={(e) => change("comment", e.target.value)}
        />
      </label>
      <label className="matter-wide">
        Результат / причина отмены
        <textarea
          disabled={!canWork}
          required={["completed", "cancelled"].includes(form.status)}
          rows={2}
          maxLength={2000}
          value={form.resolution}
          onChange={(e) => change("resolution", e.target.value)}
        />
      </label>
    </Shell>
  );
}

export function LinkDocumentForm(
  props: FormProps & {
    matter: MatterDetail;
    initial?: DocumentChoice | null;
    initialProceeding?: string | null;
    onOpen: (id: string) => void;
  },
) {
  const [revision] = useState(props.matter.revision);
  const [query, setQuery] = useState("");
  const [choices, setChoices] = useState<DocumentChoice[]>([]);
  const [searchError, setSearchError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const epoch = useRef(0);
  const draft = useDraft(
    () => ({
      document: props.initial ? documentChoice(props.initial) : null,
      proceeding_id: props.initialProceeding || null,
      confirmed: false,
    }),
    props,
  );
  const { form, change } = draft;
  useEffect(() => {
    const current = ++epoch.current;
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      request<{ items: DocumentChoice[] }>(
        `/documents?page=1&page_size=20&query=${encodeURIComponent(query)}`,
        { signal: abort.signal },
      )
        .then((r) => {
          if (current === epoch.current) {
            setChoices(r.items.map(documentChoice));
            setSearchError("");
          }
        })
        .catch((e) => !abort.signal.aborted && setSearchError(messageOf(e)));
    }, 200);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
  }, [query, refresh]);
  return (
    <Shell
      title="Добавить или перепривязать документ"
      {...draft}
      stale={revision !== props.matter.revision}
      onCancel={props.onCancel}
      onSave={() =>
        void draft.save(() => {
          if (!form.document || !form.confirmed)
            throw new Error("Выберите документ и подтвердите принадлежность");
          return request(
            `/recoveries/${props.matter.id}/documents/${form.document.id}`,
            {
              method: "PUT",
              body: JSON.stringify({
                revision,
                document_revision: form.document.revision,
                proceeding_id: form.proceeding_id,
                confirmed: form.confirmed,
              }),
            },
          );
        })
      }
    >
      <label className="matter-wide">
        Найти документ
        <input
          type="search"
          value={query}
          maxLength={240}
          placeholder="Файл, номер дела или должник"
          onChange={(e) => {
            ++epoch.current;
            setChoices([]);
            setQuery(e.target.value);
          }}
        />
      </label>
      <button
        type="button"
        className="link-button matter-wide"
        onClick={() => setRefresh((v) => v + 1)}
      >
        Обновить список документов
      </button>
      {searchError && (
        <p role="alert" className="matter-wide">
          {searchError}
        </p>
      )}
      <div
        className="matter-document-choices matter-wide"
        aria-label="Документы для привязки"
      >
        {choices.map((doc) => (
          <button
            type="button"
            key={doc.id}
            aria-pressed={form.document?.id === doc.id}
            onClick={() => {
              change("document", doc);
              change("confirmed", false);
            }}
          >
            {shortFilename(doc.filename)}
          </button>
        ))}
      </div>
      {form.document ? (
        <div className="matter-wide matter-picked">
          <strong>Выбран: {shortFilename(form.document.filename)}</strong>
          <button
            type="button"
            className="link-button"
            onClick={() => props.onOpen(form.document!.id)}
          >
            Сверить оригинал
          </button>
        </div>
      ) : (
        <p className="matter-note matter-wide">
          Выберите файл из списка. Показаны первые 20 результатов; уточните
          поиск, если нужного нет.
        </p>
      )}
      <ProceedingSelect
        matter={props.matter}
        value={form.proceeding_id}
        onChange={(v) => {
          change("proceeding_id", v);
          change("confirmed", false);
        }}
      />
      <label className="checkbox matter-wide">
        <input
          type="checkbox"
          required
          checked={form.confirmed}
          onChange={(e) => change("confirmed", e.target.checked)}
        />
        Проверил(а), что выбранный документ относится к этому взысканию
      </label>
    </Shell>
  );
}
