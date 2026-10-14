import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  Plus,
  Search,
  X,
} from "lucide-react";
import BrandMark from "./BrandMark";
import AppearanceSettings from "./AppearanceSettings";
import { applyAppearance, readAppearance, useAppearance } from "./appearance";
import { PageHeader, StatusBadge } from "./ui";
import "@fontsource-variable/golos-text";
import "./styles/index.css";
import "./styles/specimen.css";

applyAppearance(readAppearance());

function DesignSystem() {
  const [message, setMessage] = useState("");
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const [checked, setChecked] = useState(false);
  const { appearance, changeAppearance } = useAppearance(setMessage);
  return (
    <div className="specimen">
      <nav className="specimen-top" aria-label="Навигация дизайн-системы">
        <a className="brand" href="/">
          <BrandMark />
          <span className="brand-text">
            <strong>ЭнергоДело</strong>
            <small>Маршрут · Компоненты сервиса</small>
          </span>
        </a>
        <a className="button secondary" href="/">
          Открыть сервис <ArrowUpRight size={15} />
        </a>
      </nav>
      <main>
        <PageHeader
          title="Маршрут"
          section={{ index: "ЭД", label: "Дизайн-система · 01" }}
          description="Рабочая система для судебных документов: ясные действия, проверяемые источники и спокойный ритм."
        />
        <div className="specimen-intro">
          <p>Документ. Поручение. Результат.</p>
          <span>
            Светлые поверхности помогают читать длинные документы. Линия
            маршрута связывает этапы работы. Лаймовый акцент выделяет основное
            действие.
          </span>
        </div>
        <section className="specimen-section" aria-labelledby="sources-heading">
          <div className="specimen-label">
            <span>И</span>
            <h2 id="sources-heading">Откуда взяты решения</h2>
          </div>
          <div className="specimen-source-links">
            <a href="https://designsystem.digital.gov/components/table/">
              USWDS · табличный журнал ↗
            </a>
            <a href="https://design-system.service.gov.uk/components/summary-list/">
              GOV.UK · сверка реквизитов ↗
            </a>
            <a href="https://www.carbondesignsystem.com/building-blocks/core/patterns/empty-states">
              Carbon · пустые состояния ↗
            </a>
            <a href="https://www.radix-ui.com/primitives/docs/components/alert-dialog">
              Radix · диалог защиты правок ↗
            </a>
          </div>
        </section>
        <section className="specimen-section" aria-labelledby="palette-heading">
          <div className="specimen-label">
            <span>01</span>
            <h2 id="palette-heading">Цвет и материал</h2>
          </div>
          <div className="specimen-palette">
            {(
              [
                ["bg", "Бумага", "Фон рабочего пространства"],
                ["surface", "Лист", "Документы и формы"],
                ["text", "Чернила", "Текст и навигация"],
                ["primary", "Олива", "Навигация и источник"],
                ["primary-fill", "Лайм", "Основное действие"],
              ] as const
            ).map(([token, name, hint]) => (
              <div className="specimen-swatch" key={token}>
                <div style={{ background: `var(--${token})` }} />
                <strong>{name}</strong>
                <small>{hint}</small>
                <code>--{token}</code>
              </div>
            ))}
          </div>
        </section>
        <section className="specimen-section" aria-labelledby="type-heading">
          <div className="specimen-label">
            <span>02</span>
            <h2 id="type-heading">Голос и ритм</h2>
          </div>
          <div className="specimen-type">
            <div>
              <small>Golos Text · заголовки</small>
              <p className="specimen-headline">
                Проверить. Сохранить. Продолжить.
              </p>
            </div>
            <div>
              <small>Golos Text · рабочий текст</small>
              <p>
                Проверьте реквизиты, сверьте документ с источником и назначьте
                следующий шаг.
              </p>
              <code>02 / ДЕЛО 2-001/2026</code>
            </div>
          </div>
        </section>
        <section className="specimen-section" aria-labelledby="actions-heading">
          <div className="specimen-label">
            <span>03</span>
            <h2 id="actions-heading">Действия и условия</h2>
          </div>
          <div className="specimen-controls">
            <button
              className="button primary"
              onClick={() =>
                setMessage("Основное действие выполнено — это локальный пример")
              }
            >
              <Plus size={15} />
              Добавить документ
            </button>
            <button
              className="button secondary"
              onClick={() => setMessage("Пример вторичного действия")}
            >
              Выгрузить реестр
            </button>
            <button
              className="button ghost"
              onClick={() => {
                setQuery("");
                setMessage("Условия примера сброшены");
              }}
            >
              Сбросить
            </button>
            <button className="button primary" disabled>
              Сохранение недоступно
            </button>
          </div>
          <div className="specimen-fields">
            <label className="search-field">
              <Search size={16} />
              <input
                aria-label="Поиск в примере"
                placeholder="Номер дела или документ"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <label className="select-field">
              <select aria-label="Ответственный в примере">
                <option>Все сотрудники</option>
                <option>Анна</option>
              </select>
              <ChevronDown size={15} />
            </label>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={checked}
                onChange={(e) => setChecked(e.target.checked)}
              />
              Только с замечаниями
            </label>
          </div>
          <div
            className="segmented"
            role="tablist"
            aria-label="Вкладки примера"
          >
            {[
              ["all", "Все"],
              ["review", "На проверку"],
              ["lawyer", "Юристу"],
            ].map(([id, label]) => (
              <button
                key={id}
                role="tab"
                aria-selected={tab === id}
                onClick={() => {
                  setTab(id);
                  setMessage(`Выбрана вкладка: ${label}`);
                }}
              >
                {label}
                <span className="segmented-count">
                  {id === "all" ? "12" : "3"}
                </span>
              </button>
            ))}
          </div>
          <div className="specimen-feedback" role="status">
            {message ||
              "Кнопки, поля и вкладки можно попробовать. Данные на сервер не отправляются."}
          </div>
        </section>
        <section
          className="specimen-section"
          aria-labelledby="document-heading"
        >
          <div className="specimen-label">
            <span>04</span>
            <h2 id="document-heading">Документ и его состояния</h2>
          </div>
          <div className="specimen-states">
            <StatusBadge status="ready" />
            <StatusBadge status="review" />
            <StatusBadge status="processing" />
            <StatusBadge status="error" />
            <span className="lawyer-mark">Юристу</span>
          </div>
          <article className="specimen-document">
            <div className="page-kicker">
              <span>02</span>
              <i aria-hidden="true" />
              Учебный образец
            </div>
            <div className="specimen-document-title">
              <h3>Судебный приказ</h3>
              <code>2-001/2026</code>
            </div>
            <p>
              Основание видно рядом с выводом. Реквизиты отделены от действий,
              статус подписан словами.
            </p>
            <div className="notice notice-review">
              <Check size={17} />
              <div>
                <strong>Источник проверен</strong>
                <p>Страница 1 · номер дела совпадает с оригиналом</p>
              </div>
            </div>
            <button
              className="link-button"
              onClick={() =>
                setMessage("В сервисе эта ссылка открывает оригинал документа")
              }
            >
              Открыть источник <ArrowUpRight size={14} />
            </button>
          </article>
        </section>
        <section className="specimen-section" aria-labelledby="brand-heading">
          <div className="specimen-label">
            <span>05</span>
            <h2 id="brand-heading">Знак и подпись</h2>
          </div>
          <div className="specimen-brand">
            <BrandMark />
            <span className="brand-text">
              <strong>ЭнергоДело</strong>
              <small>Судебные документы</small>
            </span>
            <p>
              Буквенный знак «э/д» на компактной лаймовой подложке. Во вкладке
              браузера — его упрощённое начертание.
            </p>
          </div>
        </section>
        <AppearanceSettings value={appearance} onChange={changeAppearance} />
      </main>
      <footer className="specimen-footer">
        <span>ЭнергоДело / Маршрут / Компоненты и источники</span>
        <a href="/">
          Вернуться к работе <ArrowUpRight size={13} />
        </a>
      </footer>
      {message && (
        <button
          className="specimen-dismiss icon-button"
          aria-label="Очистить сообщение примера"
          onClick={() => setMessage("")}
        >
          <X size={16} />
        </button>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <DesignSystem />
  </React.StrictMode>,
);
