import { expect, test } from "@playwright/test";

/** Layout checks on phones, a tablet and laptops (PO 2026-11-29: "fully usable on mobile", no wasted space on laptops).
 *  Run against a live server:  ASTRIS_URL=http://localhost:8000 npx playwright test */
test.use({ storageState: "e2e/.auth.json" });

const SCREENS = ["", "activity", "rules", "accounts", "bills", "budgets", "goals", "insights", "list", "receipts", "household", "history", "settings"];

for (const screen of SCREENS) {
  test(`#/${screen || "home"} fits the screen`, async ({ page }, info) => {
    await page.goto(`/#/${screen}`);
    await page.locator("main").waitFor();
    await page.waitForLoadState("networkidle");
    // nothing pushes the page sideways
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, "horizontal scroll").toBeLessThanOrEqual(1);
    const vw = page.viewportSize()!.width;
    const main = await page.locator("main").boundingBox();
    expect(main).not.toBeNull();
    if (vw < 900) {
      // phones: the tab bar is at the bottom and visible, content uses the width
      const nav = await page.locator("nav.bottomnav").boundingBox();
      expect(nav!.y + nav!.height).toBeGreaterThan(page.viewportSize()!.height - 2);
      expect(main!.width).toBeGreaterThan(vw - 4);
    } else {
      // laptops: the side menu plus content fill the window, no big empty bands left and right
      const nav = await page.locator("nav.bottomnav").boundingBox();
      const used = (main!.width + nav!.width) / vw;
      expect(used, "share of the width used").toBeGreaterThan(vw > 1600 ? 0.8 : 0.95);
    }
    // buttons and links in the content are big enough to tap on touch screens
    if (info.project.use.hasTouch) {
      const small = await page.evaluate(() => [...document.querySelectorAll("main button, main a.btn, main select")]
        .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 32; })
        .map((el) => (el.textContent || el.getAttribute("aria-label") || el.tagName).trim().slice(0, 40)));
      expect(small, "tap targets under 32px tall").toEqual([]);
    }
  });
}

test("transaction sheet opens and fits", async ({ page }) => {
  await page.goto("/#/activity");
  await page.getByText("Deliveroo").first().click();
  const sheet = page.locator("dialog.sheet[open]");
  await expect(sheet).toBeVisible();
  await expect(sheet.getByText(/At Deliveroo/)).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width + 1);
});

test("settings tabs switch sections", async ({ page }) => {
  await page.goto("/#/settings");
  await page.getByRole("tab", { name: "Data" }).click();
  await expect(page.getByRole("heading", { name: "Your data" })).toBeVisible();
  await page.getByRole("tab", { name: "Security" }).click();
  await expect(page.getByRole("heading", { name: "Two-step sign-in" })).toBeVisible();
});

test("home period picker loads another month", async ({ page }) => {
  await page.goto("/#/");
  await page.getByRole("radio", { name: "Last month" }).click();
  const last = new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1).toLocaleDateString("en-GB", { month: "long" });
  await expect(page.locator("#hero-label")).toContainText(last);
});

test("insights Ask AI explains the month and fits", async ({ page }) => {
  await page.goto("/#/insights");
  const ask = page.getByRole("button", { name: /Ask AI/ });
  await expect(ask).toBeVisible();
  const box = await ask.boundingBox();
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);   // top right, on screen
  await ask.click();
  const sheet = page.locator("dialog.sheet[open]");
  await expect(sheet.locator(".ask-overview")).toContainText("You spent");
  const s = await sheet.boundingBox();
  expect(s!.x + s!.width).toBeLessThanOrEqual(page.viewportSize()!.width + 1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("receipt reading shows a live log", async ({ page }) => {
  await page.goto("/#/receipts");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Scan a receipt" }).click();
  await (await chooser).setFiles({ name: "r.txt", mimeType: "text/plain",
    buffer: Buffer.from("TESCO\nMILK 2L 1.65\nBREAD 0.95\nTOTAL 2.60\n") });
  const log = page.getByRole("list", { name: "What the server is doing" });
  await expect(log).toContainText("Found Tesco, 2 items");
  await expect(page.locator("dialog.sheet[open]")).toBeVisible();
});

test("history shows the AI activity tab", async ({ page }) => {
  await page.goto("/#/history");
  await page.getByRole("tab", { name: "AI activity" }).click();
  await expect(page.getByText(/What your AI assistant was asked/)).toBeVisible();
  await page.getByRole("tab", { name: "Changes" }).click();
});

test("activity filters, select mode and rules screen fit", async ({ page }) => {
  await page.goto("/#/activity");
  await page.getByRole("button", { name: /^Filters/ }).click();
  await page.getByLabel("Money").selectOption("out");
  await expect(page.getByRole("button", { name: "Filters · 1" })).toBeVisible();
  await page.getByRole("button", { name: "Select" }).click();
  await expect(page.getByRole("region", { name: "Change selected transactions" })).toBeVisible();
  await page.getByRole("button", { name: "Select all" }).click();
  await expect(page.getByText(/[1-9]\d* selected/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await page.goto("/#/rules");
  await page.getByRole("button", { name: "New rule" }).click();
  await page.getByLabel("Payee has").fill("deliveroo");
  await page.getByLabel("Set category").selectOption("Eating out");
  await page.getByRole("button", { name: "Preview on past transactions" }).click();
  await expect(page.getByRole("status")).toContainText(/match/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("reconcile sheet opens from accounts", async ({ page }) => {
  await page.goto("/#/accounts");
  await page.getByRole("button", { name: "Reconcile" }).first().click();
  const sheet = page.locator("dialog.sheet[open]");
  await expect(sheet.getByRole("heading", { name: /Reconcile/ })).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width + 1);
});

test("credit card shows what's owed and the add form fits", async ({ page }) => {
  await page.goto("/#/accounts");
  await expect(page.getByRole("progressbar", { name: /credit used/ })).toBeVisible();
  await expect(page.getByText(/used of £2,500/)).toBeVisible();
  await page.getByRole("button", { name: "+ Add account" }).click();
  await page.getByLabel("Type").selectOption("card");
  await expect(page.getByLabel("Credit limit")).toBeVisible();
  await expect(page.getByLabel("Payment due on the")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await page.goto("/#/");
  await expect(page.getByRole("link", { name: "Net worth" })).toBeVisible();
});
