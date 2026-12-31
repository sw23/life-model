// Makes the pictures in docs/web-app.md, which README.md shows too, from the built app (npm run build) and its "Married
// homeowners" example, in the installed Chrome. It also prints the amounts that the guide quotes.
import { chromium } from "playwright-core";
import { preview } from "vite";

const PORT = 4320;
const IMAGES = new URL("../../img/", import.meta.url).pathname;
const YEAR = 2035;

const server = await preview({ preview: { port: PORT, strictPort: true } });
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 940 }, deviceScaleFactor: 2 });
  const take = async (name, height) => {
    await page.setViewportSize({ width: 1280, height });
    await page.waitForTimeout(500); // for the charts to take the size, and the results to fade in
    await page.screenshot({ path: `${IMAGES}${name}.png` });
  };
  const settled = () => page.locator('.output[aria-busy="false"]').waitFor({ timeout: 60_000 });
  await page.goto(`http://localhost:${PORT}/life-model/`);
  await page.locator(".status").first().waitFor({ state: "detached", timeout: 90_000 });
  await page.getByLabel("Start from").selectOption("married_homeowners");
  await page.locator('input[value="Married homeowners"]').waitFor();
  await page.waitForTimeout(1000); // for its simulation to start
  await settled();
  await take("web-app", 940);

  const worth = () => page.locator(".tile strong").first().innerText();
  const real = await worth();
  await page.getByLabel("Each year's own dollars").check();
  console.log(`Net worth in the last year: ${await worth()}, which is worth ${real} in the first year`);
  await page.getByLabel(/^\d+ dollars$/).check();

  const plot = page.locator(".plot").first();
  const [first, last] = await Promise.all(["min", "max"].map(async (end) => Number(await plot.getAttribute(`aria-value${end}`))));
  await page.setViewportSize({ width: 1280, height: 1000 });
  const { width } = await plot.boundingBox();
  const position = { x: 56 + ((YEAR - first) / (last - first)) * (width - 72), y: 100 }; // the margins in LineChart.tsx
  await plot.click({ position });
  await page.getByRole("heading", { name: `What happened in ${YEAR}` }).waitFor();
  await page.locator(".detail li").first().waitFor();
  await page.evaluate(() => {
    const label = [...document.querySelectorAll("label")].find(({ textContent }) => textContent === "Retires at");
    window.scrollBy(0, label.getBoundingClientRect().top - 64); // below the bar at the top
    document.querySelector(".results").scrollTop = 0;
  });
  await plot.hover({ position });
  await take("web-app-year", 1000);

  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Compare a change" }).click();
  const retires = page.getByLabel("Retires at").first();
  await retires.fill("58");
  await retires.press("Tab");
  await page.locator(".comparison").getByText(/^-\$/).first().waitFor({ timeout: 30_000 });
  await settled();
  await page.evaluate(() => {
    document.activeElement.blur();
    window.scrollTo(0, 0);
    document.querySelector(".results").scrollTop = 0;
  });
  await page.mouse.move(0, 0);
  await take("web-app-compare", 1010);
  console.log(await page.locator(".comparison table").innerText());
} finally {
  await browser.close();
  await server.close();
}
