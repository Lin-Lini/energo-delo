import { useState } from "react";
import {
  BookmarkPlus,
  Bookmark,
  ChevronDown,
  RotateCcw,
  Trash2,
} from "lucide-react";
import {
  legalFilters,
  legalViewsKey,
  loadLegalViews,
  type LegalFilters,
  type SavedLegalView,
} from "./legalViews";

export default function SavedLegalViews({
  actor,
  filters,
  onApply,
  notify,
}: {
  actor: string;
  filters: LegalFilters;
  onApply: (filters: LegalFilters) => void;
  notify: (message: string, error?: boolean) => void;
}) {
  const [views, setViews] = useState(() => loadLegalViews(actor));
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const [manageOpen, setManageOpen] = useState(false);
  const [undo, setUndo] = useState<SavedLegalView | null>(null);
  function persist(next: SavedLegalView[]) {
    try {
      window.localStorage.setItem(legalViewsKey(actor), JSON.stringify(next));
      setViews(next);
      return true;
    } catch {
      notify("Не удалось сохранить виды в этом браузере", true);
      return false;
    }
  }
  function save() {
    if (!name.trim()) return;
    if (views.length >= 20) {
      notify(
        "Можно сохранить до 20 видов. Удалите ненужный или обновите выбранный.",
        true,
      );
      return;
    }
    if (
      views.some(
        (v) => v.name.toLocaleLowerCase() === name.trim().toLocaleLowerCase(),
      )
    ) {
      notify("Вид с таким названием уже существует", true);
      return;
    }
    const view = {
      id: crypto.randomUUID(),
      name: name.trim(),
      filters: legalFilters(filters),
    };
    if (persist([...views, view])) {
      setSelected(view.id);
      setName("");
      notify("Вид сохранён в этом браузере");
    }
  }
  function update() {
    if (
      persist(
        views.map((v) =>
          v.id === selected ? { ...v, filters: legalFilters(filters) } : v,
        ),
      )
    )
      notify("Фильтры выбранного вида обновлены");
  }
  function remove() {
    if (persist(views.filter((v) => v.id !== selected))) {
      setUndo(views.find((v) => v.id === selected) || null);
      setSelected("");
      notify("Вид удалён. Его можно вернуть до закрытия страницы.");
    }
  }
  return (
    <section
      className="legal-saved-views"
      aria-label="Сохранённые виды очереди"
    >
      <div className="legal-view-picker">
        <Bookmark size={17} aria-hidden="true" />
        <label>
          Сохранённые виды
          <select
            value={selected}
            onChange={(e) => {
              setSelected(e.target.value);
              const view = views.find((v) => v.id === e.target.value);
              if (view) onApply(legalFilters(view.filters));
            }}
          >
            <option value="">Выберите подборку</option>
            {views.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}
              </option>
            ))}
          </select>
        </label>
        <button
          className="button ghost small"
          onClick={() => setManageOpen(!manageOpen)}
          aria-expanded={manageOpen}
          aria-controls="legal-view-manager"
        >
          Настроить подборки{" "}
          <ChevronDown
            size={15}
            className={manageOpen ? "is-open" : ""}
            aria-hidden="true"
          />
        </button>
      </div>
      {manageOpen && (
        <div id="legal-view-manager" className="legal-view-manager">
          <div className="legal-view-controls">
            <button
              className="button ghost small"
              disabled={!selected}
              onClick={update}
            >
              Обновить выбранный
            </button>
            <button
              className="button ghost small"
              disabled={!selected}
              onClick={remove}
            >
              <Trash2 size={15} /> Удалить вид
            </button>
          </div>
          <div className="legal-view-controls">
            <label>
              Название нового вида
              <input
                value={name}
                maxLength={80}
                placeholder="Например, мои срочные поручения"
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <button
              className="button secondary small"
              disabled={!name.trim()}
              onClick={save}
            >
              <BookmarkPlus size={15} /> Сохранить вид
            </button>
            {undo && (
              <button
                className="button ghost small"
                onClick={() => {
                  if (
                    views.length >= 20 ||
                    views.some(
                      (v) =>
                        v.name.toLocaleLowerCase() ===
                        undo.name.toLocaleLowerCase(),
                    )
                  ) {
                    notify(
                      "Для восстановления освободите место и название вида",
                      true,
                    );
                    return;
                  }
                  if (persist([...views, undo])) setUndo(null);
                }}
              >
                <RotateCcw size={15} /> Вернуть удалённый вид
              </button>
            )}
          </div>
          <small className="section-hint">
            До 20 именованных подборок для этого пользователя в этом браузере.
            Сохраняются фильтры, а не состав документов.
          </small>
        </div>
      )}
    </section>
  );
}
