// Runs the built app (npm run build) in the installed Chrome: it must show results before the simulator has started,
// start Pyodide, simulate an example and explain the year tapped on a chart, as on a phone. Its tools for AI agents
// must work too, a reload must show the last results at once, a change must be compared with what was before,
// undo must bring back what was typed over, in one step, and the household must be able to live in another country.
// Then `typeInForm` types into fields a digit at a time, on a page whose simulator could not start at first, and
// `replaceWhileTyping` has the household replaced in the middle of that. `saveSafely` edits it in two tabs and closes one in the
// middle of a number, and `crash` has Python stop while the page is in use.
import { chromium, devices } from "playwright-core";
import { preview } from "vite";

const APP = "http://localhost:4319/life-model/";

/** Milliseconds after which a number is saved, though its field has not been left. */
const NUMBER_IS_SAVED = 1200;

/** A household as the app saved it at first, with the state on the person. */
const SAVED_EARLIER = {
  spec_version: 1,
  meta: { name: "Saved earlier", start_year: 2026, end_year: 2040 },
  people: [
    {
      id: "person_1",
      name: "Alex",
      age: 45,
      birth: "1981-01",
      retirement_age: 65,
      state: "NY",
      spending: { amount_annual: 30000, growth_pct: "economy" },
      jobs: [{ id: "person_1_job_1", company: "Employer", salary_annual: 70000, raise_pct: "economy" }],
      accounts: [{ kind: "bank", balance: 200000 }],
    },
  ],
};

/** What is typed must come to the same as setting the field in one step, whatever its first digits would mean. */
async function typeInForm() {
  const page = await browser.newPage();
  const equal = (what, actual, expected) => {
    const [is, wanted] = [actual, expected].map((value) => JSON.stringify(value));
    if (is !== wanted) throw new Error(`${what} is ${is}, not ${wanted}`);
  };
  const household = async () => {
    await page.waitForTimeout(NUMBER_IS_SAVED);
    return page.evaluate(() => JSON.parse(localStorage.getItem("life-model.household")));
  };
  const type = async (field, text) => {
    await field.click();
    await field.press("ControlOrMeta+A");
    await field.pressSequentially(text);
  };
  const undo = page.getByRole("button", { name: "Undo" }).first();

  await page.addInitScript((saved) => {
    if (!localStorage.getItem("life-model.household")) localStorage.setItem("life-model.household", saved);
  }, JSON.stringify(SAVED_EARLIER));
  await page.route("https://cdn.jsdelivr.net/**", (route) => route.abort());
  await page.goto(APP);
  await page.getByText("The simulator could not start").waitFor({ timeout: 30_000 });

  await page.getByLabel("Add an event").selectOption("buy_home");
  await page.locator("summary", { hasText: "Buy a home" }).click();
  const [price, rate] = [page.getByLabel("Price in 2031 money"), page.getByLabel("Mortgage rate")];
  await type(rate, "4.5");
  await type(page.getByLabel("Mortgage years"), "15");
  const mortgage = async () => (await household()).events[0].home.mortgage;
  await type(price, "400000"); // starts below the down payment, which leaves no loan
  equal("The mortgage", await mortgage(), { original_amount: 340000, rate_pct: 4.5, term_years: 15 });
  await type(price, "50000");
  await price.press("Tab");
  equal("A mortgage without a loan", await mortgage(), undefined);
  await type(price, "360000");
  equal("The next mortgage", await mortgage(), { original_amount: 300000, rate_pct: 4.5, term_years: 15 });
  await type(rate, "6.125");
  await rate.press("Tab");
  equal("The rate shown", await rate.inputValue(), "6.125");
  await type(rate, "6,5");
  equal("The rate while 6,5 is typed", (await mortgage()).rate_pct, 6.125);
  await rate.press("Tab");
  await page.getByText("Use a point for decimals, as in 6.5. Still using 6.125.").waitFor();
  equal("The rate after 6,5", (await mortgage()).rate_pct, 6.125);
  await type(rate, "7"); // takes the message away

  await page.unroute("https://cdn.jsdelivr.net/**");
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.getByRole("button", { name: "Try again" }).click();
  await page.locator(".tiles").waitFor({ timeout: 90_000 });
  equal("What is wrong with a household saved earlier", await page.locator(".problem").allInnerTexts(), []);
  equal("Its residence", (await household()).people[0].residency, [{ state: "NY" }]);

  await page.getByLabel("Country").selectOption("CA");
  const [age, years] = [page.getByLabel(/^Age in/), page.getByLabel("Years in Canada since 18")];
  await type(years, "10");
  await type(age, "46"); // starts with 4, an age with no years since 18
  await age.press("Tab");
  equal("The years in Canada", [await age.inputValue(), await years.inputValue()], ["46", "10"]);
  await undo.click();
  equal("The years in Canada after Undo", [await age.inputValue(), await years.inputValue()], ["45", "10"]);
  await type(age, "4");
  await age.evaluate((field) => {
    // A visit to another window, which takes the focus from a page but not from its field.
    document.hasFocus = () => false;
    field.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    delete document.hasFocus;
    field.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
  });
  await age.pressSequentially("7");
  await age.press("Enter");
  equal("The years in Canada after another window", [await age.inputValue(), await years.inputValue()], ["47", "10"]);
  await undo.click(); // straight from the field
  equal("The age after one more Undo", await age.inputValue(), "45");
  await type(age, "200");
  await age.press("Tab");
  await page.getByText("Enter a whole number from 0 to 119. Still using 45.").waitFor();
  equal("The years in Canada after an age that is refused", await years.inputValue(), "10");

  page.on("dialog", (dialog) => dialog.accept());
  const odd = { ...SAVED_EARLIER, meta: { ...SAVED_EARLIER.meta, name: "Nowhere", default_country: "toString" } };
  const file = { name: "odd.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(odd)) };
  await page.locator("input[type=file]").setInputFiles(file);
  await page.getByRole("heading", { name: "Fix this to simulate the household" }).waitFor({ timeout: 30_000 });
  equal("The page's errors", errors, []);
  await page.close();
}

/**
 * What takes the place of the household while a number is half typed must not make that half the number to go back to: the
 * upgrade of one saved earlier, and an AI agent's change. The site's start.json is missing here, as on a bad connection.
 */
async function replaceWhileTyping() {
  const page = await browser.newPage();
  const equal = (what, actual, expected) => {
    const [is, wanted] = [actual, expected].map((value) => JSON.stringify(value));
    if (is !== wanted) throw new Error(`${what} is ${is}, not ${wanted}`);
  };
  const person = async () => {
    await page.waitForTimeout(NUMBER_IS_SAVED);
    return (await page.evaluate(() => JSON.parse(localStorage.getItem("life-model.household")))).people[0];
  };
  const undo = page.getByRole("button", { name: "Undo" }).first();
  const policy = { kind: "health", premium_annual: 6000, coverage_amount: 1000000, coverage_end_age: 64 };
  const saved = { ...SAVED_EARLIER, people: [{ ...SAVED_EARLIER.people[0], insurance: [policy] }] };
  await page.addInitScript((text) => localStorage.setItem("life-model.household", text), JSON.stringify(saved));
  await page.route("**/wheels/start.json", (route) => route.abort());
  let start;
  const held = new Promise((resolve) => (start = resolve));
  await page.route("https://cdn.jsdelivr.net/**", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto(APP);

  await page.getByLabel("Add an event").selectOption("change_job");
  await page.locator("summary", { hasText: "Salary changes" }).click();
  equal("A new salary before the simulator has started", await page.getByLabel("New yearly salary").inputValue(), "81,149");
  const salary = page.getByLabel("Yearly salary", { exact: true });
  await salary.fill("120000");
  equal("A new salary after the job's", await page.getByLabel("New yearly salary").inputValue(), "139,113");
  const retires = page.getByLabel("Retires at");
  await retires.click();
  await retires.press("ControlOrMeta+A");
  await retires.pressSequentially("6");
  start();
  await page.getByRole("heading", { name: "Fix this to simulate the household" }).waitFor({ timeout: 90_000 }); // 6 is too early
  equal("The residence of a household saved earlier", (await person()).residency, [{ state: "NY" }]);
  equal("The age while it is typed", [await retires.inputValue(), (await person()).retirement_age], ["6", 6]);
  await retires.pressSequentially("0");
  await retires.press("Tab");
  equal("The policy after an upgrade", [(await person()).retirement_age, (await person()).insurance], [60, [policy]]);
  await undo.click();
  equal("The age after Undo", (await person()).retirement_age, 65);

  const change = () =>
    page.evaluate(async () => {
      if (!("modelContext" in document)) return null;
      const tool = (await document.modelContext.getTools()).find(({ name }) => name === "change_household");
      const result = await document.modelContext.executeTool(tool, { patch: { people: { person_1: { name: "Sam" } } } });
      return JSON.stringify(result);
    });
  await salary.click();
  await salary.pressSequentially("0");
  const refused = await change();
  if (refused !== null) {
    if (!refused.includes("typing a number")) throw new Error(`An agent changed a half-typed household: ${refused}`);
    equal("The name after a refusal", (await person()).name, "Alex");
    await salary.press("Tab");
    await change();
    equal("The household after an agent's change", [(await person()).name, (await person()).jobs[0].salary_annual], ["Sam", 1200000]);
  }
  await page.close();
}

/** Neither another tab's household nor a number that is half typed may take the place of what the visitor entered. */
async function saveSafely() {
  const context = await browser.newContext();
  await context.route("https://cdn.jsdelivr.net/**", (route) => route.abort());
  const equal = (what, actual, expected) => {
    const [is, wanted] = [actual, expected].map((value) => JSON.stringify(value));
    if (is !== wanted) throw new Error(`${what} is ${is}, not ${wanted}`);
  };
  const open = async () => {
    const page = await context.newPage();
    await page.goto(APP);
    const [spending, name] = [page.getByLabel("Yearly spending"), page.getByLabel("Household name")];
    await spending.waitFor();
    const notice = page.getByRole("alert").filter({ hasText: "Another tab has changed your household" });
    return { page, spending, name, notice, press: (label) => page.getByRole("button", { name: label }).first().click() };
  };
  const one = await open();
  const stored = () => one.page.evaluate(() => JSON.parse(localStorage.getItem("life-model.household")));
  await one.name.fill("First");
  const two = await open();
  equal("The household of a second tab", await two.name.inputValue(), "First");

  await two.spending.fill("45000");
  await two.name.fill("Second");
  await one.notice.waitFor();
  equal("The first tab's household", await one.name.inputValue(), "First");
  await one.name.fill("Mine");
  equal("The household after an edit in the older tab", (await stored()).meta.name, "Second");
  await one.press("Load the other one");
  equal("The household loaded", [await one.name.inputValue(), await one.spending.inputValue()], ["Second", "45,000"]);
  equal("The questions in the first tab", await one.notice.count(), 0);
  await one.press("Undo");
  equal("The household after Undo", await one.name.inputValue(), "Mine");
  equal("The household saved after Undo", (await stored()).meta.name, "Mine");

  await two.notice.waitFor();
  await two.press("Keep this one");
  equal("The household kept", (await stored()).meta.name, "Second");
  await one.notice.waitFor();
  await two.name.fill("Mine");
  await two.spending.fill("30000"); // the same as in the first tab
  await two.spending.press("Tab");
  await one.notice.waitFor({ state: "detached" });
  await two.page.close();

  const age = one.page.getByLabel(/^Age in/);
  await age.click();
  await age.press("ControlOrMeta+A");
  await age.pressSequentially("4");
  await one.page.reload();
  equal("The age after a reload in the middle of a number", await age.inputValue(), "35");
  await age.fill("46");
  await one.page.waitForTimeout(NUMBER_IS_SAVED);
  await one.page.reload();
  equal("The age after a reload in a field that has not been left", await age.inputValue(), "46");
  await age.fill("47");
  await age.press("Tab");
  await one.page.reload();
  equal("The age after its field is left", await age.inputValue(), "47");
  await context.close();
}

/** When Python itself stops, the page says so and can start it again. */
async function crash() {
  const page = await browser.newPage();
  let crashes = true;
  await page.route("**/assets/worker-*.js", async (route) => {
    const response = await route.fetch();
    const script = await response.text();
    // Not an exception of the simulator, which the bridge would return.
    const broken = script.replace(": explain,", ": lambda year: (_ for _ in ()).throw(SystemExit(year)),");
    if (broken === script) throw new Error("The worker has no explain to break");
    await route.fulfill({ response, body: crashes ? broken : script });
  });
  await page.goto(APP);
  await page.locator(".status").first().waitFor({ state: "detached", timeout: 90_000 });
  await page.locator('.output[aria-busy="false"]').waitFor({ timeout: 30_000 });
  await page.locator(".plot").first().click();
  await page.getByRole("heading", { name: "The simulator stopped working" }).waitFor({ timeout: 10_000 });
  crashes = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await page.locator(".detail h3").first().waitFor({ timeout: 90_000 });
  if ((await page.locator(".problem[role=alert]").count()) > 0) throw new Error("The page did not recover");
  await page.close();
}

const server = await preview({ preview: { port: 4319, strictPort: true } });
const browser = await chromium.launch({ channel: "chrome", args: ["--enable-features=WebMCP"] });
try {
  const page = await browser.newPage(devices["Pixel 7"]);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const starting = page.locator(".status.over"); // shown with results while the simulator starts
  await page.goto(APP);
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
  await page.getByRole("button", { name: "Compare a change" }).tap();
  const retires = page.getByLabel("Retires at").first();
  await retires.fill("58");
  await page.locator(".comparison").getByText(/^-\$/).first().waitFor({ timeout: 30_000 });
  await page.locator('.output[aria-busy="false"]').waitFor({ timeout: 30_000 });
  const comparison = await page.locator(".comparison table").innerText();
  await page.reload();
  await page.locator(".comparison table").waitFor({ timeout: 5_000 });
  if ((await page.locator(".comparison table").innerText()) !== comparison) throw new Error("A reload lost the comparison");
  await page.locator(".status").first().waitFor({ state: "detached", timeout: 90_000 });
  await page.getByRole("button", { name: "Go back to before" }).tap();
  if ((await retires.inputValue()) !== "60") throw new Error("Going back did not bring the household back");
  await page.getByRole("button", { name: "Stop comparing" }).tap();
  await tiles.waitFor();
  const spending = page.getByLabel("Yearly spending").first();
  const typedOver = await spending.inputValue();
  await spending.fill("");
  await spending.pressSequentially("34567");
  await page.locator(".dock").getByRole("button", { name: "Undo" }).tap();
  if ((await spending.inputValue()) !== typedOver) throw new Error("Undo did not bring back the spending");
  await page.keyboard.press("ControlOrMeta+Shift+Z");
  if ((await spending.inputValue()) !== "34,567") throw new Error("Redo did not bring back what was typed");
  await page.keyboard.press("ControlOrMeta+Z");
  if ((await spending.inputValue()) !== typedOver) throw new Error("The keyboard did not undo");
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
  await page.getByLabel("Country").selectOption("CA");
  await page.getByText("for Canada: 401(k), 529 plan").waitFor();
  await page.locator(".tiles").getByText("CA$").first().waitFor({ timeout: 30_000 });
  if (/NaN|undefined/.test(await tiles.innerText())) throw new Error(`Canada lacks a figure: ${await tiles.innerText()}`);
  await page.getByLabel("CPP at 65, from their statement").first().waitFor();
  if ((await page.getByLabel("Province").first().inputValue()) !== "ON") throw new Error("Canada has no province");
  if ((await page.getByLabel(/Social Security|^State$|Medicare/).count()) > 0) throw new Error("Canada has U.S. fields");
  await page.locator(".notice").getByRole("button", { name: "Undo" }).tap();
  await page.locator(".tiles").getByText("CA$").first().waitFor({ state: "detached", timeout: 30_000 });
  await page.locator('.output[aria-busy="false"]').waitFor({ timeout: 30_000 });
  const last = await tiles.innerText();
  await page.reload();
  await starting.waitFor({ timeout: 5_000 });
  if ((await tiles.innerText()) !== last) throw new Error("A reload did not show the last results");
  const problems = await page.locator(".problem[role=alert], .crash").allInnerTexts();
  if (problems.length + errors.length > 0) throw new Error([...problems, ...errors].join("\n"));
  console.log((await page.locator(".tiles").innerText()).replace(/\n+/g, " "));
  await typeInForm();
  await replaceWhileTyping();
  await saveSafely();
  await crash();
} finally {
  await browser.close();
  await server.close();
}
