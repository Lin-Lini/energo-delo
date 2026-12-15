import { Monitor, Moon, Palette, Sun } from "lucide-react";
import type { Appearance } from "./appearance";

export default function AppearanceSettings({
  value,
  onChange,
}: {
  value: Appearance;
  onChange: (value: Appearance) => void;
}) {
  return (
    <section
      className="card settings-card settings-card-wide appearance-card"
      aria-labelledby="appearance-title"
    >
      <div className="settings-card-head">
        <span className="stat-icon tone-primary">
          <Palette size={18} />
        </span>
        <div>
          <h2 id="appearance-title">Оформление и комфорт</h2>
          <p className="section-hint">
            Ваши настройки сохраняются в этом браузере
          </p>
        </div>
      </div>
      <fieldset className="appearance-themes">
        <legend>Цветовая тема</legend>
        <div className="theme-options">
          {(
            [
              {
                id: "system",
                label: "Как в системе",
                hint: "Следовать настройкам устройства",
                icon: Monitor,
              },
              {
                id: "light",
                label: "Светлая",
                hint: "Светлый фон и чёткие акценты",
                icon: Sun,
              },
              {
                id: "dark",
                label: "Тёмная",
                hint: "Мягкий контраст для вечерней работы",
                icon: Moon,
              },
            ] as const
          ).map(({ id, label, hint, icon: Icon }) => (
            <button
              key={id}
              type="button"
              className="theme-option"
              aria-pressed={value.theme === id}
              onClick={() => onChange({ ...value, theme: id })}
            >
              <Icon size={22} aria-hidden="true" />
              <strong>{label}</strong>
              <small>{hint}</small>
            </button>
          ))}
        </div>
      </fieldset>
      <label className="motion-option">
        <input
          type="checkbox"
          checked={value.reduceMotion}
          onChange={(e) =>
            onChange({ ...value, reduceMotion: e.target.checked })
          }
          aria-describedby="motion-hint"
          aria-labelledby="motion-title"
        />
        <span>
          <strong id="motion-title">Уменьшить анимацию</strong>
          <small id="motion-hint">
            Спокойные переходы и статичные индикаторы. Системная настройка
            уменьшения движения учитывается всегда.
          </small>
        </span>
      </label>
    </section>
  );
}
