import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Cpu,
  Mail,
  RefreshCw,
  Workflow,
} from "lucide-react";
import { request } from "./api";
import { PageHeader, messageOf } from "./ui";
import type { Overview } from "./types";
import AppearanceSettings from "./AppearanceSettings";
import type { Appearance } from "./appearance";

type ModelCheck = { available: boolean; message: string };

function modelStatus(overview: Overview | null, check: ModelCheck | null) {
  if (overview?.model.provider === "local")
    return { label: "Локальная", ok: !!overview.model.available };
  if (check)
    return {
      label: check.available ? "Подключена" : "Ошибка подключения",
      ok: check.available,
    };
  return {
    label: overview?.model.configured ? "Не проверена" : "Не настроена",
    ok: false,
  };
}

export default function SettingsView({
  overview,
  appearance,
  onAppearanceChange,
  onQuality,
}: {
  overview: Overview | null;
  appearance: Appearance;
  onAppearanceChange: (value: Appearance) => void;
  onQuality: () => void;
}) {
  const [settings, setSettings] = useState<Record<string, unknown>>({});
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [check, setCheck] = useState<ModelCheck | null>(null);

  useEffect(() => {
    request<Record<string, unknown>>("/settings")
      .then(setSettings)
      .catch((e) => setError(messageOf(e)));
  }, []);

  async function checkConnection() {
    setChecking(true);
    setError("");
    try {
      setCheck(await request<ModelCheck>("/models/check", { method: "POST" }));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setChecking(false);
    }
  }

  const local = overview?.model.provider === "local";
  const lastCheck = check || overview?.model.check || null;
  const status = modelStatus(overview, lastCheck);

  return (
    <>
      <PageHeader
        title="Настройки"
        section={{ index: "05", label: "Параметры сервиса" }}
        description="Оформление под вас, подключение модели и параметры обработки"
      />
      {error && (
        <div className="inline-error" role="alert">
          <AlertCircle size={17} />
          {error}
        </div>
      )}
      <div className="settings-grid">
        <AppearanceSettings value={appearance} onChange={onAppearanceChange} />
        <section className="card settings-card">
          <div className="settings-card-head">
            <span className="stat-icon tone-primary">
              <Cpu size={18} />
            </span>
            <h2>Модель</h2>
            <span
              className={`badge ${status.ok ? "badge-ready" : "badge-review"}`}
            >
              {status.label}
            </span>
          </div>
          <dl className="details-list">
            <div>
              <dt>Профиль</dt>
              <dd>{overview?.model.profile || "—"}</dd>
            </div>
            <div>
              <dt>Модель</dt>
              <dd>{overview?.model.name || "—"}</dd>
            </div>
            <div>
              <dt>Провайдер</dt>
              <dd>
                {overview?.model.profile?.startsWith("proxy-")
                  ? "ProxyAPI"
                  : overview?.model.provider || "—"}
              </dd>
            </div>
          </dl>
          {!local && (
            <div className="settings-actions">
              <button
                className="button secondary"
                onClick={() => void checkConnection()}
                disabled={checking || !overview?.model.configured}
                title="Короткий платный запрос без документов"
              >
                <RefreshCw size={15} className={checking ? "spin" : ""} />
                {checking ? "Проверяем…" : "Проверить подключение"}
              </button>
              {lastCheck && <span role="status">{lastCheck.message}</span>}
            </div>
          )}
        </section>

        <section className="card settings-card">
          <div className="settings-card-head">
            <span className="stat-icon tone-violet">
              <Mail size={18} />
            </span>
            <h2>Почта</h2>
          </div>
          <dl className="details-list">
            <div>
              <dt>Доставка</dt>
              <dd>
                {overview?.mail_mode === "smtp"
                  ? "SMTP"
                  : "Локальный ящик (демо)"}
              </dd>
            </div>
            <div>
              <dt>Получатель</dt>
              <dd>{String(settings.mail_to || "—")}</dd>
            </div>
            <div>
              <dt>Отправка писем</dt>
              <dd>{settings.auto_mail ? "Автоматически" : "Вручную"}</dd>
            </div>
          </dl>
        </section>

        <section className="card settings-card settings-card-wide">
          <div className="settings-card-head">
            <span className="stat-icon tone-success">
              <Workflow size={18} />
            </span>
            <h2>Обработка</h2>
          </div>
          <dl className="details-list details-list-columns">
            <div>
              <dt>Параллельных процессов</dt>
              <dd>{String(settings.worker_processes || "—")}</dd>
            </div>
            <div>
              <dt>Размер файла</dt>
              <dd>до {String(settings.max_file_mb || "—")} МБ</dd>
            </div>
            <div>
              <dt>Страниц в PDF</dt>
              <dd>до {String(settings.max_pages || "—")}</dd>
            </div>
            <div>
              <dt>Распознавание</dt>
              <dd>Текстовый слой, OCR, XML</dd>
            </div>
          </dl>
          <details className="disclosure">
            <summary>Все параметры сервера</summary>
            <p className="section-hint">
              Профили моделей — в config/models.local.toml. После изменения
              перезапустите сервер.
            </p>
            <div className="config-grid">
              {Object.entries(settings).map(([key, value]) => (
                <div key={key}>
                  <span>{key}</span>
                  <code>{String(value ?? "—")}</code>
                </div>
              ))}
            </div>
          </details>
        </section>
      </div>
      <section className="settings-research" aria-labelledby="research-title">
        <h2 id="research-title">Диагностика и исследования</h2>
        <p>
          Сверка распознавания с эталонной разметкой учебного набора. Для
          настройки и сравнения моделей.
        </p>
        <button className="link-button" onClick={onQuality}>
          Отчёт о качестве распознавания <ArrowRight size={15} />
        </button>
      </section>
    </>
  );
}
