import { useState } from "react";
import {
  ArrowDown,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  FileText,
  Search,
} from "lucide-react";
import type { QueueItem } from "../legalTypes";
import { fieldLabel, typeLabel } from "../ui";
import {
  caseNo,
  debtor,
  factValue,
  itemStage,
  originalUrl,
  shortDate,
  stages,
  taskStatus,
  titleOf,
  type Stage,
} from "./data";

export type ConceptProps = {
  items: QueueItem[];
  allItems: QueueItem[];
  current: QueueItem | null;
  onSelect: (id: string) => void;
  query: string;
  onQuery: (value: string) => void;
  stage: Stage;
  onStage: (value: Stage) => void;
};
function Wordmark({ small = false }: { small?: boolean }) {
  return (
    <div className={`direction-wordmark ${small ? "is-small" : ""}`}>
      <span aria-hidden="true">э/д</span>
      <strong>ЭнергоДело</strong>
    </div>
  );
}
function SearchBox({
  query,
  onQuery,
}: {
  query: string;
  onQuery: (value: string) => void;
}) {
  return (
    <label className="direction-search">
      <Search size={17} aria-hidden="true" />
      <input
        aria-label="Найти документ в макете"
        placeholder="Дело, должник, документ"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
      />
    </label>
  );
}
function FilterLine({
  stage,
  onStage,
}: {
  stage: Stage;
  onStage: (value: Stage) => void;
}) {
  return (
    <div
      className="direction-filters"
      role="group"
      aria-label="Состояние поручения"
    >
      {stages.map((s) => (
        <button
          key={s.id}
          aria-pressed={stage === s.id}
          onClick={() => onStage(s.id)}
        >
          {s.label}
        </button>
      ))}
    </div>
  );
}
function Facts({ item }: { item: QueueItem }) {
  return (
    <dl className="direction-facts">
      <div>
        <dt>Номер дела</dt>
        <dd>{caseNo(item)}</dd>
      </div>
      <div>
        <dt>Должник</dt>
        <dd>{debtor(item)}</dd>
      </div>
      <div>
        <dt>Основной долг</dt>
        <dd>{factValue(item, ["дз_осн", "rub_deb"])}</dd>
      </div>
      <div>
        <dt>Дата акта</dt>
        <dd>{factValue(item, ["дело_дата", "IdDeloDate"])}</dd>
      </div>
    </dl>
  );
}
function WorkNote({ item }: { item: QueueItem }) {
  const task = item.task;
  return (
    <div className="direction-work-note">
      <div className="direction-overline">Поручение / {taskStatus(item)}</div>
      <h3>{titleOf(item)}</h3>
      <dl>
        <div>
          <dt>Ответственный</dt>
          <dd>{task?.assignee || "Не назначен"}</dd>
        </div>
        <div>
          <dt>Срок</dt>
          <dd>{shortDate(task?.due_at)}</dd>
        </div>
      </dl>
      {task?.checklist.length ? (
        <ul>
          {task.checklist.map((c) => (
            <li key={c.id}>
              <span aria-hidden="true" className={c.done ? "is-done" : ""}>
                {c.done ? <Check size={12} /> : null}
              </span>
              {c.label}
            </li>
          ))}
        </ul>
      ) : (
        <p>Чек-лист не задан</p>
      )}
      {task?.comment && <p className="direction-comment">{task.comment}</p>}
      {task?.deadline_calculation && (
        <p className="direction-calculated">
          Срок рассчитан от получения{" "}
          {shortDate(task.deadline_calculation.input.received_on + "T12:00:00")}
        </p>
      )}
    </div>
  );
}
function Evidence({ item }: { item: QueueItem }) {
  const evidence = Object.entries(item.document.facts).filter(
    ([, f]) => f.evidence?.quote,
  );
  const first = evidence[0];
  return (
    <div className="direction-evidence">
      <span className="direction-overline">
        Извлечённый фрагмент
        {first?.[1].evidence?.page
          ? ` · страница ${first[1].evidence.page}`
          : ""}
      </span>
      {first ? (
        <blockquote>{first[1].evidence!.quote}</blockquote>
      ) : (
        <p>Для этого документа цитата не сохранена</p>
      )}
      <a href={originalUrl(item)} target="_blank" rel="noreferrer">
        Открыть оригинал <ArrowUpRight size={14} />
      </a>
    </div>
  );
}
function EmptyResults() {
  return (
    <p className="direction-empty">
      По этим условиям документов нет. Измените поиск или состояние поручения.
    </p>
  );
}

export function RouteConcept(props: ConceptProps) {
  const { items, allItems, current, onSelect, query, onQuery, stage, onStage } =
    props;
  return (
    <div className="direction-route">
      <header className="route-header">
        <Wordmark />
        <div>
          <span className="direction-overline">Рабочий маршрут</span>
          <strong>Состояния поручений и следующий шаг</strong>
        </div>
        <SearchBox query={query} onQuery={onQuery} />
      </header>
      <div className="route-body">
        <section className="route-track" aria-label="Маршрут поручений">
          <div className="route-track-heading">
            <h1>Следующий шаг</h1>
            <span>{items.length} документов</span>
          </div>
          <FilterLine stage={stage} onStage={onStage} />
          {items.length === 0 ? (
            <EmptyResults />
          ) : (
            stages
              .filter((s) => s.id !== "all")
              .map((s, index) => {
                const group = items.filter((i) => itemStage(i) === s.id);
                return (
                  <section
                    className={`route-step ${group.length ? "has-items" : ""}`}
                    key={s.id}
                  >
                    <div className="route-step-axis">
                      <span>{String(index + 1).padStart(2, "0")}</span>
                      <i />
                    </div>
                    <div className="route-step-content">
                      <div className="route-step-name">
                        <h2>{s.label}</h2>
                        <span>
                          {allItems.filter((i) => itemStage(i) === s.id).length}
                        </span>
                      </div>
                      {group.map((item) => (
                        <button
                          className={`route-record ${current?.document.id === item.document.id ? "is-current" : ""}`}
                          key={item.document.id}
                          onClick={() => onSelect(item.document.id)}
                          aria-label={`Выбрать документ: ${item.document.filename}`}
                          aria-pressed={
                            current?.document.id === item.document.id
                          }
                        >
                          <span>{caseNo(item)}</span>
                          <strong>{titleOf(item)}</strong>
                          <small>
                            {item.task?.assignee || "Не назначен"} <i />{" "}
                            {shortDate(item.task?.due_at)}
                          </small>
                          <ArrowRight size={17} aria-hidden="true" />
                        </button>
                      ))}
                      {!group.length && (
                        <p className="route-no-step">
                          Здесь пока нет документов
                        </p>
                      )}
                    </div>
                  </section>
                );
              })
          )}
        </section>
        <aside className="route-focus" aria-label="Выбранный документ">
          {current ? (
            <>
              <div className="route-focus-label">
                <span>В фокусе</span>
                <ArrowDown size={16} />
              </div>
              <span className="direction-overline">
                {typeLabel(current.document.document_type)}
              </span>
              <h2>{caseNo(current)}</h2>
              <p className="route-focus-person">{debtor(current)}</p>
              <Facts item={current} />
              <WorkNote item={current} />
              <Evidence item={current} />
            </>
          ) : (
            <EmptyResults />
          )}
        </aside>
      </div>
    </div>
  );
}

export function DeskConcept(props: ConceptProps) {
  const { items, current, onSelect, query, onQuery, stage, onStage } = props;
  const [fieldKey, setFieldKey] = useState("");
  const [side, setSide] = useState<"facts" | "task">("facts");
  const fields = current ? Object.entries(current.document.facts) : [];
  const picked =
    fields.find(([key]) => key === fieldKey) ||
    fields.find(([, f]) => !!f.evidence?.quote) ||
    fields[0];
  return (
    <div className="direction-desk">
      <header className="desk-header">
        <Wordmark small />
        <div className="desk-mode">
          <i />
          Сверка документа
        </div>
        <SearchBox query={query} onQuery={onQuery} />
      </header>
      <div className="desk-tools">
        <FilterLine stage={stage} onStage={onStage} />
        <span>{items.length} документов в ленте</span>
      </div>
      {current ? (
        <>
          <div className="desk-workspace">
            <section
              className="desk-source"
              aria-label="Извлечённый фрагмент документа"
            >
              <div className="desk-source-top">
                <span>{current.document.filename}</span>
                <a href={originalUrl(current)} target="_blank" rel="noreferrer">
                  Оригинал <ArrowUpRight size={13} />
                </a>
              </div>
              <div className="desk-page">
                <div className="desk-page-margin">
                  {picked?.[1].evidence?.page
                    ? String(picked[1].evidence.page).padStart(2, "0")
                    : "—"}
                  <span>
                    Извлечённый фрагмент
                    <br />
                    Не изображение оригинала
                  </span>
                </div>
                <div className="desk-page-content">
                  <div className="direction-overline">
                    {typeLabel(current.document.document_type)}
                  </div>
                  <h1>{caseNo(current)}</h1>
                  <p className="desk-page-person">{debtor(current)}</p>
                  <div className="desk-quote-rule" />
                  <blockquote>
                    {picked?.[1].evidence?.quote ||
                      "Для выбранного поля цитата не сохранена. Сверьте значение с оригиналом документа."}
                  </blockquote>
                  <span className="desk-quote-caption">
                    {picked ? fieldLabel(picked[0]) : "Поле не выбрано"}
                    {picked?.[1].evidence?.page
                      ? ` / стр. ${picked[1].evidence.page}`
                      : ""}
                  </span>
                  <div className="desk-page-bottom">
                    <FileText size={15} />
                    <span>Фрагмент связан с выбранным реквизитом справа</span>
                  </div>
                </div>
              </div>
            </section>
            <aside
              className="desk-inspector"
              aria-label="Реквизиты и поручение"
            >
              <div
                className="desk-inspector-tabs"
                role="group"
                aria-label="Панель сверки"
              >
                <button
                  aria-pressed={side === "facts"}
                  onClick={() => setSide("facts")}
                >
                  Реквизиты <span>{fields.length}</span>
                </button>
                <button
                  aria-pressed={side === "task"}
                  onClick={() => setSide("task")}
                >
                  Поручение
                </button>
              </div>
              {side === "facts" ? (
                <>
                  <div className="desk-inspector-heading">
                    <h2>Поле → источник</h2>
                    <span>Нажмите реквизит — его цитата откроется слева</span>
                  </div>
                  <div className="desk-field-list">
                    {fields.map(([key, field]) => (
                      <button
                        key={key}
                        className={picked?.[0] === key ? "is-current" : ""}
                        onClick={() => setFieldKey(key)}
                        aria-pressed={picked?.[0] === key}
                        aria-label={`Поле: ${fieldLabel(key)}`}
                      >
                        <span>{fieldLabel(key)}</span>
                        <strong>
                          {field.value === null
                            ? "Не установлено"
                            : String(field.value)}
                        </strong>
                        <small>
                          {field.evidence?.quote
                            ? `Источник${field.evidence.page ? ` · стр. ${field.evidence.page}` : ""}`
                            : "Без цитаты"}
                        </small>
                        <ArrowRight size={14} />
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <WorkNote item={current} />
              )}
            </aside>
          </div>
          <nav className="desk-reel" aria-label="Лента документов">
            <div className="desk-reel-label">
              Документы
              <br />
              <span>{items.length}</span>
            </div>
            {items.map((item, index) => (
              <button
                key={item.document.id}
                className={
                  item.document.id === current.document.id ? "is-current" : ""
                }
                onClick={() => {
                  onSelect(item.document.id);
                  setFieldKey("");
                }}
                aria-pressed={item.document.id === current.document.id}
                aria-label={`Выбрать документ: ${item.document.filename}`}
              >
                <span>{String(index + 1).padStart(2, "0")}</span>
                <div>
                  <strong>{caseNo(item)}</strong>
                  <small>{item.document.filename}</small>
                </div>
                <i aria-hidden="true" />
              </button>
            ))}
          </nav>
        </>
      ) : (
        <EmptyResults />
      )}
    </div>
  );
}

export function IndexConcept(props: ConceptProps) {
  const { items, current, onSelect, query, onQuery, stage, onStage } = props;
  const [expanded, setExpanded] = useState<string | null>(
    current?.document.id || null,
  );
  const dated = items
    .filter((i) => !!i.task?.due_at && i.task.status !== "completed")
    .sort((a, b) => Date.parse(a.task!.due_at!) - Date.parse(b.task!.due_at!));
  return (
    <div className="direction-index">
      <header className="index-header">
        <Wordmark />
        <span>Картотека юридической работы</span>
        <span className="index-number">
          {String(items.length).padStart(3, "0")} <small>записей</small>
        </span>
      </header>
      <div className="index-find">
        <h1>
          Материалы
          <br />
          <span>по делам</span>
        </h1>
        <SearchBox query={query} onQuery={onQuery} />
      </div>
      <div className="index-controls">
        <FilterLine stage={stage} onStage={onStage} />
        <span>
          Запись раскрывается на месте <ChevronDown size={13} />
        </span>
      </div>
      <div className="index-body">
        <section className="index-register" aria-label="Картотека документов">
          {!items.length ? (
            <EmptyResults />
          ) : (
            items.map((item, index) => {
              const open = expanded === item.document.id;
              return (
                <article
                  id={`direction-record-${item.document.id}`}
                  tabIndex={-1}
                  key={item.document.id}
                  className={`index-record ${open ? "is-open" : ""}`}
                >
                  <button
                    className="index-record-heading"
                    onClick={() => {
                      onSelect(item.document.id);
                      setExpanded(open ? null : item.document.id);
                    }}
                    aria-expanded={open}
                    aria-label={`Раскрыть документ: ${item.document.filename}`}
                  >
                    <span className="index-record-number">
                      {String(index + 1).padStart(3, "0")}.
                    </span>
                    <div>
                      <span>
                        {caseNo(item)} <i /> {taskStatus(item)}
                      </span>
                      <h2>{titleOf(item)}</h2>
                      <p>{debtor(item)}</p>
                    </div>
                    <span className="index-record-toggle" aria-hidden="true">
                      {open ? "−" : "+"}
                    </span>
                  </button>
                  {open && (
                    <div className="index-record-body">
                      <div>
                        <span className="direction-overline">Реквизиты</span>
                        <Facts item={item} />
                        <Evidence item={item} />
                      </div>
                      <WorkNote item={item} />
                    </div>
                  )}
                </article>
              );
            })
          )}
        </section>
        <aside className="index-dates" aria-label="Поле сроков">
          <div className="index-dates-title">
            <span>На полях</span>
            <h2>Сроки</h2>
          </div>
          {dated.length ? (
            dated.map((item) => (
              <button
                key={item.document.id}
                onClick={() => {
                  onSelect(item.document.id);
                  setExpanded(item.document.id);
                  window.requestAnimationFrame(() => {
                    const record = document.getElementById(
                      `direction-record-${item.document.id}`,
                    );
                    record?.focus({ preventScroll: true });
                    record?.scrollIntoView({
                      block: "start",
                      behavior: "instant",
                    });
                  });
                }}
                aria-label={`Показать срок: ${item.document.filename}`}
              >
                <span>
                  {new Date(item.task!.due_at!).toLocaleDateString("ru-RU", {
                    day: "2-digit",
                  })}
                </span>
                <div>
                  <strong>
                    {new Date(item.task!.due_at!).toLocaleDateString("ru-RU", {
                      month: "short",
                      year: "numeric",
                    })}
                  </strong>
                  <small>{caseNo(item)}</small>
                </div>
              </button>
            ))
          ) : (
            <p>Активных поручений со сроком нет</p>
          )}
          <p className="index-dates-note">
            Показаны сохранённые сроки поручений. Основание расчёта — в карточке
            документа.
          </p>
        </aside>
      </div>
    </div>
  );
}
