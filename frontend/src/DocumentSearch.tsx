import { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { request } from "./api";
import { messageOf } from "./ui";
import { sourceSlice } from "./SourcePreview";
import type { SourceMatch, SourceTarget } from "./types";

type Results = {
  query: string;
  matches: SourceMatch[];
  total: number;
  offset: number;
  pages_searched: number;
  empty_pages: number;
};

type Props = {
  id: string;
  revision: number;
  onSelect: (target: SourceTarget) => void;
};

export default function DocumentSearch({ id, revision, onSelect }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Results | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const epoch = useRef(0);
  const limit = 30;

  useEffect(() => {
    setResults(null);
    setSelected(null);
    setPending(false);
    setError("");
    ++epoch.current;
    controller.current?.abort();
    return () => {
      ++epoch.current;
      controller.current?.abort();
    };
  }, [id, revision]);

  async function search(offset = 0) {
    if (!query.trim()) return;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    const current = ++epoch.current;
    setPending(true);
    setError("");
    setSelected(null);
    setResults(null);
    try {
      const result = await request<Results>(
        `/documents/${encodeURIComponent(id)}/source/search`,
        {
          method: "POST",
          signal: abort.signal,
          body: JSON.stringify({
            query: query.trim(),
            revision,
            offset,
            limit,
          }),
        },
      );
      if (current === epoch.current && !abort.signal.aborted)
        setResults(result);
    } catch (e) {
      if (current === epoch.current && !abort.signal.aborted)
        setError(messageOf(e));
    } finally {
      if (current === epoch.current && !abort.signal.aborted) setPending(false);
    }
  }

  return (
    <div className="document-search">
      <form
        className="document-search-form"
        onSubmit={(event) => {
          event.preventDefault();
          void search();
        }}
      >
        <label htmlFor="document-source-query">Найти во всём документе</label>
        <div>
          <input
            id="document-source-query"
            type="search"
            autoComplete="off"
            maxLength={240}
            value={query}
            placeholder="Фраза, сумма или номер"
            onChange={(event) => {
              setQuery(event.target.value);
              setResults(null);
              setError("");
              ++epoch.current;
              controller.current?.abort();
              setPending(false);
            }}
          />
          <button
            className="button primary small"
            disabled={!query.trim() || pending}
          >
            <Search size={15} /> Найти
          </button>
        </div>
      </form>
      {pending && (
        <p role="status" className="section-hint">
          Ищем на всех страницах…
        </p>
      )}
      {error && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
      {results ? (
        <>
          <p className="section-hint" role="status">
            Совпадений: {results.total}. Проверено страниц:{" "}
            {results.pages_searched}.
            {results.empty_pages > 0 &&
              ` Без извлечённого текста: ${results.empty_pages}.`}
          </p>
          {results.total === 0 && (
            <p>
              Попробуйте более короткую фразу. Отсутствие совпадения в
              распознанном тексте не подтверждает отсутствие факта в оригинале.
            </p>
          )}
          <div className="source-search-results">
            {results.matches.map((match) => {
              const key = `${match.page}:${match.start}`;
              return (
                <button
                  key={key}
                  className="source-search-hit"
                  aria-pressed={selected === key}
                  onClick={() => {
                    setSelected(key);
                    onSelect({
                      page: match.page,
                      quote: match.quote,
                      start: match.start,
                      end: match.end,
                      revision,
                      page_text_sha256: match.page_text_sha256,
                    });
                  }}
                >
                  <strong>
                    Страница {match.page} <span>Показать в оригинале →</span>
                  </strong>
                  <span>
                    {sourceSlice(match.snippet.text, 0, match.snippet.start)}
                    <mark>
                      {sourceSlice(
                        match.snippet.text,
                        match.snippet.start,
                        match.snippet.end,
                      )}
                    </mark>
                    {sourceSlice(match.snippet.text, match.snippet.end)}
                  </span>
                </button>
              );
            })}
          </div>
          {results.total > limit && (
            <div className="source-search-pagination">
              <button
                className="button secondary small"
                disabled={results.offset === 0 || pending}
                onClick={() => void search(Math.max(0, results.offset - limit))}
              >
                Назад
              </button>
              <span>
                {results.offset + 1}–
                {Math.min(results.offset + limit, results.total)} из{" "}
                {results.total}
              </span>
              <button
                className="button secondary small"
                disabled={results.offset + limit >= results.total || pending}
                onClick={() => void search(results.offset + limit)}
              >
                Далее
              </button>
            </div>
          )}
        </>
      ) : (
        !pending &&
        !error && (
          <p className="section-hint">
            Поиск по тексту всех страниц, включая OCR. Нажмите на совпадение,
            чтобы проверить его по оригиналу.
          </p>
        )
      )}
    </div>
  );
}
