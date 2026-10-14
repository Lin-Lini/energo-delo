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
import QueueLens from "./QueueLens";
import BrandMark from "./BrandMark";
import DocumentStamp from "./DocumentStamp";
import AppearanceSettings from "./AppearanceSettings";
import { applyAppearance, readAppearance, useAppearance } from "./appearance";
import { PageHeader, StatusBadge } from "./ui";
import "@fontsource-variable/onest";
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
            <h2 id="sources-heading">Система и ориентиры</h2>
          </div>
          <p>
            Собственные визуальные компоненты ЭнергоДела: знак, документ,
            очередь, маршрут поручения. Внешние системы использованы для
            проверки поведения и доступности.
          </p>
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
        <section
          className="specimen-section"
          aria-labelledby="queue-components-heading"
        >
          <div className="specimen-label">
            <span>К</span>
            <h2 id="queue-components-heading">Компоненты рабочей очереди</h2>
          </div>
          <p className="specimen-component-note">
            Учебные числа. Здесь работает тот же QueueLens, что в сервисе;
            нажатие меняет сообщение примера.
          </p>
          <QueueLens
            items={[
              { label: "Всего документов", value: 12 },
              { label: "Без поручения", value: 3 },
              { label: "Просрочено", value: 1, danger: true },
              { label: "Ожидают ответа", value: 2 },
            ].map((item) => ({
              ...item,
              action: () => setMessage(`Учебный отбор: ${item.label}`),
            }))}
          />
          <div className="specimen-feedback" role="status">
            {message || "Выберите срез очереди выше"}
          </div>
        </section>
        <section className="specimen-section" aria-labelledby="type-heading">
          <div className="specimen-label">
            <span>02</span>
            <h2 id="type-heading">Голос и ритм</h2>
          </div>
          <div className="specimen-type">
            <div>
              <small>Onest · заголовки</small>
              <p className="specimen-headline">
                Проверить. Сохранить. Продолжить.
              </p>
            </div>
            <div>
              <small>Onest · рабочий текст</small>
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
            <BrandMark size={64} />
            <span className="brand-text">
              <strong>ЭнергоДело</strong>
              <small>Судебные документы</small>
            </span>
            <p>
              Две встречные формы и диагональный просвет. Знак работает без
              подложки; геометрия одинакова в шапке и во вкладке браузера.
            </p>
          </div>
        </section>
        <section className="specimen-section" aria-label="Проверка знака">
          <h2>Один силуэт в разных размерах</h2>
          <div className="brand-proof">
            {[16, 24, 32, 48, 64].map((size) => (
              <div key={size}>
                <BrandMark size={size} />
                <small>{size} px</small>
              </div>
            ))}
            <div className="brand-proof-dark">
              <BrandMark size={48} />
              <small>Тёмный фон</small>
            </div>
            <div>
              <BrandMark size={48} monochrome />
              <small>Один цвет</small>
            </div>
          </div>
          <a
            className="legal-text-button"
            href="/favicon.svg"
            download="energo-delo.svg"
          >
            Скачать SVG знака ↗
          </a>
          <div className="document-stamp-proof">
            {[
              "court_order",
              "execution_writ",
              "fssp",
              "legal_act",
              "unknown",
            ].map((type) => (
              <DocumentStamp type={type} key={type} />
            ))}
          </div>
        </section>
        <p className="specimen-component-note">
          Шрифт Onest · SIL Open Font License 1.1 ·{" "}
          <a href="/licenses/onest-OFL.txt">текст лицензии</a>. Знак и
          визуальные компоненты созданы в этом репозитории. Radix управляет
          фокусом диалогов и вкладок.
        </p>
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
