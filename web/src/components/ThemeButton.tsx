import { useState } from "react";
import { chooseTheme, currentTheme } from "../theme";

/** Named after the theme it switches to. */
export function ThemeButton() {
  const [theme, setTheme] = useState(currentTheme);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      className="theme"
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
      onClick={() => {
        chooseTheme(next);
        setTheme(next);
      }}
    >
      {next === "dark" ? "Dark" : "Light"}
    </button>
  );
}
