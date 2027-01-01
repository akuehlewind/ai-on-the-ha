import { expect, test, type Page } from "@playwright/test";
import { readEveryArea } from "./photo-fixture";

const headers = { Authorization: "Bearer test-only-workspace" };
const area = {
  id: "ones",
  label: "Ones",
  kind: "digit",
  decimal_place: 0,
  x: 300,
  y: 220,
  width: 24,
  height: 32,
  zero_degrees: 0,
  clockwise: true,
};

async function takePhoto(page: Page, path: string, color: string) {
  const jpeg = await page.evaluate((color) => {
    const canvas = document.createElement("canvas");
    canvas.width = 640;
    canvas.height = 480;
    const context = canvas.getContext("2d")!;
    context.fillStyle = color;
    context.fillRect(0, 0, 640, 480);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  }, color);
  const response = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: Buffer.from(jpeg, "base64"),
  });
  expect(response.ok()).toBe(true);
  return (await response.json()).id as string;
}

async function record(page: Page, path: string, value: string) {
  const response = await page.request.post(`${path}/baseline-events`, {
    headers,
    data: { value, reason: "Test reading" },
  });
  expect(response.ok()).toBe(true);
}

async function makeMeter(page: Page, name: string) {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name,
      quantity: "water",
      device: {
        name: `${name} camera`,
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  const { id } = (await response.json()) as { id: string };
  const path = `/api/v1/meters/${id}`;
  const photo = await takePhoto(page, path, "gray");
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: photo,
      regions: [area],
    },
  });
  expect(saved.ok()).toBe(true);
  await record(page, path, "1");
  await record(page, path, "2");
  await page.route("**/outline", (route) =>
    route.fulfill({ json: { outline: null } }),
  );
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  return { id, path };
}

/** Answers slowly, so that every state in between is long enough to notice. */
const slowDown = (page: Page, url: RegExp) =>
  page.route(url, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    await route.fallback();
  });

/** Notes every moment in which one of the elements is missing or present. */
async function watch(page: Page, always: string[], never: string[]) {
  await page.evaluate(
    ([always, never]) => {
      const seen = new Set<string>();
      const check = () => {
        for (const selector of always)
          if (!document.querySelector(selector)) seen.add(`no ${selector}`);
        for (const selector of never)
          if (document.querySelector(selector)) seen.add(selector);
      };
      new MutationObserver(check).observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
      });
      Object.assign(window, { interruptions: () => [...seen] });
    },
    [always, never],
  );
  return () =>
    page.evaluate(() =>
      (window as unknown as { interruptions: () => string[] }).interruptions(),
    );
}

test("a new reading replaces only the changed values on the meter page", async ({
  page,
}) => {
  await page.goto("/");
  const { id, path } = await makeMeter(page, "Live meter");
  await page.goto(`/#/meters/${id}`);
  await page.reload();
  const rows = page.locator(".reading-history-row");
  const photo = page.locator(".reading-photo");
  await expect(rows).toHaveCount(2);
  await expect(page.locator(".bars i")).not.toHaveCount(0);
  await expect(photo.locator("rect")).toHaveCount(1);
  const oldRow = await rows.first().elementHandle();
  const oldPhoto = await photo.locator("img").getAttribute("src");

  await slowDown(page, /\/(usage|baseline-history|image|profile)(\?|$)/);
  const interruptions = await watch(
    page,
    [".bars i", ".reading-history-row", ".reading-photo img"],
    [".dashboard-grid .busy-status", ".usage-placeholder", ".logbook > p"],
  );
  await takePhoto(page, path, "white");
  await record(page, path, "5");
  await page.getByTitle("Refresh data").click();

  await expect(page.locator(".current-reading > strong")).toHaveText("5 m³");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("5 m³");
  await expect(page.locator(".usage-amount")).toContainText("4");
  await expect
    .poll(() => photo.locator("img").last().getAttribute("src"))
    .not.toBe(oldPhoto);
  await expect(photo).toHaveCount(1);
  await expect(photo.locator("rect")).toHaveCount(1);
  await expect(photo).toHaveCSS("opacity", "1");
  expect(await interruptions()).toEqual([]);
  expect(await oldRow!.evaluate((row) => row.isConnected)).toBe(true);
});

test("values stay visible when loading newer ones fails, and follow later", async ({
  page,
}) => {
  await page.goto("/");
  const { id, path } = await makeMeter(page, "Retrying meter");
  await page.goto(`/#/meters/${id}`);
  await page.reload();
  const rows = page.locator(".reading-history-row");
  await expect(rows).toHaveCount(2);
  await expect(page.locator(".bars i")).not.toHaveCount(0);
  await page.clock.install();
  const failing = /\/(usage|baseline-history|image)(\?|$)/;
  let failed = 0;
  await page.route(failing, (route) => {
    failed++;
    return route.fulfill({ status: 500, json: {} });
  });
  await takePhoto(page, path, "white");
  await record(page, path, "5");
  await page.getByTitle("Refresh data").click();
  await expect(page.locator(".current-reading > strong")).toHaveText("5 m³");
  await expect.poll(() => failed).toBeGreaterThanOrEqual(3);
  await expect(rows).toHaveCount(2);
  await expect(page.locator(".usage-placeholder")).toHaveCount(0);
  await expect(page.locator(".reading-photo img")).toBeVisible();
  await page.unroute(failing);
  await page.clock.fastForward(16_000);
  await expect(rows).toHaveCount(3);
  await expect(page.locator(".usage-amount")).toContainText("4");
});

test("a new reading does not interrupt editing an older one", async ({
  page,
}) => {
  await page.goto("/");
  const { id, path } = await makeMeter(page, "Edited meter");
  await page.goto(`/#/meters/${id}`);
  await page.reload();
  const rows = page.locator(".reading-history-row");
  await page.getByRole("button", { name: "Edit reading 2 m³" }).click();
  const field = page.getByRole("textbox", { name: "Reading value" });
  await field.fill("3");
  await record(page, path, "5");
  await page.getByTitle("Refresh data").evaluate((b: HTMLElement) => b.click());
  await expect(page.locator(".current-reading > strong")).toHaveText("5 m³");
  await expect(field).toHaveValue("3");
  await expect(rows).toHaveCount(2);
  await field.press("Enter");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(1)).toContainText("3 m³");
});

test("a new photo replaces the previous one on the camera page", async ({
  page,
}) => {
  await page.goto("/");
  const { path } = await makeMeter(page, "Preview meter");
  await page.goto("/#/cameras");
  await page.reload();
  const card = page.locator(".device-row", { hasText: "Preview meter camera" });
  const photo = card.locator(".camera-list-preview img");
  await expect(photo).toBeVisible();
  const before = await photo.getAttribute("src");
  await slowDown(page, /\/thumbnail/);
  // Photos of other cameras may still be loading.
  const interruptions = await watch(
    page,
    [],
    [`#${await card.getAttribute("id")} .camera-photo-open .device-icon`],
  );
  await takePhoto(page, path, "white");
  await page.getByTitle("Refresh data").click();
  await expect.poll(() => photo.getAttribute("src")).not.toBe(before);
  expect(await interruptions()).toEqual([]);
});

test("a new photo replaces the previous one in the meter settings", async ({
  page,
}) => {
  await page.goto("/");
  const { id, path } = await makeMeter(page, "Settings meter");
  await readEveryArea(page);
  await page.goto(`/#/meters/${id}/settings/reading-setup`);
  await page.reload();
  const photo = page.locator(".image-stage img");
  await expect(photo).toBeVisible();
  const before = await photo.getAttribute("src");
  await slowDown(page, /\/image(\?|$)/);
  const interruptions = await watch(
    page,
    [".image-stage img"],
    [".photo-progress"],
  );
  const latest = await takePhoto(page, path, "white");
  await page.getByTitle("Refresh data").click();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    latest,
    { timeout: 20_000 },
  );
  await expect.poll(() => photo.getAttribute("src")).not.toBe(before);
  expect(await interruptions()).toEqual([]);
});

test("the note of a corrected reading appears below it in the list", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto("/");
  const { id } = await makeMeter(page, "Noted meter");
  await page.goto(`/#/meters/${id}`);
  await page.reload();
  const rows = page.locator(".reading-history-row");
  await expect(rows).toHaveCount(2);

  const correct = async (value: string, note: string) => {
    await page.getByRole("button", { name: "Correct current reading" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Confirmed meter value").fill(value);
    await dialog.getByLabel("Note (optional)").fill(note);
    await dialog.getByRole("button", { name: "Save reading" }).click();
    await expect(dialog).toHaveCount(0);
  };
  const note = `Display was dirty <b>\n${"long".repeat(30)}`;
  await correct("7", note);
  await correct("8", "");

  await expect(rows).toHaveCount(4);
  await expect(rows.first().locator(".reading-history-note")).toHaveCount(0);
  const shown = rows.nth(1).locator(".reading-history-note");
  await expect(shown).toHaveText(note, { useInnerText: true });
  const value = rows.nth(1).getByRole("button", { name: "Edit reading 7 m³" });
  const [noteBox, valueBox, rowBox] = await Promise.all(
    [shown, value, rows.nth(1)].map(
      async (part) => (await part.boundingBox())!,
    ),
  );
  expect(noteBox.y).toBeGreaterThanOrEqual(valueBox.y + valueBox.height);
  expect(noteBox.x).toBeCloseTo(rowBox.x, 0);
  // The column of the values stays free.
  expect(noteBox.x + noteBox.width).toBeLessThan(valueBox.x);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await value.click();
  await expect(page.getByLabel("Reading value")).toBeVisible();
  const whileEditing = (await shown.boundingBox())!;
  expect(whileEditing.width).toBe(noteBox.width);
  expect(whileEditing.height).toBe(noteBox.height);
});
