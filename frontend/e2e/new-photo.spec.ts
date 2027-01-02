import { expect, test, type Page } from "@playwright/test";
import { readEveryArea } from "./photo-fixture";
import { openPage, photo, virtualCall as call } from "./virtual-fixture";

// A photo of a virtual camera can take seconds.
test.describe.configure({ timeout: 60_000 });

const wrong = {
  id: "wrong",
  label: "Tenths",
  kind: "dial",
  decimal_place: -1,
  x: 400,
  y: 300,
  width: 120,
  height: 120,
  zero_degrees: 0,
  clockwise: true,
};
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const areas = (page: Page) => page.locator(".roi-box");
const zoom = (page: Page) => page.locator(".photo-zoom output");
/** Nothing is running and nothing starts by itself any more. */
async function settled(page: Page) {
  await expect(button(page, "Take new photo")).toBeEnabled({ timeout: 30_000 });
  await page.waitForTimeout(1300);
  await expect(page.locator(".photo-progress")).toHaveCount(0);
}

/** A new meter whose areas are detected in the wrong place. */
async function newMeter(page: Page, rotation?: number) {
  const meter = await call(page, "POST", "/setup", {
    name: "New photo",
    quantity: "water",
    unit: "m³",
    device: {
      board: "virtual-camera",
      snapshot_url: null,
      instrument: "water-dials",
    },
  });
  const seen: string[] = [];
  const photos: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.endsWith("/capture")) photos.push("saved light");
    if (url.pathname.endsWith("/trial-photo"))
      photos.push(url.searchParams.get("fresh") ? "fresh" : "other light");
  });
  await readEveryArea(page);
  await page.route("**/area-suggestions*", (route) => {
    const body = route.request().postDataJSON();
    seen.push(body.trial_id ?? body.capture_id);
    return route.fulfill({
      json: {
        regions: [wrong],
        uncertain_places: [],
        readable: true,
        orientation: rotation === undefined ? undefined : { rotation },
      },
    });
  });
  return { meter, seen, photos };
}
const openSettings = (page: Page, id: string) =>
  openPage(page, `#/meters/${id}/settings/reading-setup`);
async function changeLight(page: Page, key: string) {
  await button(page, "Light and picture").click();
  await page.getByRole("slider", { name: "Flash intensity" }).press(key);
  await expect(page.locator(".reference-summary")).toContainText(
    "Trial photo, not saved yet",
    { timeout: 30_000 },
  );
  await settled(page);
  await button(page, "Reading areas").click();
}

test("discarding suggestions leaves the photo to the person", async ({
  page,
}) => {
  const { meter, seen, photos } = await newMeter(page);
  await openSettings(page, meter.id);
  await expect(areas(page)).toHaveCount(1, { timeout: 30_000 });
  await settled(page);

  // Nobody has worked on the suggestion, so another photo brings another one.
  await button(page, "Take new photo").click();
  await expect.poll(() => seen.length, { timeout: 30_000 }).toBe(2);
  await settled(page);
  expect(new Set(seen).size).toBe(2);

  await button(page, "Discard suggestions").click();
  await expect(areas(page)).toHaveCount(0);
  await button(page, "Take new photo").click();
  await settled(page);
  await changeLight(page, "ArrowLeft");
  await expect(page.locator(".next-step")).toContainText(
    "No reading areas yet.",
  );
  await button(page, "Rotate photo 90° clockwise").click();
  await settled(page);
  await expect(areas(page)).toHaveCount(0);
  await expect(zoom(page)).toHaveText("1.0×");
  expect(seen).toHaveLength(2);

  // The detection starts on request, and with a photo of its own.
  const before = photos.length;
  await button(page, "Detect reading areas automatically").click();
  await expect(areas(page)).toHaveCount(1, { timeout: 30_000 });
  await settled(page);
  expect(photos.slice(before)).toEqual(["fresh"]);
  expect(seen).toHaveLength(3);
});

test("a photo with changed controls is always a new one", async ({ page }) => {
  const { meter, seen, photos } = await newMeter(page, 90);
  await openSettings(page, meter.id);
  await expect(areas(page)).toHaveCount(1, { timeout: 30_000 });
  await settled(page);
  await changeLight(page, "ArrowLeft");
  expect(photos.at(-1)).toBe("other light");
  expect(seen).toHaveLength(1);

  await button(page, "Take new photo").click();
  await expect.poll(() => seen.length, { timeout: 30_000 }).toBe(2);
  await settled(page);
  expect(photos).toContain("fresh");

  // Turning the photo back must not bring the same suggestion again.
  await button(page, "Discard suggestions").click();
  await settled(page);
  await expect(areas(page)).toHaveCount(0);
  expect(seen).toHaveLength(2);
});

test("areas that a person adjusts stay when the photo changes", async ({
  page,
}) => {
  const { meter, seen } = await newMeter(page);
  await openSettings(page, meter.id);
  await expect(areas(page)).toHaveCount(1, { timeout: 30_000 });
  await settled(page);
  await button(page, "Adjust manually").click();
  await button(page, "Take new photo").click();
  await settled(page);
  await expect(areas(page)).toHaveCount(1);
  await expect(button(page, "Show detected values")).toBeVisible();
  await changeLight(page, "ArrowLeft");
  await expect(areas(page)).toHaveCount(1);
  expect(seen).toHaveLength(1);
});

test("a new meter is not set up with an old photo", async ({ page }) => {
  const { meter, seen, photos } = await newMeter(page);
  const old = await photo(page, meter.id);
  await page.route("**/meters/*/captures?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items)
      if (item.id === old)
        item.created_at = new Date(Date.now() - 3 * 3600_000).toISOString();
    await route.fulfill({ response, json: body });
  });
  await openSettings(page, meter.id);
  await expect(areas(page)).toHaveCount(1, { timeout: 30_000 });
  await settled(page);
  expect(photos).toEqual(["saved light"]);
  expect(seen).toHaveLength(1);
  expect(seen).not.toContain(old);
});

test("a photo that never finishes ends with a message", async ({ page }) => {
  const { meter } = await newMeter(page);
  await page.clock.install();
  await openSettings(page, meter.id);
  await settled(page);
  await page.route("**/api/v1/jobs/*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      json: { ...(await response.json()), state: "running" },
    });
  });
  const waiting = page.waitForResponse("**/api/v1/jobs/*");
  await button(page, "Take new photo").click();
  await waiting;
  await expect(button(page, "Take new photo")).toBeDisabled();
  await page.clock.fastForward(170_000);
  await expect(page.locator(".photo-progress")).toBeVisible();
  await page.clock.fastForward(11_000);
  await expect(page.getByText("taking unusually long")).toBeVisible();
  await expect(button(page, "Take new photo")).toBeEnabled();
  await expect(page.locator(".photo-progress")).toHaveCount(0);
});
