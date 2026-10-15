import type { QueueItem } from "./legalTypes";
import DocumentStamp from "./DocumentStamp";
import { typeLabel } from "./ui";

/** Контекст дела остаётся видимым, даже если блок источников свёрнут. */
export default function CaseIdentity({ item }: { item: QueueItem }) {
  const facts = item.document.facts;
  const value = (keys: string[]) =>
    keys
      .map((key) => facts[key]?.value)
      .find((v) => v !== null && v !== undefined && v !== "");
  const number = value(["дело_номер", "IdDeloNo"]);
  const debtor = value(["фио", "DbtrName"]);
  return (
    <div className="case-identity">
      <DocumentStamp type={item.document.document_type} />
      <div>
        <small>{number ? `Дело ${number}` : "Номер дела не установлен"}</small>
        <strong>{debtor ? String(debtor) : "Должник не установлен"}</strong>
      </div>
      <span>{typeLabel(item.document.document_type)}</span>
    </div>
  );
}
