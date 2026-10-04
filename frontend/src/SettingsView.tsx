import { useEffect, useState } from "react";
import { AlertCircle, Cpu, Mail, RefreshCw } from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import type { Overview } from "./types";

export default function SettingsView({
  overview,
}: {
  overview: Overview | null;
}) {
  const [settings, setSettings] = useState<Record<string, unknown>>({});
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [check, setCheck] = useState<{
    available: boolean;
    message: string;
  } | null>(null);
  useEffect(() => {
    request<Record<string, unknown>>("/settings")
      .then(setSettings)
      .catch((e) => setError(messageOf(e)));
  }, []);
  const local = overview?.model.provider === "local";
  const checked = check || overview?.model.check;
  const available = local ? overview?.model.available : checked?.available;
  const status = local
    ? "Локальный"
    : checked
      ? checked.available
        ? "Проверена"
        : "Ошибка"
      : overview?.model.configured
        ? "Не проверена"
        : "Не настроена";
  async function checkConnection() {
    setChecking(true);
    setError("");
    try {
      setCheck(await request("/models/check", { method: "POST" }));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setChecking(false);
    }
  }
  return (
    <div className="settings-view">
      {error && (
        <div className="inline-error">
          <AlertCircle size={17} />
          {error}
        </div>
      )}
      <div className="settings-grid">
        <section className="settings-card">
          <div className="settings-card-heading">
            <Cpu size={20} />
            <h3>Модель</h3>
            <span
              className={`status-badge ${available ? "status-ready" : "status-review"}`}
            >
              {status}
            </span>
          </div>
          <dl>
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
                onClick={checkConnection}
                disabled={checking || !overview?.model.configured}
                title="Короткий платный запрос без документов"
              >
                <RefreshCw size={15} className={checking ? "spin" : ""} />
                {checking ? "Проверяем…" : "Проверить подключение"}
              </button>
              {checked && <span role="status">{checked.message}</span>}
            </div>
          )}
        </section>
        <section className="settings-card">
          <div className="settings-card-heading">
            <Mail size={20} />
            <h3>Почта</h3>
          </div>
          <dl>
            <div>
              <dt>Доставка</dt>
              <dd>
                {overview?.mail_mode === "smtp"
                  ? "SMTP"
                  : "Демонстрационный ящик"}
              </dd>
            </div>
            <div>
              <dt>Получатель</dt>
              <dd>{String(settings.mail_to || "—")}</dd>
            </div>
            <div>
              <dt>Отправка актов</dt>
              <dd>{settings.auto_mail ? "Автоматически" : "Вручную"}</dd>
            </div>
          </dl>
        </section>
      </div>
      <section className="settings-card">
        <h3>Обработка</h3>
        <dl>
          <div>
            <dt>Параллельных процессов</dt>
            <dd>{String(settings.worker_processes || "—")}</dd>
          </div>
          <div>
            <dt>Размер файла</dt>
            <dd>{String(settings.max_file_mb || "—")} МБ</dd>
          </div>
          <div>
            <dt>Страниц в PDF</dt>
            <dd>до {String(settings.max_pages || "—")}</dd>
          </div>
          <div>
            <dt>Распознавание</dt>
            <dd>Текст / OCR / XML</dd>
          </div>
        </dl>
        <details className="technical-settings">
          <summary>Конфигурация сервера</summary>
          <p>
            Профили: config/models.local.toml. Изменения применяются после
            перезапуска.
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
  );
}
