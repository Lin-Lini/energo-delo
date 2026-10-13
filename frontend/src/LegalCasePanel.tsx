import { useEffect, useState } from "react";
import { AlertTriangle, ExternalLink, Link2, Unlink } from "lucide-react";
import { request } from "./api";
import { fieldLabel, messageOf, shortFilename, typeLabel } from "./ui";
import { legalDate } from "./legalDates";
import type { CaseView, RelatedDocuments } from "./legalTypes";

export default function LegalCasePanel({
  id,
  canLink,
  onOpen,
  notify,
}: {
  id: string;
  canLink: boolean;
  onOpen: (id: string) => void;
  notify: (text: string, error?: boolean) => void;
}) {
  const [data, setData] = useState<CaseView | null>(null);
  const [related, setRelated] = useState<RelatedDocuments | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setError("");
    Promise.all([
      request<CaseView>(`/documents/${id}/case`),
      request<RelatedDocuments>(`/documents/${id}/related`),
    ])
      .then(([a, b]) => {
        if (!cancelled) {
          setData(a);
          setRelated(b);
        }
      })
      .catch((e) => !cancelled && setError(messageOf(e)));
    return () => {
      cancelled = true;
    };
  }, [id, generation]);
  async function link(target: string, remove = false) {
    setBusy(true);
    try {
      await request("/document-links", {
        method: remove ? "DELETE" : "POST",
        body: JSON.stringify({
          source_id: id,
          target_id: target,
          relation: "same_case",
        }),
      });
      setGeneration((g) => g + 1);
      notify(remove ? "Связь документов снята" : "Документы связаны в дело");
    } catch (e) {
      notify(messageOf(e), true);
    } finally {
      setBusy(false);
    }
  }
  if (error)
    return (
      <div className="notice notice-danger" role="alert">
        {error}
        <button
          className="button secondary small"
          onClick={() => setGeneration((g) => g + 1)}
        >
          Повторить
        </button>
      </div>
    );
  if (!data || !related) return <p role="status">Загрузка документов дела…</p>;
  const confirmed = new Set(
    related.confirmed_links
      .filter((l) => l.relation === "same_case")
      .map((l) => (l.source_id === id ? l.target_id : l.source_id)),
  );
  const candidates = related.candidates.filter(
    (c) => !confirmed.has(c.document_id),
  );
  return (
    <div className="legal-case-panel">
      <h3>
        Документы дела{" "}
        <span className="legal-count">{data.documents.length}</span>
      </h3>
      <p className="legal-muted">
        Связи подтверждаются сотрудником. Совпадение номера помогает найти
        кандидатов; значения каждого документа сохраняются со своим источником.
      </p>
      {data.truncated && (
        <p className="notice notice-warning">
          Дело содержит больше 200 связей. Показана часть документов.
        </p>
      )}
      {data.requires_review && (
        <section className="legal-differences">
          <h4>
            <AlertTriangle size={17} />
            Значения требуют сопоставления
          </h4>
          <p>{data.note}</p>
          {Object.entries(data.differences).map(([key, entries]) => (
            <div key={key}>
              <strong>
                {key === "principal"
                  ? "Основной долг"
                  : key === "debtor"
                    ? "Должник"
                    : key}
              </strong>
              <ul>
                {entries.map((entry, index) => (
                  <li key={index}>
                    <button
                      className="legal-text-button"
                      onClick={() => onOpen(entry.document_id)}
                    >
                      {shortFilename(
                        data.documents.find((d) => d.id === entry.document_id)
                          ?.filename || entry.document_id,
                      )}
                    </button>{" "}
                    · {fieldLabel(entry.field)}: <b>{entry.value}</b>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}
      <ol className="legal-timeline">
        {data.documents.map((doc) => (
          <li key={doc.id}>
            <span className="legal-timeline-dot" />
            <div>
              <span className="legal-muted">
                {doc.date ? legalDate(doc.date, true) : "Дата не установлена"} ·{" "}
                {typeLabel(doc.document_type)}
              </span>
              <button
                className="legal-text-button"
                onClick={() => onOpen(doc.id)}
              >
                <ExternalLink size={14} />
                {shortFilename(doc.filename)}
              </button>
            </div>
            {canLink && confirmed.has(doc.id) && (
              <button
                className="icon-button small"
                disabled={busy}
                aria-label={`Снять связь: ${shortFilename(doc.filename)}`}
                onClick={() => void link(doc.id, true)}
              >
                <Unlink size={15} />
              </button>
            )}
          </li>
        ))}
      </ol>
      <h3>Найденные совпадения</h3>
      {!candidates.length ? (
        <p className="legal-muted">Новых совпадений по номеру дела нет.</p>
      ) : (
        candidates.map((candidate) => (
          <div className="legal-candidate" key={candidate.document_id}>
            <div>
              <button
                className="legal-text-button"
                onClick={() => onOpen(candidate.document_id)}
              >
                {shortFilename(candidate.filename)}
              </button>
              <small>Номер: {candidate.case_numbers.join(", ")}</small>
            </div>
            {canLink && (
              <button
                className="button secondary small"
                disabled={busy}
                onClick={() => void link(candidate.document_id)}
              >
                <Link2 size={14} />
                Связать с делом
              </button>
            )}
          </div>
        ))
      )}
    </div>
  );
}
