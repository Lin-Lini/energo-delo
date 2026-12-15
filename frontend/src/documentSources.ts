import type { DocumentDetail, Field, SourceTarget } from "./types";

type Pages = NonNullable<DocumentDetail["result"]>["pages"];

/** XML evidence has a path, not a PDF page. Resolve its actual text page only. */
export function fieldSource(
  field: Field,
  pages: Pages,
  revision: number,
): SourceTarget | null {
  const evidence = field.evidence;
  if (!evidence) return null;
  if (evidence.page && pages.some((p) => p.number === evidence.page)) {
    return { page: evidence.page, quote: evidence.quote || "", revision };
  }
  if (evidence.method !== "xml" || !evidence.locator || !evidence.quote)
    return null;
  const found = pages.filter(
    (p) => p.method === "xml" && p.text.includes(evidence.quote!),
  );
  if (found.length !== 1) return null;
  // Repeated occurrences within this page are resolved by SourcePreview's chooser.
  return { page: found[0].number, quote: evidence.quote, revision };
}
