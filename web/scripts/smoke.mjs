// Runs the built app (npm run build) in the installed Chrome: it must start Pyodide, simulate an example
// and explain the year tapped on a chart, as on a phone. Its tools for AI agents must work too.
import { chromium, devices } from "playwright-core";
import { preview } from "vite";

const server = await preview({ preview: { port: 4319, strictPort: true } });
const browser = await chromium.launch({ channel: "chrome", args: ["--enable-features=WebMCP"] });
try {
  const page = await browser.newPage(devices["Pixel 7"]);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("http://localhost:4319/life-model/");
  const outcome = page.locator(".tiles, .problem[role=alert], .crash");
  await outcome.first().waitFor({ timeout: 90_000 });
  await page.getByLabel("Start from").selectOption("married_homeowners");
  await page.getByText("Net worth in 2072").waitFor({ timeout: 30_000 });
  await page.locator(".plot").first().tap();
  await page.getByRole("heading", { name: /^What happened in 20/ }).waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: "Close" }).tap();
  await page.getByText("Click a year on a chart").waitFor({ timeout: 10_000 });
  const changed = await page.evaluate(async () => {
    if (!("modelContext" in document)) return "This Chrome has no WebMCP, so the tools for AI agents were not tried.";
    const tools = await document.modelContext.getTools();
    const tool = tools.find(({ name }) => name === "change_household");
    return document.modelContext.executeTool(tool, { patch: { meta: { name: "Changed by an agent" } } });
  });
  console.log(typeof changed === "string" ? changed.slice(0, 100) : JSON.stringify(changed).slice(0, 100));
  if (JSON.stringify(changed).includes("errors")) throw new Error(JSON.stringify(changed));
  const problems = await page.locator(".problem[role=alert], .crash").allInnerTexts();
  if (problems.length + errors.length > 0) throw new Error([...problems, ...errors].join("\n"));
  console.log((await page.locator(".tiles").innerText()).replace(/\n+/g, " "));
} finally {
  await browser.close();
  await server.close();
}
