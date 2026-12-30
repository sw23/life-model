export type Theme = "light" | "dark";

/** `index.html` and `public/404.html` read it too, before the page is first painted. */
const KEY = "life-model.theme";

/** The theme on the page: light unless the visitor has chosen dark, whatever their system uses. */
export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function chooseTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // The choice lasts until the page is closed.
  }
}
