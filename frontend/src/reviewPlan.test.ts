import { describe, expect, it } from "vitest";
import { buildReviewPlan } from "./reviewPlan";
import { makeDetail } from "./test/api";

const field = (value: string | number | null, status = "extracted") => ({
  value,
  status,
  confidence: 1,
});
const issue = (
  code: string,
  message: string,
  key?: string,
  severity = "warning",
) => ({ code, message, field: key, severity });

describe("план сверки", () => {
  it("не теряет расхождение суммы, когда все значения извлечены уверенно", () => {
    const result = makeDetail().result!;
    result.fields = {
      IdDebtSum: field(100),
      rub_deb: field(110),
      rub_peni: field(0),
      rub_poshlina: field(null),
      DbtrName: field("Тестовый должник"),
    };
    result.issues = [
      issue("amount_mismatch", "Компоненты не равны итогу", "IdDebtSum"),
      issue(
        "debt_components_exceed_total",
        "Компоненты превышают итог",
        "IdDebtSum",
      ),
    ];
    const before = JSON.stringify(result);
    const plan = buildReviewPlan(result);
    expect(plan).toHaveLength(1);
    expect(plan[0].fields).toEqual([
      "IdDebtSum",
      "rub_deb",
      "rub_peni",
      "rub_poshlina",
    ]);
    expect(plan[0].reasons).toHaveLength(2);
    expect(plan[0].guidance).toHaveLength(1);
    // Navigation must not silently correct amounts or their review statuses.
    expect(JSON.stringify(result)).toBe(before);
  });

  it("объединяет ФИО при неоднозначном должнике, но сохраняет отдельный конфликт даты рождения", () => {
    const result = makeDetail().result!;
    result.fields = {
      фио: field("Тестовый А", "uncertain"),
      фамилия: field("Тестовый", "uncertain"),
      имя: field("А", "uncertain"),
      соответчики_фио: field("Тестовый А; Тестовый Б"),
      "дата рождения": field("1990-01-01", "uncertain"),
    };
    result.issues = [
      issue("ambiguous_main_debtor", "Основной должник не определён", "фио"),
      issue("name_ocr_variation", "Разное написание ФИО", "фио"),
      issue("conflicting_birth_date", "Даты различаются", "дата рождения"),
      issue("uncertain_fields", "Есть спорные поля"),
    ];
    const plan = buildReviewPlan(result);
    expect(plan).toHaveLength(2);
    expect(plan[0].fields).toEqual([
      "фио",
      "фамилия",
      "имя",
      "соответчики_фио",
    ]);
    expect(plan[0].reasons).toEqual([
      "Основной должник не определён",
      "Разное написание ФИО",
    ]);
    expect(plan[1].fields).toEqual(["дата рождения"]);
  });

  it("показывает обязательный пропуск, но не требует заполнить все пустые поля", () => {
    const result = makeDetail().result!;
    result.fields = {
      дело_дата: field(null, "missing"),
      инн: field(null, "missing"),
    };
    result.issues = [
      issue("missing_required_field", "Дата акта не найдена", "дело_дата"),
      issue("pdf_fssp_source", "Прочитан PDF", undefined, "info"),
    ];
    expect(buildReviewPlan(result).map((s) => s.fields)).toEqual([
      ["дело_дата"],
    ]);
    result.issues = [];
    expect(buildReviewPlan(result)).toEqual([]);
  });

  it("не предлагает складывать несколько требований и не размножает одинаковые причины", () => {
    const result = makeDetail().result!;
    result.fields = {
      rub_deb: field(10, "uncertain"),
      rub_peni: field(2, "uncertain"),
    };
    result.issues = [
      issue("multiple_claims", "Несколько требований", "rub_deb"),
      issue("multiple_claims", "Несколько требований", "rub_peni"),
    ];
    const [step] = buildReviewPlan(result);
    expect(step.fields).toEqual(["rub_deb", "rub_peni"]);
    expect(step.reasons).toEqual(["Несколько требований"]);
    expect(step.guidance.join(" ")).toContain(
      "нельзя автоматически складывать",
    );
  });

  it("сохраняет неизвестное предупреждение без поля и ставит ошибки раньше предупреждений", () => {
    const result = makeDetail().result!;
    result.fields = { инн: field("001", "uncertain") };
    result.issues = [
      issue("future_warning", "Новый вид замечания", "несуществующее поле"),
      issue("read_failure", "Не прочитана страница", undefined, "error"),
    ];
    const plan = buildReviewPlan(result);
    expect(plan).toHaveLength(3);
    expect(plan[0].reasons).toEqual(["Не прочитана страница"]);
    expect(plan[1].fields).toEqual([]);
    expect(plan[1].reasons).toEqual(["Новый вид замечания"]);
    expect(buildReviewPlan(null)).toEqual([]);
  });

  it("показывает обе границы перевёрнутого периода", () => {
    const result = makeDetail().result!;
    result.fields = {
      date_start: field("2026-10-15"),
      date_end: field("2026-10-01"),
    };
    result.issues = [
      issue("reversed_period", "Период перевёрнут", "date_start"),
    ];
    expect(buildReviewPlan(result)[0].fields).toEqual([
      "date_start",
      "date_end",
    ]);
  });
});
