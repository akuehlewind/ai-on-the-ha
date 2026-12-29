import { expect, test, type Page } from "@playwright/test";

async function openWithVersion(page: Page) {
  let version = "1.0.0";
  let loads = 0;
  page.on("load", () => loads++);
  const response = await page.request.get("/api/v1/system", {
    headers: { Authorization: "Bearer test-only-workspace" },
  });
  const system = await response.json();
  await page.route("**/api/v1/system", (route) =>
    route.fulfill({ json: { ...system, version } }),
  );
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.clock.install();
  await page.goto("/#/overview");
  await expect(page.locator(".sidebar-version")).toContainText("1.0.0");
  return { update: () => (version = "1.0.1"), loads: () => loads };
}

test("loads the new interface after an app update", async ({ page }) => {
  const app = await openWithVersion(page);
  await page.clock.runFor(16000);
  expect(app.loads()).toBe(1);
  app.update();
  await page.clock.runFor(16000);
  await expect(page.locator(".sidebar-version")).toContainText("1.0.1");
  expect(app.loads()).toBe(2);
  await page.clock.runFor(32000);
  expect(app.loads()).toBe(2);
});

test("waits with the new interface while a dialog is open", async ({
  page,
}) => {
  const app = await openWithVersion(page);
  await page.getByRole("button", { name: "Add meter" }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  app.update();
  await page.clock.runFor(32000);
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(app.loads()).toBe(1);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.clock.runFor(16000);
  await expect.poll(app.loads).toBe(2);
});

test("an outdated page recovers when it opens a part that no longer exists", async ({
  page,
}) => {
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  let documents = 0;
  let outdated = true;
  // The previous interface asks for a file name that the server does not have.
  await page.route("**/assets/Setup-*.js", (route) =>
    outdated
      ? route.continue({
          url: new URL("/assets/Setup-previous.js", route.request().url()).href,
        })
      : route.continue(),
  );
  page.on("load", () => {
    documents++;
    if (documents > 1) outdated = false;
  });
  await page.goto("/#/overview");
  const add = page.getByRole("button", { name: "Add meter" }).first();
  await add.click();
  await expect.poll(() => documents).toBe(2);
  await add.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(documents).toBe(2);
});

test("continues by itself when the server returns after an update", async ({
  page,
}) => {
  const app = await openWithVersion(page);
  await page.route("**/api/v1/devices", (route) => route.abort());
  await page.clock.runFor(16000);
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  app.update();
  await page.unroute("**/api/v1/devices");
  await page.clock.runFor(6000);
  await expect.poll(app.loads).toBe(2);
  await expect(page.locator(".sidebar-version")).toContainText("1.0.1");
});
