import { useEffect, useRef, useState } from "react";
import { LocateFixed, RefreshCw } from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import type { SourceMatch, SourceTarget } from "./types";

export const sourceSlice = (text: string, start?: number, end?: number) =>
  Array.from(text).slice(start, end).join("");

type Location = {
  matches: SourceMatch[];
  total: number;
  page: number;
  original_available: boolean;
};

type Props = {
  id: string;
  filename: string;
  revision: number;
  page: number;
  text: string;
  asText: boolean;
  anchor: SourceTarget | null;
  zoom?: number;
  onImageError: () => void;
  onShowText?: () => void;
};

export default function SourcePreview({
  id,
  filename,
  revision,
  page,
  text,
  asText,
  anchor,
  zoom = 1,
  onImageError,
  onShowText,
}: Props) {
  const [location, setLocation] = useState<Location | null>(null);
  const [resolvedFor, setResolvedFor] = useState<SourceTarget | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [loadedPage, setLoadedPage] = useState<number | null>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const active = anchor?.page === page ? anchor : null;

  useEffect(() => {
    setLocation(null);
    setChoice(null);
    setError("");
    setPending(false);
    if (!active?.quote) return;
    const abort = new AbortController();
    setPending(true);
    request<Location>(`/documents/${encodeURIComponent(id)}/source/locate`, {
      method: "POST",
      signal: abort.signal,
      body: JSON.stringify({
        revision: active.revision ?? revision,
        page,
        quote: active.quote,
        ...(active.start != null && active.end != null
          ? { start: active.start, end: active.end }
          : {}),
        page_text_sha256: active.page_text_sha256 ?? undefined,
      }),
    })
      .then((result) => {
        if (abort.signal.aborted) return;
        setLocation(result);
        setResolvedFor(active);
        setChoice(result.total === 1 ? 0 : null);
      })
      .catch((e) => !abort.signal.aborted && setError(messageOf(e)))
      .finally(() => !abort.signal.aborted && setPending(false));
    return () => abort.abort();
  }, [id, revision, page, active, attempt]);

  const match = choice == null ? null : location?.matches[choice];
  const selected =
    match && match.page === page && resolvedFor === active ? match : null;

  function scrollToHighlight() {
    const container = canvas.current;
    const highlight = container?.querySelector(".source-highlight, mark");
    if (!container || !highlight) return;
    const rect = highlight.getBoundingClientRect();
    container.scrollTo?.({
      top: Math.max(
        0,
        container.scrollTop +
          rect.top -
          container.getBoundingClientRect().top -
          container.clientHeight * 0.35,
      ),
      left: Math.max(
        0,
        container.scrollLeft +
          rect.left -
          container.getBoundingClientRect().left -
          container.clientWidth * 0.25,
      ),
      behavior: "auto",
    });
  }

  useEffect(() => {
    canvas.current?.scrollTo?.({ top: 0, behavior: "auto" });
  }, [id, page]);

  useEffect(() => {
    scrollToHighlight();
    if (!canvas.current || typeof ResizeObserver === "undefined") return;
    // A mobile pane can be hidden when the location arrives. Reveal it at the fact,
    // and keep the same fact visible when the document column changes width.
    const observer = new ResizeObserver(() => {
      const container = canvas.current;
      const highlight = container?.querySelector(".source-highlight, mark");
      if (!container?.clientHeight || !highlight) return;
      const area = container.getBoundingClientRect();
      const rect = highlight.getBoundingClientRect();
      if (
        rect.top < area.top + 4 ||
        rect.bottom > area.bottom - 4 ||
        rect.left < area.left + 4 ||
        rect.right > area.right - 4
      )
        scrollToHighlight();
    });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, [selected, asText, loadedPage, zoom]);

  return (
    <>
      {active && (
        <div className="source-location" aria-live="polite">
          {pending ? (
            <span role="status">Ищем место в оригинале…</span>
          ) : error ? (
            <>
              <span role="alert">{error}</span>
              <button
                className="button ghost small"
                onClick={() => setAttempt((value) => value + 1)}
              >
                <RefreshCw size={14} /> Повторить
              </button>
            </>
          ) : location?.total === 0 ? (
            <span>
              Цитата не найдена на этой странице. Найдите её часть во вкладке
              «Поиск».
            </span>
          ) : location && location.total > 1 ? (
            <label>
              Цитата встречается {location.total} раз. Выберите место:
              <select
                aria-label="Выбрать вхождение цитаты"
                value={choice ?? ""}
                onChange={(event) =>
                  setChoice(
                    event.target.value === ""
                      ? null
                      : Number(event.target.value),
                  )
                }
              >
                <option value="">Выберите вхождение</option>
                {location.matches.map((item, index) => (
                  <option value={index} key={item.start}>
                    {index + 1}. {item.snippet.text.replace(/\s+/g, " ")}
                  </option>
                ))}
              </select>
              {location.total > location.matches.length && (
                <small>
                  Показаны первые {location.matches.length}. Уточните фразу
                  через поиск.
                </small>
              )}
            </label>
          ) : selected ? (
            <span>
              {asText
                ? "Фрагмент выделен в тексте"
                : selected.boxes?.length
                  ? "Фрагмент выделен в оригинале"
                  : "Фрагмент найден в тексте. Координаты изображения недоступны."}
            </span>
          ) : null}
          {selected && !asText && !selected.boxes?.length && onShowText ? (
            <button className="button ghost small" onClick={onShowText}>
              Показать фрагмент в тексте
            </button>
          ) : selected && (asText || !!selected.boxes?.length) ? (
            <button className="button ghost small" onClick={scrollToHighlight}>
              <LocateFixed size={14} /> К выделению
            </button>
          ) : null}
        </div>
      )}
      <div ref={canvas} className={`source-canvas ${asText ? "as-text" : ""}`}>
        {asText ? (
          <pre className="source-text">
            {selected ? (
              <>
                {sourceSlice(text, 0, selected.start)}
                <mark>{sourceSlice(text, selected.start, selected.end)}</mark>
                {sourceSlice(text, selected.end)}
              </>
            ) : (
              text || "Текст страницы пока не извлечён."
            )}
          </pre>
        ) : (
          <div
            className="source-sheet"
            style={{ width: `${zoom * 100}%`, maxWidth: 780 * zoom }}
          >
            <img
              key={`${id}:${page}`}
              className="source-page"
              src={`/api/documents/${encodeURIComponent(id)}/pages/${page}`}
              alt={`Страница ${page} документа ${filename}`}
              onLoad={() => setLoadedPage(page)}
              onError={onImageError}
            />
            {selected?.boxes?.length && loadedPage === page ? (
              <svg
                className="source-overlay"
                viewBox="0 0 1 1"
                preserveAspectRatio="none"
                role="img"
                aria-label="Выделенный фрагмент источника"
              >
                {selected.boxes.map(([x0, y0, x1, y1], index) => (
                  <rect
                    key={index}
                    className="source-highlight"
                    x={x0}
                    y={y0}
                    width={x1 - x0}
                    height={y1 - y0}
                    vectorEffect="non-scaling-stroke"
                  />
                ))}
              </svg>
            ) : null}
          </div>
        )}
      </div>
    </>
  );
}
