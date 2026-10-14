import { useEffect, useState } from "react";
import { ArrowUpRight, RefreshCw } from "lucide-react";
import { request } from "../api";
import { messageOf } from "../ui";
import type { QueuePage } from "../legalTypes";
import { concepts, selectItems, type Concept, type Stage } from "./data";
import { DeskConcept, IndexConcept, RouteConcept } from "./Concepts";

export default function VisualDirections() {
  const [concept, setConcept] = useState<Concept>(() => {
    const value = new URLSearchParams(window.location.search).get("concept");
    return value === "route" || value === "index" ? value : "desk";
  });
  const [data, setData] = useState<QueuePage | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [query, setQuery] = useState("");
  const [stage, setStage] = useState<Stage>("all");
  useEffect(() => {
    let cancelled = false;
    setError("");
    request<QueuePage>("/legal-workspace?status=all&page=1&page_size=100")
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setSelectedId((old) => old || result.items[0]?.document.id || "");
        }
      })
      .catch((e) => !cancelled && setError(messageOf(e)));
    return () => {
      cancelled = true;
    };
  }, [attempt]);
  const items = selectItems(data?.items || [], query, stage);
  const current =
    items.find((i) => i.document.id === selectedId) || items[0] || null;
  const props = {
    items,
    allItems: data?.items || [],
    current,
    onSelect: setSelectedId,
    query,
    onQuery: setQuery,
    stage,
    onStage: setStage,
  };
  const info = concepts.find((c) => c.id === concept)!;
  function choose(next: Concept) {
    setConcept(next);
    const url = new URL(window.location.href);
    url.searchParams.set("concept", next);
    window.history.replaceState(null, "", url.pathname + url.search);
  }
  return (
    <div className="direction-lab">
      <header className="lab-bar">
        <div className="lab-caption">
          ЭнергоДело <span>/ Композиции</span>
        </div>
        <nav aria-label="Выбор композиции">
          {concepts.map((c) => (
            <button
              key={c.id}
              aria-pressed={concept === c.id}
              onClick={() => choose(c.id)}
            >
              <span>{c.number}</span>
              {c.label}
            </button>
          ))}
        </nav>
        <a href="/">
          В сервис <ArrowUpRight size={14} />
        </a>
      </header>
      <div className="lab-note">
        <strong>{info.label}</strong>
        <p>{info.description}</p>
        <span>
          Макет для просмотра · изменения не сохраняются
          {data && data.total > data.items.length
            ? ` · показаны первые ${data.items.length} из ${data.total} документов`
            : ""}
        </span>
      </div>
      {error ? (
        <div role="alert" className="lab-error">
          <p>{error}</p>
          <button onClick={() => setAttempt((n) => n + 1)}>
            <RefreshCw size={15} />
            Повторить загрузку
          </button>
        </div>
      ) : !data ? (
        <p role="status" className="lab-loading">
          Загружаем документы стенда…
        </p>
      ) : concept === "route" ? (
        <RouteConcept {...props} />
      ) : concept === "index" ? (
        <IndexConcept {...props} />
      ) : (
        <DeskConcept {...props} />
      )}
    </div>
  );
}
