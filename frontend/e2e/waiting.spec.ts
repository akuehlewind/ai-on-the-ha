import { expect, test, type Page, type Route } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };

async function open(page: Page, path = "/") {
  await page.goto(path);
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
}

async function makeMeter(page: Page, name: string) {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name,
      quantity: "water",
      device: { name, board: "esp32cam-ai-thinker", snapshot_url: null },
    },
  });
  expect(response.ok()).toBe(true);
  return (await response.json()) as { id: string };
}

/** Holds matching requests until the returned function answers them. */
async function hold(page: Page, url: string, method: string) {
  const held: Route[] = [];
  await page.route(url, async (route) => {
    if (route.request().method() === method) held.push(route);
    else await route.fallback();
  });
  return async (error?: string) => {
    await expect.poll(() => held.length).toBeGreaterThan(0);
    for (const route of held.splice(0))
      await (error
        ? route.fulfill({ status: 500, json: { error: { message: error } } })
        : route.continue());
  };
}

test("deleting a meter shows progress, blocks the dialog and recovers from an error", async ({
  page,
}) => {
  const meter = await makeMeter(page, "Waiting meter");
  await open(page, `/#/meters/${meter.id}`);
  const release = await hold(page, `**/api/v1/meters/${meter.id}`, "DELETE");
  await page.getByRole("button", { name: "Meter actions" }).click();
  await page.getByRole("menuitem", { name: "Delete meter" }).click();
  const dialog = page.getByRole("dialog");
  const confirm = dialog.getByRole("button", { name: "Delete meter" });
  await confirm.click();
  const status = dialog.getByRole("status");
  await expect(status).toHaveText("Deleting…");
  await expect(status.locator("svg")).toHaveCSS("animation-name", "busy-spin");
  for (const button of await dialog.getByRole("button").all())
    await expect(button).toBeDisabled();
  await release("The meter is still in use.");
  await expect(dialog.getByRole("alert")).toContainText("still in use");
  await expect(status).toHaveCount(0);
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await release();
  await expect(dialog).toHaveCount(0);
});

test("saving in place replaces the cancel icon and keeps the text on failure", async ({
  page,
}) => {
  const meter = await makeMeter(page, "Name before");
  await open(page, `/#/meters/${meter.id}`);
  const release = await hold(page, `**/api/v1/meters/${meter.id}`, "PATCH");
  await page.getByRole("button", { name: "Edit meter name" }).click();
  const field = page.getByRole("textbox", { name: "Meter name" });
  const cancel = page.locator(".inline-title-form button");
  const before = await cancel.boundingBox();
  await field.fill("Name after");
  await field.press("Enter");
  await expect(field).toBeDisabled();
  await expect(cancel.locator(".busy-status")).toHaveText("Saving…");
  await expect(cancel).toHaveCSS("opacity", "1");
  const during = await cancel.boundingBox();
  expect(during!.width).toBeCloseTo(before!.width, 0);
  expect(during!.height).toBeCloseTo(before!.height, 0);
  await release("Could not rename.");
  await expect(field).toBeEnabled();
  await expect(field).toHaveValue("Name after");
  await expect(cancel.locator(".busy-status")).toHaveCount(0);
});

test("refreshing data blocks the button until the answers arrive", async ({
  page,
}) => {
  await open(page);
  const refresh = page.getByTitle("Refresh data");
  await expect(refresh).toBeEnabled();
  const release = await hold(page, "**/api/v1/system", "GET");
  await refresh.click();
  await expect(refresh).toBeDisabled();
  await expect(refresh).toContainText("Refreshing data…");
  await release();
  await expect(refresh).toBeEnabled();
});

test("diagnostics cannot be requested twice", async ({ page }) => {
  await open(page, "/#/settings");
  const release = await hold(page, "**/api/v1/diagnostics", "GET");
  const button = page.getByRole("button", { name: "Download diagnostics" });
  await button.click();
  await expect(button).toBeDisabled();
  await expect(page.getByText("Preparing download…")).toBeVisible();
  const download = page.waitForEvent("download");
  await release();
  await download;
  await expect(button).toBeEnabled();
});

test("reduced motion keeps the text and stops the spinner", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await hold(page, "**/api/v1/settings/mqtt", "GET");
  await open(page, "/#/settings");
  const status = page
    .getByRole("status")
    .filter({ hasText: "Loading MQTT settings…" });
  await expect(status).toBeVisible();
  await expect(status.locator("svg")).toHaveCSS("animation-name", "none");
});

test("a request without an answer ends with an error", async ({ page }) => {
  await open(page, "/#/settings");
  const button = page.getByRole("button", { name: "Download diagnostics" });
  await expect(button).toBeEnabled();
  await page.clock.install();
  await hold(page, "**/api/v1/diagnostics", "GET");
  await button.click();
  await expect(button).toBeDisabled();
  await page.clock.fastForward(61_000);
  await expect(page.getByRole("alert")).toContainText("did not answer in time");
  await expect(button).toBeEnabled();
});
