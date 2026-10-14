export const legalDefaults = {
  query: "",
  status: "active",
  assignee: "all",
  priority: "all",
  kind: "all",
  due: "all",
  tag: "",
  document_type: "all",
  only_issues: false,
  sort: "priority",
};
export type LegalFilters = typeof legalDefaults;
export interface SavedLegalView {
  id: string;
  name: string;
  filters: LegalFilters;
}
export const legalViewsKey = (actor: string) =>
  `energodelo.legal-views.v2.${actor}`;
export function legalFilters(value: unknown): LegalFilters {
  const result = { ...legalDefaults };
  if (!value || typeof value !== "object") return result;
  const raw = value as Record<string, unknown>;
  const enums = {
    status: [
      "active",
      "all",
      "unassigned",
      "open",
      "in_progress",
      "waiting",
      "completed",
    ],
    priority: ["all", "low", "normal", "high", "urgent"],
    kind: ["all", "review", "objection", "claim", "enforcement", "other"],
    due: ["all", "overdue", "week", "none"],
    sort: ["priority", "due", "newest"],
  };
  for (const key of Object.keys(enums) as (keyof typeof enums)[]) {
    if (typeof raw[key] === "string" && enums[key].includes(raw[key] as string))
      result[key] = raw[key] as string;
  }
  for (const [key, max] of [
    ["query", 200],
    ["assignee", 120],
    ["tag", 40],
    ["document_type", 40],
  ] as const)
    if (typeof raw[key] === "string" && raw[key].length <= max)
      result[key] = raw[key];
  if (typeof raw.only_issues === "boolean")
    result.only_issues = raw.only_issues;
  return result;
}
export function loadLegalViews(actor: string): SavedLegalView[] {
  try {
    const stored = window.localStorage.getItem(legalViewsKey(actor));
    if (!stored && actor === "local") {
      const legacy = window.localStorage.getItem("energodelo.legal-view.v1");
      return legacy
        ? [
            {
              id: "legacy",
              name: "Сохранённый вид",
              filters: legalFilters(JSON.parse(legacy)),
            },
          ]
        : [];
    }
    const raw = JSON.parse(stored || "[]");
    if (!Array.isArray(raw)) return [];
    const found = new Set<string>();
    return raw
      .filter((v) => {
        if (
          !v ||
          typeof v.id !== "string" ||
          !/^[a-zA-Z0-9-]{1,80}$/.test(v.id) ||
          typeof v.name !== "string" ||
          !v.name.trim() ||
          v.name.length > 80 ||
          found.has(v.id)
        )
          return false;
        found.add(v.id);
        return true;
      })
      .slice(0, 20)
      .map((v) => ({
        id: v.id,
        name: v.name,
        filters: legalFilters(v.filters),
      }));
  } catch {
    return [];
  }
}
