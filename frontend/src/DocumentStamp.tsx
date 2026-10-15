import { typeLabel } from "./ui";

/** Короткое обозначение типа, а не сгенерированная миниатюра оригинала. */
export default function DocumentStamp({ type }: { type: string }) {
  const label: Record<string, string> = {
    court_order: "СП",
    execution_writ: "ИЛ",
    fssp: "ФССП",
    legal_act: "СА",
  };
  return (
    <span className="document-stamp" title={typeLabel(type)} aria-hidden="true">
      <span>{label[type] || "ДОК"}</span>
    </span>
  );
}
