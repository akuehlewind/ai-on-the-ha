import { expect, test, type Page } from "@playwright/test";

// The app inside a Home Assistant page, behind a session that can expire.
const HOME = "/test-home-assistant";
const APP = "/api/hassio_ingress/test-session/";

async function openInHomeAssistant(page: Page, hash = "#/overview") {
  const state = { expired: false, homes: 0, frames: 0, writes: 0 };
  await page.addInitScript(() => localStorage.setItem("meter-language", "en"));
  await page.route(`**${HOME}`, (route) => {
    // Opening Home Assistant starts a new session.
    state.homes++;
    if (state.homes > 1) state.expired = false;
    return route.fulfill({
      contentType: "text/html",
      body: `<iframe src="${APP}${hash}" style="position:fixed;inset:0;width:100%;height:100%;border:0"></iframe>`,
    });
  });
  await page.route(`**${APP}**`, async (route) => {
    const request = route.request();
    if (state.expired)
      return route.fulfill({ status: 401, body: "401: Unauthorized" });
    if (request.isNavigationRequest()) state.frames++;
    if (request.method() !== "GET") state.writes++;
    const response = await route.fetch({
      url: request.url().replace(APP, "/"),
      headers: {
        ...request.headers(),
        authorization: "Bearer test-only-workspace",
      },
    });
    return route.fulfill({ response });
  });
  await page.clock.install();
  await page.goto(HOME);
  const app = page.frameLocator("iframe");
  await expect(app.locator(".app-shell")).toBeVisible();
  return { app, state };
}

// Requests can still be under way when a test ends.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

const becomeVisible = (page: Page) =>
  page
    .frames()[1]
    .evaluate(() => document.dispatchEvent(new Event("visibilitychange")));

test("updates by itself once Home Assistant renews the session", async ({
  page,
}) => {
  const { app, state } = await openInHomeAssistant(page);
  state.expired = true;
  await becomeVisible(page);
  const notice = app.getByText("Reconnecting to Home Assistant…");
  await expect(notice).toHaveCount(1);
  await expect(app.getByText("Local key")).toHaveCount(0);
  await expect(app.locator(".app-shell")).toBeVisible();
  state.expired = false;
  await page.clock.runFor(3000);
  await expect(notice).toHaveCount(0);
  expect(state.homes).toBe(1);
  expect(state.frames).toBe(1);
});

test("reloads Home Assistant once if the session is not renewed", async ({
  page,
}) => {
  const { app, state } = await openInHomeAssistant(page);
  state.expired = true;
  await becomeVisible(page);
  await expect(app.getByText("Reconnecting to Home Assistant…")).toHaveCount(1);
  // One step at a time, because every check waits for an answer.
  await expect
    .poll(async () => {
      if (state.homes === 1) await page.clock.runFor(2000);
      return state.homes;
    })
    .toBe(2);
  await expect(app.locator(".app-shell")).toBeVisible();

  state.expired = true;
  await becomeVisible(page);
  const reload = app.getByRole("button", { name: "Reload page" });
  await expect
    .poll(async () => {
      await page.clock.runFor(2000);
      return reload.count();
    })
    .toBe(1);
  await expect(app.getByRole("alert")).toContainText("has expired");
  await expect(app.getByText("Local key")).toHaveCount(0);
  await page.clock.runFor(60000);
  expect(state.homes).toBe(2);
  await reload.click();
  await expect.poll(() => state.homes).toBe(3);
  await expect(app.locator(".app-shell")).toBeVisible();
});

async function changeSchedule(page: Page) {
  const opened = await openInHomeAssistant(page, "#/settings");
  const time = opened.app.getByLabel("Daily at");
  await expect(time).not.toHaveValue("");
  const value = (await time.inputValue()) === "05:17" ? "05:18" : "05:17";
  await time.fill(value);
  opened.state.expired = true;
  const save = opened.app.getByRole("button", { name: "Save schedule" });
  await save.click();
  await expect(
    opened.app.getByText("Reconnecting to Home Assistant…"),
  ).toHaveCount(1);
  return { ...opened, time, value, save };
}

test("sends a change once after the session is back", async ({ page }) => {
  const { state, time, value, save } = await changeSchedule(page);
  await expect(save).toBeDisabled();
  expect(state.writes).toBe(0);
  state.expired = false;
  await page.clock.runFor(3000);
  await expect(time).toBeEnabled();
  await expect(time).toHaveValue(value);
  expect(state.writes).toBe(1);
});

test("never reloads by itself over unsaved changes", async ({ page }) => {
  const { app, state, time, value, save } = await changeSchedule(page);
  const reload = app.getByRole("button", { name: "Reload page" });
  await expect
    .poll(async () => {
      await page.clock.runFor(2000);
      return reload.count();
    })
    .toBe(1);
  await expect(app.getByText("Unsaved changes will be lost.")).toBeVisible();
  expect(state.homes).toBe(1);
  await expect(time).toHaveValue(value);
  state.expired = false;
  await page.clock.runFor(10000);
  await expect(reload).toHaveCount(0);
  await expect(time).toHaveValue(value);
  await save.click();
  await expect.poll(() => state.writes).toBe(1);
  expect(state.homes).toBe(1);
});

test("offers the reload above an open dialog", async ({ page }) => {
  const { app, state } = await openInHomeAssistant(page);
  await app.getByRole("button", { name: "Add meter" }).first().click();
  await expect(app.getByRole("dialog")).toBeVisible();
  state.expired = true;
  await becomeVisible(page);
  const reload = app.getByRole("button", { name: "Reload page" });
  await expect
    .poll(async () => {
      await page.clock.runFor(2000);
      return reload.count();
    })
    .toBe(1);
  await expect(app.getByRole("dialog")).toBeVisible();
  expect(state.homes).toBe(1);
  await reload.click();
  await expect.poll(() => state.homes).toBe(2);
});
