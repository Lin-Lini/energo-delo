import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import SavedLegalViews from "./SavedLegalViews";
import {
  legalDefaults,
  legalFilters,
  legalViewsKey,
  loadLegalViews,
} from "./legalViews";

beforeEach(() => window.localStorage.clear());
it("saves multiple named filters and restores each without selecting documents", async () => {
  const user = userEvent.setup();
  const apply = vi.fn();
  const props = {
    actor: "local",
    filters: { ...legalDefaults, priority: "urgent" },
    onApply: apply,
    notify: vi.fn(),
  };
  const view = render(<SavedLegalViews {...props} />);
  expect(
    screen.queryByLabelText("Название нового вида"),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Настроить подборки" }));
  await user.type(screen.getByLabelText("Название нового вида"), "Срочные");
  await user.click(screen.getByRole("button", { name: "Сохранить вид" }));
  view.rerender(
    <SavedLegalViews
      {...props}
      filters={{ ...legalDefaults, status: "waiting" }}
    />,
  );
  await user.type(screen.getByLabelText("Название нового вида"), "Жду ответ");
  await user.click(screen.getByRole("button", { name: "Сохранить вид" }));
  await user.click(screen.getByRole("button", { name: "Настроить подборки" }));
  expect(
    screen.queryByLabelText("Название нового вида"),
  ).not.toBeInTheDocument();
  const stored = loadLegalViews("local");
  expect(stored).toHaveLength(2);
  await user.selectOptions(
    screen.getByLabelText("Сохранённые виды"),
    stored[0].id,
  );
  expect(apply).toHaveBeenLastCalledWith(
    expect.objectContaining({ priority: "urgent", status: "active" }),
  );
  await user.selectOptions(
    screen.getByLabelText("Сохранённые виды"),
    stored[1].id,
  );
  expect(apply).toHaveBeenLastCalledWith(
    expect.objectContaining({ status: "waiting" }),
  );
});

it("undoing deletion preserves views saved after that deletion", async () => {
  const user = userEvent.setup();
  render(
    <SavedLegalViews
      actor="local"
      filters={legalDefaults}
      onApply={vi.fn()}
      notify={vi.fn()}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Настроить подборки" }));
  await user.type(screen.getByLabelText("Название нового вида"), "Первый");
  await user.click(screen.getByRole("button", { name: "Сохранить вид" }));
  await user.click(screen.getByRole("button", { name: "Удалить вид" }));
  await user.type(screen.getByLabelText("Название нового вида"), "Второй");
  await user.click(screen.getByRole("button", { name: "Сохранить вид" }));
  await user.click(
    screen.getByRole("button", { name: "Вернуть удалённый вид" }),
  );
  expect(loadLegalViews("local").map((v) => v.name)).toEqual([
    "Второй",
    "Первый",
  ]);
});

it("migrates the old local view, isolates actors and rejects invalid stored filters", () => {
  window.localStorage.setItem(
    "energodelo.legal-view.v1",
    JSON.stringify({ ...legalDefaults, priority: "urgent" }),
  );
  expect(loadLegalViews("local")[0].filters.priority).toBe("urgent");
  expect(loadLegalViews("Анна")).toEqual([]);
  window.localStorage.setItem(legalViewsKey("Анна"), "malformed");
  expect(loadLegalViews("Анна")).toEqual([]);
  expect(
    legalFilters({
      status: "bogus",
      priority: "bogus",
      query: "a".repeat(201),
      only_issues: "true",
    }),
  ).toEqual(legalDefaults);
});
