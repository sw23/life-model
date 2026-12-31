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
const ABOUT = "life-model.saved";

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
      /** Load the page again, and wait until it is drawn: what another tab does before that is no news to it. */
      reload: async () => {
        await page.reload();
        await spending.waitFor();
      },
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

/** What has the focus: a field by its label, a button by its text. */
const focused = (page) =>
  page.evaluate(() => {
    const { activeElement: element } = document;
    return element.getAttribute("aria-label") ?? element.labels?.[0]?.textContent ?? (element.tagName === "SECTION" ? "a message" : element.textContent);
  });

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

  // The other tab has edits of its own, which are in what this one changes.
  await one.name.fill("Mine");
  await two.page.locator('input[value="Mine"]').waitFor();
  equal("The questions of tabs that take turns", [await one.question.count(), await two.question.count()], [0, 0]);
  await two.press("Undo"); // the last change, though it was made in the other tab
  await one.page.locator('input[value="Second"]').waitFor();
  await two.press("Redo");
  await one.page.locator('input[value="Mine"]').waitFor();

  await type(two.spending, "4");
  await two.footer("The number you are typing is saved once you leave its field");
  await two.footer("is saved in this browser"); // after a second, though the field is not left
  await one.name.fill("Mine again");
  await two.page.locator('input[value="Mine again"]').waitFor();
  await two.spending.pressSequentially("7000");
  equal("A number that goes on in what the other tab saved", [...(await spendings(two)), await two.question.count()], ["47000", 0]);
  await two.spending.press("Enter");
  await one.page.waitForFunction(() => [...document.querySelectorAll("input")].some(({ value }) => value === "47,000"));
  await type(two.spending, "45000");
  await two.spending.press("Tab");

  await type(two.spending, "4");
  await one.name.fill("Mine too");
  await two.question.waitFor();
  await two.footer("This page is not saving your household");
  await two.spending.pressSequentially("6000");
  equal("A number that goes on under the question", [...(await spendings(two)), await focused(two.page)], ["46000", "Yearly spending"]);
  equal("The household meanwhile", [(await stored()).meta.name, await saved()], ["Mine too", 45000]);
  await two.spending.press("Enter");
  await two.page.waitForFunction(() => document.activeElement.tagName === "SECTION"); // the question, once the number is there
  await two.press("Load the other one");
  equal("The household loaded", [await two.name.inputValue(), ...(await spendings(two))], ["Mine too", "45,000"]);
  await two.pressIn("from the other tab", "Undo");
  await two.footer("is saved in this browser");
  equal("The household after Undo", [await two.name.inputValue(), await saved()], ["Mine again", 46000]);

  await one.question.waitFor();
  await one.press("Keep this one");
  await one.footer("is saved in this browser");
  equal("The household kept", await saved(), 45000);
  await one.pressIn("in place of the one from the other tab", "Undo");
  await one.footer("is saved in this browser");
  equal("The household after Undo of that", await saved(), 46000);
  await two.question.waitFor({ state: "detached" }); // that is its own
  await one.press("Undo");
  await one.footer("is saved in this browser");
  equal("The household after one more Undo", await saved(), 45000);
  await two.question.waitFor();
  await two.press("Keep this one");
  await two.name.fill("Kept"); // which takes the message away
  await two.press("Undo");
  await two.press("Undo");
  await two.footer("is saved in this browser");
  equal("The other household after Undo in the page's own buttons", [await two.name.inputValue(), await saved()], ["Mine too", 45000]);
  await two.page.close();

  // A comparison starts from a household that is nowhere else.
  const start = { ...SHARED, meta: { ...SHARED.meta, name: "The start" } };
  await one.page.evaluate(([key, text]) => localStorage.setItem(key, text), [BEFORE, JSON.stringify({ household: start, outcome: null })]);
  await one.reload();
  const three = await open();
  await three.page.evaluate((key) => localStorage.removeItem(key), BEFORE); // as "Stop comparing" does
  await three.name.fill("Third");
  await one.question.waitFor();
  await one.press("Load the other one");
  await one.footer("is saved in this browser");
  equal("The comparison after the other household is loaded", await stored(BEFORE), null);
  await one.press("Undo"); // the page's own button, not the message's
  await one.footer("is saved in this browser");
  equal("The household and its comparison after Undo", [(await stored()).meta.name, (await stored(BEFORE))?.household.meta.name], ["Mine too", "The start"]);
  await three.page.close();

  // Another tab's change and its Undo, while a number is half typed here.
  await one.reload();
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

const named = (household, name) => ({ ...household, meta: { ...household.meta, name } });

/** A comparison stays stored whatever a tab behind the one that made it does. */
export async function compareInTwoTabs(browser, app) {
  for (const own of [null, { household: named(SHARED, "Its own start"), outcome: null }]) {
    const { context, open, stored } = await visitor(browser, app, SHARED);
    const start = async () => (await stored(BEFORE))?.household.meta.name;
    const store = (tab, before) => tab.page.evaluate(([key, text]) => localStorage.setItem(key, text), [BEFORE, JSON.stringify(before)]);
    const behind = await open();
    if (own) {
      await store(behind, own);
      await behind.reload();
    }
    await store(behind, { household: named(SHARED, "The start"), outcome: null }); // as the next tab does when it compares
    const front = await open();
    await type(behind.spending, "4");
    await front.name.fill("Changed");
    await behind.question.waitFor();
    await front.press("Undo"); // or "Go back to before"
    await behind.question.waitFor({ state: "detached" });
    await behind.footer("is saved in this browser");
    equal("The start of the comparison once the other tab has caught up", await start(), "The start");
    await type(behind.spending, "5");
    await front.name.fill("Changed again");
    await behind.question.waitFor();
    equal("The start of the comparison after another change", await start(), "The start");
    await behind.press("Keep this one");
    await behind.footer("is saved in this browser");
    equal("The start of the comparison after its own household is kept", await start(), own?.household.meta.name);
    await context.close();
  }
}

/** A tab that has changed nothing shows another household that a second tab opens, and has a way back to its own. */
export async function openAnotherInTwoTabs(browser, app) {
  const { context, open, stored } = await visitor(browser, app, SHARED);
  await context.unroute("https://cdn.jsdelivr.net/**");
  const one = await open();
  const two = await open();
  const menu = two.page.locator('select[aria-label="Start from"]:enabled');
  await menu.waitFor({ timeout: 90_000 });
  const shows = (tab) => tab.name.inputValue();
  const shown = (tab, name) => tab.page.locator(`input[value="${name}"]`);
  const openFile = (name) =>
    two.page.locator("input[type=file]").setInputFiles({ name: "h.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(named(SHARED, name))) });
  const another = one.page.getByRole("alert").filter({ hasText: "This is the household from the other tab." });
  // One that the page starts anew is not stored, since it has nothing in it yet.
  const ways = { "Married homeowners": () => menu.selectOption("married_homeowners"), "From a file": () => openFile("From a file"), "My household": () => menu.selectOption("new") };
  for (const [name, replace] of Object.entries(ways)) {
    await replace();
    await shown(two, name).waitFor({ timeout: 90_000 }); // its simulator reads it, once it is done with the last one
    await another.waitFor({ timeout: 30_000 });
    equal("The household from the other tab", await shows(one), name);
    await two.spending.fill("12345"); // more of the same, which needs no message
    await one.page.waitForFunction(() => document.querySelector("main").innerText !== "" && [...document.querySelectorAll("input")].some(({ value }) => value === "12,345"));
    await one.press("Undo");
    await shown(one, "Shared").waitFor();
    await one.footer("is saved in this browser");
    equal("The household after Undo", (await stored()).meta.name, "Shared");
    await two.question.waitFor(); // it has changes of its own
    await two.press("Load the other one");
    await one.reload();
  }
  await context.close();
}

/** A tab that opens, or is loaded again, while another one saves another household shows that one, and does not save its own over it. */
export async function openWhileAnotherSaves(browser, app) {
  // What the page sees of the other tab's household until then is the one before it.
  for (const until of ["it is drawn", "it listens to other tabs"]) {
    const { context, open, stored } = await visitor(browser, app, SHARED);
    const first = await open();
    const old = await first.page.evaluate(() => ({ ...localStorage }));
    await first.page.evaluate(([key, about, text]) => {
      localStorage.setItem(about, JSON.stringify({ of: text, origin: "another" }));
      localStorage.setItem(key, text);
    }, [HOUSEHOLD, ABOUT, JSON.stringify(named(SHARED, "Another"))]);
    await first.page.close();
    await context.addInitScript(
      ([until, old, key]) => {
        if (location.pathname.endsWith(".svg")) return; // where `stored` looks
        const { getItem } = Storage.prototype;
        let isLate = () => true;
        Storage.prototype.getItem = function (name) {
          return isLate() ? (old[name] ?? null) : getItem.call(this, name);
        };
        const isDrawn = () => document.querySelector("footer") !== null;
        if (until === "it is drawn") isLate = () => !isDrawn();
        const listen = window.addEventListener;
        window.addEventListener = function (type, ...rest) {
          listen.call(this, type, ...rest);
          if (type !== "storage" || until === "it is drawn" || !isDrawn()) return;
          setTimeout(() => {
            isLate = () => false;
            window.dispatchEvent(new StorageEvent("storage", { key }));
          });
        };
      },
      [until, old, HOUSEHOLD],
    );
    const tab = await open();
    await tab.page.getByRole("alert").filter({ hasText: "This is the household from the other tab." }).waitFor();
    equal(`What a page shows that saw another household once ${until}`, [await tab.name.inputValue(), await tab.question.count()], ["Another", 0]);
    equal("What is stored then", (await stored()).meta.name, "Another");
    await tab.press("Undo");
    await tab.page.locator('input[value="Shared"]').waitFor();
    await tab.footer("is saved in this browser");
    equal("The household after Undo", (await stored()).meta.name, "Shared");
    await context.close();
  }
}

/** "Keep this one" says that the household is not saved when the browser has no room for it. */
export async function keepWithoutRoom(browser, app) {
  const { context, open, stored } = await visitor(browser, app, SHARED);
  const [one, two] = [await open(), await open()];
  await type(one.spending, "4");
  await two.name.fill("Theirs");
  await one.question.waitFor();
  await one.page.evaluate(() => {
    Storage.prototype.setItem = () => {
      throw new Error("full");
    };
  });
  await one.press("Keep this one");
  await one.page.getByText("This browser did not save this household").waitFor();
  await one.footer("This browser is not saving your household");
  equal("What says that it is saved", await one.page.getByText("is saved in place").count(), 0);
  equal("The household stored", (await stored()).meta.name, "Theirs");
  await context.close();
}

/** The years in Canada of someone whose age was half typed when the page was left come out as if it had been typed in one go. */
export async function finishOnNextVisit(browser, app) {
  const lee = (years) => ({
    spec_version: 2,
    meta: { name: "Lee's", start_year: 2026, end_year: 2070, default_country: "CA" },
    people: [
      {
        id: "lee",
        name: "Lee",
        age: 45,
        birth: "1981-01",
        retirement_age: 65,
        residency: [{ country: "CA", province: "ON" }],
        prior_residence: [{ country: "CA", years }],
        spending: { amount_annual: 30000, growth_pct: "economy" },
        accounts: [{ kind: "bank", balance: 3000 }],
      },
    ],
  });
  for (const [years, half, meanwhile, finished] of [[10, "4", 10, 10], [27, "4", 27, 28], [27, "46", 28, 28]]) {
    const { context, open, stored } = await visitor(browser, app, lee(years));
    const saved = async () => {
      const { age, prior_residence } = (await stored()).people[0];
      return [age, prior_residence[0].years];
    };
    const first = await open();
    await type(first.page.getByLabel(/^Age in/), half);
    await first.page.close({ runBeforeUnload: true });
    equal(`${years} years after ${half}`, await saved(), [Number(half), meanwhile]);
    const next = await open();
    equal("The same after the page is opened again", await saved(), [Number(half), meanwhile]);
    const age = next.page.getByLabel(/^Age in/);
    await type(age, "46");
    await age.press("Tab");
    await next.footer("is saved in this browser");
    equal(`${years} years after 46`, await saved(), [46, finished]);
    await context.close();
  }
}

/** Each message can be reached, answered and closed from the keyboard, and gives the focus back. */
export async function answerByKeyboard(browser, app) {
  const { context, open } = await visitor(browser, app, SHARED);
  const { page, spending, name, question } = await open();
  const messages = page.locator(".notice");
  const married = page.getByLabel("Alex and Sam are married");

  await married.focus();
  await page.keyboard.press("Space");
  await messages.waitFor();
  equal("The focus when a message appears", await focused(page), "Alex and Sam are married");
  await page.keyboard.press("Tab");
  equal("The focus after Tab", await focused(page), "Undo");
  await page.keyboard.press("Enter");
  equal("The marriage after Undo", [await married.isChecked(), await messages.count()], [true, 0]);
  equal("The focus after Undo", await focused(page), "Alex and Sam are married");
  await page.keyboard.press("Space");
  await messages.waitFor();
  await page.keyboard.press("Escape");
  equal("The messages after Escape", [await messages.count(), await focused(page)], [0, "Alex and Sam are married"]);

  const undo = page.getByRole("button", { name: "Undo" }).first();
  await undo.click();
  await married.click();
  await messages.waitFor();
  await name.click(); // to go on with the form
  await page.keyboard.press("Tab");
  equal("The focus after Tab from another field", await focused(page), "First year");
  await page.keyboard.press("Escape");
  await undo.click();

  await page.getByRole("button", { name: "Remove Brokerage account" }).focus();
  await page.keyboard.press("Enter"); // which removes the button too
  await page.getByRole("button", { name: "Undo" }).first().waitFor();
  equal("The household without the account", await page.getByRole("button", { name: "Remove Brokerage account" }).count(), 0);
  await page.locator('section[aria-label="Sam"]').getByRole("button", { name: "Remove", exact: true }).focus();
  await page.keyboard.press("Enter");
  await messages.waitFor();
  await page.keyboard.press("Tab");
  equal("The focus after Tab, when what had it is gone", await focused(page), "Undo");
  await page.keyboard.press("Escape");
  equal("Whether the focus is in the form then", await page.evaluate(() => document.activeElement.matches(".editor")), true);

  const other = await open();
  await type(spending, "4");
  await other.name.fill("Other");
  await question.waitFor();
  equal("The focus when another tab has changed the household", await focused(page), "Yearly spending");
  await name.focus();
  await page.waitForFunction(() => document.activeElement.tagName === "SECTION"); // the number is finished
  await page.keyboard.press("Escape");
  equal("The question after Escape", [await question.count(), await focused(page)], [0, "Household name"]);
  await page.getByRole("button", { name: "Choose which to go on with" }).click();
  equal("The focus when it is asked for", [await question.count(), await focused(page)], [1, "a message"]);
  await page.keyboard.press("Escape");
  await name.fill("Mine");
  equal("The question after an edit", [await question.count(), await focused(page)], [1, "Household name"]);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  equal("The household loaded", [await name.inputValue(), await question.count()], ["Other", 0]);
  equal("The focus after it is loaded", await focused(page), "Household name");
  await page.keyboard.press("Tab");
  equal("The focus after Tab, with the way back", await focused(page), "Undo");
  await context.close();
}
