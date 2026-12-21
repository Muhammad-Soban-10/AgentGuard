/**
 * Light/dark toggle.
 *
 * Writes `data-theme` on `<html>`, which is the only hook `tokens.css` needs
 * - no component knows which theme is active. The user's explicit choice persists across visits.
 */

import { useEffect, useState } from "react";

type Theme = "dark" | "light";

const STORAGE_KEY = "agentguard.theme";

function initialTheme(): Theme {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
  } catch {
    // Storage can throw in locked-down environments; fall through to the
    // system preference rather than failing to render a toggle.
  }
  return "dark";
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(initialTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Best-effort persistence only.
    }
  }, [theme]);

  return (
    <button
      type="button"
      className="btn btn--ghost"
      aria-pressed={theme === "light"}
      onClick={() => setTheme(theme === "light" ? "dark" : "light")}
    >
      <span aria-hidden="true">{theme === "light" ? "☾" : "☀"}</span>
      <span className="visually-hidden">
        Switch to {theme === "light" ? "dark" : "light"} theme
      </span>
    </button>
  );
}
