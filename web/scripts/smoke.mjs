// Runs the built app (npm run build) in the installed Chrome: it must show results before the simulator has started,
// start Pyodide, simulate an example and explain the year tapped on a chart, as on a phone. Its tools for AI agents
// must work too, and a reload must show the last results at once.
import { chromium, devices } from "playwright-core";
import { preview } from "vite";

const server = await preview({ preview: { port: 4319, strictPort: true } });
const browser = await chromium.launch({ channel: "chrome", args: ["--enable-features=WebMCP"] });
try {
  const page = await browser.newPage(devices["Pixel 7"]);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const starting = page.locator(".status.over"); // shown with results while the simulator starts
  await page.goto("http://localhost:4319/life-model/");
  await starting.waitFor({ timeout: 5_000 });
  const tiles = page.locator(".tiles");
  const early = await tiles.innerText();
  await page.locator(".status, .problem[role=alert], .crash").first().waitFor({ state: "detached", timeout: 90_000 });
  await page.waitForFunction(() => localStorage.getItem("life-model.results")); // its own run has ended
  if ((await tiles.innerText()) !== early) throw new Error(`The site's results are not the simulator's: ${early}`);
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
  await page.getByText("Changed by an agent").or(page.locator('input[value="Changed by an agent"]')).first().waitFor();
  await page.locator('.output[aria-busy="false"]').waitFor({ timeout: 30_000 });
  const last = await tiles.innerText();
  await page.reload();
  await starting.waitFor({ timeout: 5_000 });
  if ((await tiles.innerText()) !== last) throw new Error("A reload did not show the last results");
  const problems = await page.locator(".problem[role=alert], .crash").allInnerTexts();
  if (problems.length + errors.length > 0) throw new Error([...problems, ...errors].join("\n"));
  console.log((await page.locator(".tiles").innerText()).replace(/\n+/g, " "));
} finally {
  await browser.close();
  await server.close();
}
