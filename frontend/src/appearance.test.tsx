import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import AppearanceSettings from "./AppearanceSettings";
import { appearanceKey, readAppearance, useAppearance } from "./appearance";

beforeEach(() => {
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.motion;
});

function media(dark: boolean) {
  const listeners = new Set<() => void>();
  const result = {
    matches: dark,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  };
  vi.stubGlobal("matchMedia", () => result);
  return {
    listeners,
    change(dark: boolean) {
      result.matches = dark;
      act(() => listeners.forEach((fn) => fn()));
    },
  };
}

function Settings({
  notify = vi.fn(),
}: {
  notify?: (message: string, error?: boolean) => void;
}) {
  const { appearance, changeAppearance } = useAppearance(notify);
  return <AppearanceSettings value={appearance} onChange={changeAppearance} />;
}

it("follows system theme changes and releases its listener on unmount", () => {
  const system = media(true);
  const view = render(<Settings />);
  expect(document.documentElement.dataset.theme).toBe("dark");
  system.change(false);
  expect(document.documentElement.dataset.theme).toBe("light");
  view.unmount();
  expect(system.listeners.size).toBe(0);
});

it("remembers explicit theme and motion choices across remounts", async () => {
  const system = media(true);
  const user = userEvent.setup();
  const view = render(<Settings />);
  await user.click(screen.getByRole("button", { name: /Светлая/ }));
  await user.click(
    screen.getByRole("checkbox", { name: "Уменьшить анимацию" }),
  );
  expect(document.documentElement.dataset.theme).toBe("light");
  expect(document.documentElement.dataset.motion).toBe("reduce");
  system.change(true);
  expect(document.documentElement.dataset.theme).toBe("light");
  view.unmount();
  render(<Settings />);
  expect(screen.getByRole("button", { name: /Светлая/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(
    screen.getByRole("checkbox", { name: "Уменьшить анимацию" }),
  ).toBeChecked();
  await user.click(screen.getByRole("button", { name: /Как в системе/ }));
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(system.listeners.size).toBe(1);
});

it("handles invalid or unavailable browser storage without breaking the page", async () => {
  window.localStorage.setItem(appearanceKey, "broken");
  expect(readAppearance()).toEqual({ theme: "system", reduceMotion: false });
  window.localStorage.setItem(
    appearanceKey,
    JSON.stringify({ theme: "unknown", reduceMotion: "yes" }),
  );
  expect(readAppearance()).toEqual({ theme: "system", reduceMotion: false });
  const notify = vi.fn();
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("Storage blocked");
  });
  render(<Settings notify={notify} />);
  await userEvent.click(screen.getByRole("button", { name: /Тёмная/ }));
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(notify).toHaveBeenCalledWith(
    expect.stringContaining("не разрешил сохранить"),
    true,
  );
});
