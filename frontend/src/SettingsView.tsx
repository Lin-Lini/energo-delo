import { useEffect, useState } from "react";
import {
  AlertCircle,
  ChevronRight,
  FileCheck2,
  FileSearch,
  FolderOpen,
  Mail,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import { request } from "./api";
import { Loading, messageOf } from "./ui";
import type { Overview } from "./types";

export default function SettingsView({
  overview,
}: {
  overview: Overview | null;
}) {
  const [settings, setSettings] = useState<Record<string, unknown> | null>(
    null,
  );
  const [error, setError] = useState("");
  useEffect(() => {
    request<Record<string, unknown>>("/settings")
      .then(setSettings)
      .catch((e) => setError(messageOf(e)));
  }, []);
  const local = overview?.model.provider === "local";
  return (
    <div className="settings-view">
      <div className="settings-hero">
        <div className="settings-hero-icon">
          <ShieldCheck size={35} strokeWidth={1.4} />
        </div>
        <div>
          <span className="eyebrow">КОНТРОЛИРУЕМЫЙ ПРОЦЕСС</span>
          <h2>От документа к данным — с проверкой на каждом шаге</h2>
          <p>
            Распознавание, извлечение, проверка и юридический отбор объединены в
            одном рабочем пространстве.
          </p>
        </div>
      </div>
      <div className="settings-grid">
        <section className="settings-card">
          <div className="settings-card-heading">
            <Zap size={21} />
            <h3>Движок обработки</h3>
          </div>
          <dl>
            <div>
              <dt>Провайдер</dt>
              <dd>{overview?.model.provider || "—"}</dd>
            </div>
            <div>
              <dt>Модель / движок</dt>
              <dd>{overview?.model.name || "—"}</dd>
            </div>
            <div>
              <dt>Состояние</dt>
              <dd>
                <span
                  className={`status-badge ${overview?.model.available ? "status-ready" : "status-review"}`}
                >
                  {overview?.model.available ? "Доступен" : "Не подключён"}
                </span>
              </dd>
            </div>
          </dl>
          <p className="settings-note">
            {local
              ? "Локальный режим использует OCR и правила извлечения. Для сложных формулировок можно подключить модель через сменный API-адаптер."
              : "Модель подключается через сменный адаптер. Настройки задаются в конфигурации сервера."}
          </p>
        </section>
        <section className="settings-card">
          <div className="settings-card-heading">
            <Mail size={21} />
            <h3>Маршрутизация актов</h3>
          </div>
          <dl>
            <div>
              <dt>Почтовый режим</dt>
              <dd>
                {overview?.mail_mode === "smtp" ? "SMTP" : "Локальный ящик"}
              </dd>
            </div>
            <div>
              <dt>Основание направления</dt>
              <dd>Фразы-маркеры из кейса</dd>
            </div>
            <div>
              <dt>Вложение</dt>
              <dd>Оригинальный судебный акт</dd>
            </div>
          </dl>
          <p className="settings-note">
            Повторная отправка одного и того же акта контролируется. История
            писем доступна в почтовом ящике.
          </p>
        </section>
      </div>
      <section className="settings-card pipeline-card">
        <h3>Путь документа</h3>
        <ol className="pipeline" aria-label="Этапы обработки документа">
          {[
            { icon: FolderOpen, title: "Приём", text: "PDF и XML" },
            {
              icon: FileSearch,
              title: "Распознавание",
              text: "Текстовый слой / OCR",
            },
            {
              icon: Sparkles,
              title: "Извлечение",
              text: "Поля и подтверждения",
            },
            {
              icon: ShieldCheck,
              title: "Валидация",
              text: "Пропуски и противоречия",
            },
            { icon: FileCheck2, title: "Результат", text: "Таблица и письма" },
          ].map((step, index) => (
            <li className="pipeline-step" key={step.title}>
              <span className="pipeline-icon">
                <step.icon size={20} aria-hidden="true" />
              </span>
              <strong>{step.title}</strong>
              <p>{step.text}</p>
              {index < 4 && (
                <ChevronRight
                  className="pipeline-arrow"
                  size={17}
                  aria-hidden="true"
                />
              )}
            </li>
          ))}
        </ol>
      </section>
      <section className="settings-card">
        <h3>Текущая конфигурация</h3>
        <p className="settings-note">
          Параметры сервера. Секретные значения не отображаются.
        </p>
        {error ? (
          <div className="inline-error">
            <AlertCircle size={17} />
            {error}
          </div>
        ) : !settings ? (
          <Loading />
        ) : (
          <div className="config-grid">
            {Object.entries(settings).map(([key, value]) => (
              <div key={key}>
                <span>{key}</span>
                <code>
                  {typeof value === "object"
                    ? JSON.stringify(value, null, 2)
                    : String(value)}
                </code>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
