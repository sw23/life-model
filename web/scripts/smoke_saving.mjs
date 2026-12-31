// Part of smoke.mjs: what a visitor enters must be there on the next visit, however they leave and whatever another tab does, and
// the page's messages must work from the keyboard. The simulator is blocked, since none of this needs it.

/** What `editInTwoTabs` and `answerByKeyboard` begin with: Alex and Sam, married, who share a brokerage account. */
const SHARED = {
  spec_version: 2,
  meta: { name: "Shared", start_year: 2026, end_year: 2050 },
  people: ["Alex", "Sam"].map((name, i) => ({
    id: `person_${i + 1}`,
    name,
    age: 45,
    birth: "1981-01",
    retirement_age: 65,
    spending: { amount_annual: 30000, growth_pct: "economy" },
    accounts: [{ kind: "bank", balance: 200000 }, ...(i === 0 ? [{ kind: "brokerage", id: "fund", balance: 80000, joint: true }] : [])],
  })),
  relationships: { marriages: [{ spouses: ["person_1", "person_2"] }] },
};

const HOUSEHOLD = "life-model.household";
const BEFORE = "life-model.before";

function equal(what, actual, expected) {
  const [is, wanted] = [actual, expected].map((value) => JSON.stringify(value));
  if (is !== wanted) throw new Error(`${what} is ${is}, not ${wanted}`);
}

/** A browser of its own, whose pages have no simulator. */
async function visitor(browser, app, household) {
  const context = await browser.newContext();
  await context.route("https://cdn.jsdelivr.net/**", (route) => route.abort());
  await context.route("https://life-model.readthedocs.io/**", (route) => route.fulfill({ body: "The documentation" }));
  const stored = async (key = HOUSEHOLD) => {
    const page = await context.newPage();
    await page.goto(`${app}logo.svg`); // the same site without the app
    const text = await page.evaluate((key) => localStorage.getItem(key), key);
    await page.close();
    return JSON.parse(text);
  };
  if (household) {
    const page = await context.newPage();
    await page.goto(`${app}logo.svg`);
    await page.evaluate(([key, text]) => localStorage.setItem(key, text), [HOUSEHOLD, JSON.stringify(household)]);
    await page.close();
  }
  const open = async () => {
    const page = await context.newPage();
    await page.goto(app);
    page.on("dialog", (dialog) => dialog.accept());
    const [spending, name] = [page.getByLabel("Yearly spending").first(), page.getByLabel("Household name")];
    await spending.waitFor();
    return {
      page,
      spending,
      name,
      question: page.getByRole("alert").filter({ hasText: "Another tab has changed your household" }),
      footer: (text) => page.locator("footer").filter({ hasText: text }).waitFor({ timeout: 5_000 }),
      press: (label) => page.getByRole("button", { name: label }).first().click(),
      pressIn: (message, label) => page.getByRole("alert").filter({ hasText: message }).getByRole("button", { name: label }).click(),
    };
  };
  return { context, open, stored };
}

const type = async (field, text) => {
  await field.click();
  await field.press("ControlOrMeta+A");
  await field.pressSequentially(text);
};

/** A number is kept as soon as it is typed in full, however the page is left, and the footer says what is not saved yet. */
export async function leaveInEveryWay(browser, app) {
  const leave = {
    "closing the tab": ({ page }) => page.close({ runBeforeUnload: true }),
    "a reload": ({ page }) => page.reload(),
    "another address": ({ page }) => page.goto(`${app}logo.svg`),
    "a link": ({ page }) => page.getByRole("link", { name: "Documentation" }).click(),
    "hiding the page, as a phone does for another app": ({ page }) =>
      page.evaluate(() => {
        Object.defineProperty(document, "visibilityState", { value: "hidden" });
        document.dispatchEvent(new Event("visibilitychange"));
      }),
    "Enter and nothing more": async ({ spending, footer }) => {
      await spending.press("Enter");
      await footer("is saved in this browser");
    },
  };
  for (const [way, go] of Object.entries(leave)) {
    const { context, open, stored } = await visitor(browser, app);
    const tab = await open();
    await tab.footer("Your household is saved in this browser");
    await type(tab.spending, "48000");
    // The page has said so before a second was over, or this waits for a text that has gone.
    await tab.footer("The number you are typing is saved once you leave its field");
    await go(tab);
    equal(`The spending after ${way}`, (await stored())?.people[0].spending.amount_annual, 48000);
    await context.close();
  }
  const { context, open, stored } = await visitor(browser, app);
  const { spending, footer } = await open();
  await type(spending, "48000");
  await spending.press("Enter");
  await spending.pressSequentially("0");
  equal("What was saved on Enter while more is typed", (await stored()).people[0].spending.amount_annual, 48000);
  await footer("is saved in this browser"); // a second after the last digit
  equal("The spending after a pause", (await stored()).people[0].spending.amount_annual, 480000);
  await context.close();
}

/** Neither household is lost, nor a comparison, without a message and a way back. */
export async function editInTwoTabs(browser, app) {
  const { context, open, stored } = await visitor(browser, app, SHARED);
  const one = await open();
  const two = await open();
  const spendings = async (...tabs) => Promise.all(tabs.map((tab) => tab.spending.inputValue()));
  const saved = async () => (await stored()).people[0].spending.amount_annual;

  await two.spending.fill("45000");
  await two.name.fill("Second");
  await one.page.locator('input[value="Second"]').waitFor();
  equal("What a tab without edits of its own shows", await spendings(one), ["45,000"]);
  equal("Its questions, and its steps to undo", [await one.question.count(), await one.page.getByRole("button", { name: "Undo" }).count()], [0, 1]);

  await one.name.fill("Mine"); // the other tab has edits of its own
  await two.question.waitFor();
  await two.footer("This page is not saving your household");
  await two.spending.fill("46000");
  equal("The household after an edit in the older tab", (await stored()).meta.name, "Mine");
  await two.press("Load the other one");
  equal("The household loaded", [await two.name.inputValue(), ...(await spendings(two))], ["Mine", "45,000"]);
  await two.pressIn("from the other tab", "Undo");
  await two.footer("is saved in this browser");
  equal("The household after Undo", [await two.name.inputValue(), await saved()], ["Second", 46000]);

  await one.question.waitFor();
  await one.press("Keep this one");
  await one.footer("is saved in this browser");
  equal("The household kept", (await stored()).meta.name, "Mine");
  await one.pressIn("in place of the one from the other tab", "Undo");
  await one.footer("is saved in this browser");
  equal("The household after Undo of that", [await one.name.inputValue(), await saved()], ["Second", 46000]);
  await two.question.waitFor({ state: "detached" }); // that is its own
  await one.press("Undo");
  await one.footer("is saved in this browser");
  equal("The household after one more Undo", (await stored()).meta.name, "Mine");
  await two.page.close();

  // A comparison starts from a household that is nowhere else.
  const start = { ...SHARED, meta: { ...SHARED.meta, name: "The start" } };
  await one.page.evaluate(([key, text]) => localStorage.setItem(key, text), [BEFORE, JSON.stringify({ household: start, outcome: null })]);
  await one.page.reload();
  const three = await open();
  await three.page.evaluate((key) => localStorage.removeItem(key), BEFORE); // as "Stop comparing" does
  await three.name.fill("Third");
  await one.question.waitFor();
  await one.press("Load the other one");
  await one.footer("is saved in this browser");
  equal("The comparison after the other household is loaded", await stored(BEFORE), null);
  await one.press("Undo"); // the page's own button, not the message's
  await one.footer("is saved in this browser");
  equal("The household and its comparison after Undo", [(await stored()).meta.name, (await stored(BEFORE))?.household.meta.name], ["Mine", "The start"]);
  await three.page.close();

  // Another tab's change and its Undo, while a number is half typed here.
  await one.page.reload();
  const four = await open();
  await one.page.evaluate(() => (document.hasFocus = () => false)); // as in a tab behind another one
  await type(one.spending, "4");
  await four.name.fill("Fourth");
  await one.question.waitFor();
  await four.press("Undo");
  await one.question.waitFor({ state: "detached" });
  equal("What is saved in the middle of a number", await saved(), 45000);
  await one.spending.pressSequentially("7000");
  await one.footer("is saved in this browser");
  equal("What is saved after it", await saved(), 47000);
  await context.close();
}

/** Each message can be reached, answered and closed from the keyboard, and gives the focus back. */
export async function answerByKeyboard(browser, app) {
  const { context, open } = await visitor(browser, app, SHARED);
  const { page, spending, name, question } = await open();
  const focused = () =>
    page.evaluate(() => {
      const { activeElement: element } = document;
      return element.getAttribute("aria-label") ?? element.labels?.[0]?.textContent ?? (element.tagName === "SECTION" ? "a message" : element.textContent);
    });
  const messages = page.locator(".notice");
  const married = page.getByLabel("Alex and Sam are married");

  await married.focus();
  await page.keyboard.press("Space");
  await messages.waitFor();
  equal("The focus when a message appears", await focused(), "Alex and Sam are married");
  await page.keyboard.press("Tab");
  equal("The focus after Tab", await focused(), "Undo");
  await page.keyboard.press("Enter");
  equal("The marriage after Undo", [await married.isChecked(), await messages.count()], [true, 0]);
  equal("The focus after Undo", await focused(), "Alex and Sam are married");
  await page.keyboard.press("Space");
  await messages.waitFor();
  await page.keyboard.press("Escape");
  equal("The messages after Escape", [await messages.count(), await focused()], [0, "Alex and Sam are married"]);

  await page.getByRole("button", { name: "Remove Brokerage account" }).focus();
  await page.keyboard.press("Enter"); // which removes the button too
  await page.getByRole("button", { name: "Undo" }).first().waitFor();
  equal("The household without the account", await page.getByRole("button", { name: "Remove Brokerage account" }).count(), 0);
  await page.locator('section[aria-label="Sam"]').getByRole("button", { name: "Remove", exact: true }).focus();
  await page.keyboard.press("Enter");
  await messages.waitFor();
  await page.keyboard.press("Tab");
  equal("The focus after Tab, when what had it is gone", await focused(), "Undo");
  await page.keyboard.press("Escape");
  equal("Whether the focus is in the form then", await page.evaluate(() => document.activeElement.matches(".editor")), true);

  const other = await open();
  await spending.click();
  await other.name.fill("Other");
  await question.waitFor();
  equal("The focus when another tab has changed the household", await focused(), "a message");
  await page.keyboard.press("Escape");
  equal("The question after Escape", [await question.count(), await focused()], [0, "Yearly spending"]);
  await page.getByRole("button", { name: "Choose which to go on with" }).click();
  equal("The focus when it is asked for", [await question.count(), await focused()], [1, "a message"]);
  await page.keyboard.press("Escape");
  await name.fill("Mine");
  equal("The question after an edit", [await question.count(), await focused()], [1, "Household name"]);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  equal("The household loaded", [await name.inputValue(), await question.count()], ["Other", 0]);
  equal("The focus after it is loaded", await focused(), "Household name");
  await page.keyboard.press("Tab");
  equal("The focus after Tab, with the way back", await focused(), "Undo");
  await context.close();
}
