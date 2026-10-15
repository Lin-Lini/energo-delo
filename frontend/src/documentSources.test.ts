import { expect, it } from "vitest";
import { fieldSource } from "./documentSources";
import { makeDetail } from "./test/api";

it("находит текстовую страницу XML по настоящей цитате без выдуманного номера PDF", () => {
  const pages = [
    {
      number: 1,
      text: "Итог: 100.00\nIdDebtSum: 100.00",
      method: "xml",
      confidence: 1,
    },
  ];
  const field = {
    value: 100,
    status: "extracted",
    confidence: 1,
    evidence: { quote: "100.00", locator: "/OIp/IdDebtSum", method: "xml" },
  };
  expect(fieldSource(field, pages, 7)).toEqual({
    page: 1,
    quote: "100.00",
    revision: 7,
  });
  // No offset is chosen: both occurrences must reach the explicit source chooser.
});

it("не привязывает ручной текст или несуществующую цитату к первой странице XML", () => {
  const pages = [
    { number: 1, text: "IdDebtSum: 100.00", method: "xml", confidence: 1 },
  ];
  const field = {
    value: 100,
    status: "corrected",
    confidence: 1,
    evidence: { quote: "100.00", locator: "/OIp/IdDebtSum", method: "human" },
  };
  expect(fieldSource(field, pages, 1)).toBeNull();
  expect(
    fieldSource(
      {
        ...field,
        evidence: { ...field.evidence, method: "xml", quote: "200.00" },
      },
      pages,
      1,
    ),
  ).toBeNull();
});

it("не выбирает одну из нескольких подходящих страниц и не переносит XML-источник на PDF", () => {
  const field = {
    value: 100,
    status: "extracted",
    confidence: 1,
    evidence: { quote: "100.00", locator: "/OIp/IdDebtSum", method: "xml" },
  };
  const page = { number: 1, text: "100.00", method: "xml", confidence: 1 };
  expect(fieldSource(field, [page, { ...page, number: 2 }], 1)).toBeNull();
  expect(fieldSource(field, [{ ...page, method: "text" }], 1)).toBeNull();
});

it("сохраняет номер страницы, цитату и ревизию существующего источника PDF", () => {
  const result = makeDetail().result!;
  expect(fieldSource(result.fields.фамилия, result.pages, 9)).toEqual({
    page: 2,
    quote: "должник Иванова",
    revision: 9,
  });
});
