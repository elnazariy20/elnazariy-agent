// Mavzu: tizim / yorugʻ / qorongʻi. "system" — data-theme yoʻq, CSS prefers-color-scheme ga qaraydi.
export type Theme = "system" | "light" | "dark";
export const THEMES: Theme[] = ["system", "light", "dark"];
const KEY = "elnazariy.theme";

export function loadTheme(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

export const nextTheme = (t: Theme): Theme => THEMES[(THEMES.indexOf(t) + 1) % THEMES.length];

export const themeLabel = (t: Theme) => ({ system: "Tizim", light: "Yorugʻ", dark: "Qorongʻi" })[t];

/** Mavzuni hujjatga qoʻllaydi (va kod ranglari uslubini moslaydi); saqlash xato bersa ham ishlaydi. */
export function applyTheme(t: Theme): void {
  const root = document.documentElement;
  if (t === "system") delete root.dataset.theme;
  else root.dataset.theme = t;
  try {
    localStorage.setItem(KEY, t);
  } catch { /* xotira yopiq — mavzu faqat shu seans uchun */ }
  document.querySelectorAll<HTMLStyleElement>("style[data-hljs]").forEach((el) => {
    const mine = el.dataset.hljs as "dark" | "light";
    el.media = t === "system" ? `(prefers-color-scheme: ${mine})` : t === mine ? "all" : "not all";
  });
}
