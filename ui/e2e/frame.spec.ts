import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

// The house rule for desktop apps: the title bar and app frame never move, only the main pane scrolls.
test("only the main pane scrolls, never the app frame", async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    localStorage.setItem("filingforge.settings", JSON.stringify({
      dest: "/Users/test/FilingForgeLibrary", years: 1, everything: false,
      categories: ["annual_report", "results"], openWhenDone: false, beta: false,
    }));
  });
  await page.route("**/resolve", (route) => route.fulfill({ json: { candidates: [{
    scrip_code: "532790", company: "Tanla Platforms Ltd", is_primary: true, symbol: "TANLA",
  }] } }));
  await page.route("**/library**", (route) => route.fulfill({ json: { companies: [] } }));

  await page.setViewportSize({ width: 980, height: 720 });
  await page.goto("/");
  await page.getByPlaceholder(/look up a company/i).fill("tan");
  await page.getByRole("option").filter({ hasText: "Tanla Platforms Ltd" }).click();
  const buildButton = page.getByRole("button", { name: /Build library/i });
  const titlebar = page.locator(".titlebar");
  const before = await titlebar.boundingBox();

  // the last control is reachable, and reaching it leaves the title bar where it was
  await buildButton.scrollIntoViewIfNeeded();
  await expect(buildButton).toBeInViewport({ ratio: 1 });
  if (process.env.FF_SHOTS) {
    mkdirSync(process.env.FF_SHOTS, { recursive: true });
    await page.screenshot({ path: path.join(process.env.FF_SHOTS, `frame-${testInfo.project.name}.png`) });
  }
  expect(await titlebar.boundingBox()).toEqual(before);

  // tall filler in both the pane and the shell, then every way code can move a frame
  await page.evaluate(() => {
    for (const box of [".stage", ".app"]) {
      const filler = document.createElement("div");
      filler.style.cssText = "flex:none;height:3000px";
      document.querySelector(box)!.append(filler);
      filler.scrollIntoView({ block: "end" });
    }
    for (const el of [document.documentElement, document.body, document.querySelector(".app")!]) el.scrollTop = 500;
    window.scrollTo(0, 500);
  });
  await expect.poll(() => page.evaluate(() =>
    [window.scrollY, document.documentElement.scrollTop, document.body.scrollTop, document.querySelector(".app")!.scrollTop],
  )).toEqual([0, 0, 0, 0]);
  expect(await titlebar.boundingBox()).toEqual(before);

  // the first line of the pane is still reachable when its content is taller than the window
  await page.evaluate(() => { document.querySelector(".stage")!.scrollTop = 0; });
  const paneTop = (await page.locator(".stage").boundingBox())!.y;
  expect((await page.locator(".stage > :first-child").boundingBox())!.y).toBeGreaterThanOrEqual(paneTop);
});
