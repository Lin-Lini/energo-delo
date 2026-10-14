import { useEffect, useState } from "react";

export type Appearance = {
  theme: "system" | "light" | "dark";
  reduceMotion: boolean;
};
export const appearanceKey = "energodelo.appearance.v1";
const defaults: Appearance = { theme: "system", reduceMotion: false };

export function readAppearance(): Appearance {
  try {
    const value = JSON.parse(
      window.localStorage.getItem(appearanceKey) || "{}",
    );
    return {
      theme: ["system", "light", "dark"].includes(value?.theme)
        ? value.theme
        : "system",
      reduceMotion: value?.reduceMotion === true,
    };
  } catch {
    return { ...defaults };
  }
}

export function applyAppearance(value: Appearance) {
  const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme =
    value.theme === "system" ? (dark ? "dark" : "light") : value.theme;
  document.documentElement.dataset.motion = value.reduceMotion
    ? "reduce"
    : "system";
}

export function useAppearance(
  notify: (message: string, error?: boolean) => void,
) {
  const [appearance, setAppearance] = useState(readAppearance);
  useEffect(() => {
    applyAppearance(appearance);
    if (appearance.theme !== "system") return;
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    const update = () => applyAppearance(appearance);
    media?.addEventListener("change", update);
    return () => media?.removeEventListener("change", update);
  }, [appearance]);

  function changeAppearance(next: Appearance) {
    setAppearance(next);
    try {
      window.localStorage.setItem(appearanceKey, JSON.stringify(next));
    } catch {
      notify(
        "Оформление изменено. Браузер не разрешил сохранить настройки.",
        true,
      );
    }
  }
  return { appearance, changeAppearance };
}
