import type { DocumentDetail } from "./types";
import { fieldLabel } from "./ui";

type Result = NonNullable<DocumentDetail["result"]>;
type Issue = Result["issues"][number];

export interface ReviewStep {
  id: string;
  title: string;
  fields: string[];
  reasons: string[];
  guidance: string[];
  priority: number;
}

const PERSON_FIELDS = [
  "фио",
  "фамилия",
  "имя",
  "отчетство",
  "соответчики_фио",
  "соответчики_кол-во",
];
const AMOUNT_FIELDS = [
  "IdDebtSum",
  "rub_deb",
  "rub_peni",
  "rub_poshlina",
  "rub_post",
  "дз_осн",
  "дз_пени",
  "дз_пошлина",
];
const PERSON_ISSUES = new Set([
  "ambiguous_main_debtor",
  "name_ocr_variation",
  "conflicting_debtor_lists",
]);
const AMOUNT_ISSUES = new Set([
  "amount_mismatch",
  "debt_components_exceed_total",
  "debt_total_mismatch",
  "conflicting_pdf_amounts",
  "multiple_claims",
]);

const GUIDANCE: Record<string, string> = {
  ambiguous_main_debtor:
    "Сопоставьте карточки должников и резолютивную часть. Первый в списке не обязательно является основным должником.",
  name_ocr_variation:
    "Проверьте написание ФИО в повторяющихся блоках оригинала.",
  conflicting_debtor_lists:
    "Сравните полный состав участников в карточках и резолютивной части.",
  amount_mismatch:
    "Сверьте общую сумму, компоненты и их назначение в оригинале. Не подгоняйте значения под итог.",
  debt_components_exceed_total:
    "Сверьте общую сумму, компоненты и их назначение в оригинале. Не подгоняйте значения под итог.",
  debt_total_mismatch:
    "Сверьте общую сумму, компоненты и их назначение в оригинале. Не подгоняйте значения под итог.",
  conflicting_pdf_amounts:
    "Сравните суммы в описательной и резолютивной частях документа.",
  multiple_claims:
    "Разделите требования по их основаниям и периодам. Несколько сумм нельзя автоматически складывать в один долг.",
  conflicting_identifier:
    "Сопоставьте идентификатор в карточке лица и цитате акта; убедитесь, что они относятся к одному лицу.",
  conflicting_birth_date:
    "Проверьте обе даты рождения в оригинале и принадлежность сведений одному должнику.",
  invalid_date:
    "Проверьте запись даты в оригинале. Если дата некорректна в самом документе, не восстанавливайте её догадкой.",
  missing_required_field:
    "Найдите реквизит в оригинале. Если он отсутствует или неразборчив, оставьте поле пустым.",
  ocr_amount_repair:
    "Увеличьте область суммы и проверьте каждый разряд по изображению.",
  currency_not_recognized:
    "Проверьте сумму, валюту и назначение платежа по оригиналу.",
  unallocated_legal_costs:
    "Проверьте назначение расходов. Не переносите все судебные расходы в госпошлину без явного основания.",
  reversed_period:
    "Сопоставьте начало и окончание периода в оригинале; не меняйте даты местами автоматически.",
};

/** A navigation aid derived from the current result, never a new review verdict. */
export function buildReviewPlan(result: Result | null): ReviewStep[] {
  if (!result) return [];
  const steps = new Map<string, ReviewStep>();
  const personContext = result.issues.some((i) => PERSON_ISSUES.has(i.code));
  const amountContext = result.issues.some((i) => AMOUNT_ISSUES.has(i.code));
  function group(field?: string, code?: string) {
    if (
      PERSON_ISSUES.has(code || "") ||
      (personContext && PERSON_FIELDS.includes(field || ""))
    )
      return "participants";
    if (
      AMOUNT_ISSUES.has(code || "") ||
      (amountContext && AMOUNT_FIELDS.includes(field || ""))
    )
      return "amounts";
    return field ? `field:${field}` : `issue:${code}`;
  }
  function ensure(id: string, field?: string): ReviewStep {
    if (!steps.has(id)) {
      steps.set(id, {
        id,
        title:
          id === "participants"
            ? "Должник и состав участников"
            : id === "amounts"
              ? "Суммы взыскания"
              : field
                ? fieldLabel(field)
                : "Замечание по документу",
        fields: [],
        reasons: [],
        guidance: [],
        priority: 1,
      });
    }
    const step = steps.get(id)!;
    if (field && field in result!.fields && !step.fields.includes(field))
      step.fields.push(field);
    return step;
  }
  function addIssue(issue: Issue) {
    const step = ensure(group(issue.field, issue.code), issue.field);
    if (!step.reasons.includes(issue.message)) step.reasons.push(issue.message);
    const guidance = GUIDANCE[issue.code];
    if (guidance && !step.guidance.includes(guidance))
      step.guidance.push(guidance);
    if (issue.severity === "error") step.priority = 0;
    if (issue.code === "reversed_period") {
      const pair =
        issue.field === "date_start" ? "date_end" : "период_дз_оконч";
      if (pair in result!.fields && !step.fields.includes(pair))
        step.fields.push(pair);
    }
  }
  for (const issue of result.issues) {
    if (issue.severity === "info") continue;
    // The summary warning is represented by the individual uncertain fields below.
    if (
      issue.code === "uncertain_fields" &&
      Object.values(result.fields).some((f) => f.status === "uncertain")
    )
      continue;
    addIssue(issue);
  }
  for (const [key, field] of Object.entries(result.fields)) {
    if (field.status !== "uncertain") continue;
    const step = ensure(group(key), key);
    if (!step.reasons.length)
      step.reasons.push("Значение требует сверки по оригиналу.");
  }
  for (const step of steps.values()) {
    const context =
      step.id === "participants"
        ? PERSON_FIELDS
        : step.id === "amounts"
          ? AMOUNT_FIELDS
          : [];
    for (const key of context) {
      if (key in result.fields && !step.fields.includes(key))
        step.fields.push(key);
    }
    if (!step.guidance.length)
      step.guidance.push(
        "Сверьте значение и его назначение с оригиналом документа.",
      );
  }
  return [...steps.values()].sort((a, b) => a.priority - b.priority);
}
