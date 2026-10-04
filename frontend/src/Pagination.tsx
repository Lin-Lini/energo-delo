import { ChevronLeft, ChevronRight } from "lucide-react";

/** Номера страниц для показа: первая, последняя и соседние с текущей. */
export function visiblePages(page: number, pageCount: number) {
  const pages: number[] = [];
  for (let number = 1; number <= pageCount; number++) {
    if (
      pageCount <= 7 ||
      number === 1 ||
      number === pageCount ||
      Math.abs(number - page) <= 1
    )
      pages.push(number);
  }
  return pages;
}

export default function Pagination({
  page,
  pageCount,
  onChange,
  label = "Страницы",
}: {
  page: number;
  pageCount: number;
  onChange: (page: number) => void;
  label?: string;
}) {
  if (pageCount <= 1) return null;
  const pages = visiblePages(page, pageCount);
  return (
    <nav className="pagination" aria-label={label}>
      <button
        className="pagination-button"
        aria-label="Предыдущая страница"
        disabled={page <= 1}
        onClick={() => onChange(page - 1)}
      >
        <ChevronLeft size={16} />
      </button>
      {pages.map((number, index) => (
        <span className="pagination-item" key={number}>
          {index > 0 && number - pages[index - 1] > 1 && (
            <span className="pagination-gap" aria-hidden="true">
              …
            </span>
          )}
          <button
            className="pagination-button"
            aria-label={`Страница ${number}`}
            aria-current={number === page ? "page" : undefined}
            onClick={() => onChange(number)}
          >
            {number}
          </button>
        </span>
      ))}
      <button
        className="pagination-button"
        aria-label="Следующая страница"
        disabled={page >= pageCount}
        onClick={() => onChange(page + 1)}
      >
        <ChevronRight size={16} />
      </button>
    </nav>
  );
}
