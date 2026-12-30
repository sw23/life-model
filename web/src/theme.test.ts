import { beforeEach, expect, it, vi } from "vitest";
import page from "../index.html?raw";
import notFound from "../public/404.html?raw";
import { chooseTheme, currentTheme } from "./theme";

const store = new Map<string, string>();
const storage = {
  getItem: (key: string) => store.get(key) ?? null,
  setItem: (key: string, value: string) => store.set(key, value),
};
const refuse = () => {
  throw new Error("denied");
};

/** Run what an HTML file does about the theme before it is painted. */
function load(html: string) {
  vi.stubGlobal("document", { documentElement: { dataset: {} } });
  const scripts = html.split("<script>").slice(1).map((rest) => rest.split("</script>")[0]);
  const script = scripts.find((code) => code.includes("life-model.theme"));
  if (!script) throw new Error("The page does not load the theme");
  new Function(script)();
}

beforeEach(() => {
  store.clear();
  vi.stubGlobal("localStorage", storage);
});

it.each([["the app", page], ["the page for missing addresses", notFound]])("keeps the choice on %s", (_, html) => {
  load(html);
  expect(currentTheme()).toBe("light");
  chooseTheme("dark");
  expect(currentTheme()).toBe("dark");
  load(html);
  expect(currentTheme()).toBe("dark");
  chooseTheme("light");
  load(html);
  expect(currentTheme()).toBe("light");
});

it("works without storage", () => {
  vi.stubGlobal("localStorage", { getItem: refuse, setItem: refuse });
  load(page);
  expect(currentTheme()).toBe("light");
  chooseTheme("dark");
  expect(currentTheme()).toBe("dark");
});
