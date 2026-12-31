import { expect, test, type Page } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };
const upright = "The camera was turned. The app shows the photo upright.";
const realigned =
  "The camera has moved. The photo and the frames were realigned. Check them and save.";
async function call(page: Page, method: string, path: string, data?: unknown) {
  const response = await page.request.fetch("/api/v1" + path, {
    method,
    headers,
    data,
  });
  expect(response.ok(), path + (await response.text())).toBe(true);
  return response.status() === 204 ? undefined : response.json();
}

async function photo(page: Page, meter: string) {
  const job = await call(page, "POST", `/meters/${meter}/capture`, {});
  let state = job;
  await expect
    .poll(async () => {
      state = await call(page, "GET", `/jobs/${job.id}`);
      return state.state;
    })
    .toBe("succeeded");
  return state.capture_id as string;
}

async function turnCamera(page: Page, device: string, turn: number) {
  await call(page, "PUT", `/devices/${device}/virtual-camera`, {
    per_hour: "0",
    moving: false,
    picture: { turn },
  });
}

/** A meter with saved areas. Every photo of it can be turned afterwards. */
async function prepare(page: Page, instrument: string, automatic: boolean) {
  const meter = await call(page, "POST", "/setup", {
    name: "Turned",
    quantity: "water",
    unit: "m³",
    device: { board: "virtual-camera", snapshot_url: null, instrument },
  });
  const reference = await photo(page, meter.id);
  const { regions } = await call(
    page,
    "POST",
    `/meters/${meter.id}/area-suggestions`,
    { capture_id: reference, rotation: 0 },
  );
  await call(page, "POST", `/meters/${meter.id}/profiles`, {
    expected_revision: 0,
    reference_capture_id: reference,
    regions,
    auto_register: automatic,
    confirmed_initial_reading: "1234",
  });
  return { ...meter, regions, reference };
}

async function open(page: Page, hash: string) {
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/" + hash);
}

const save = (page: Page) =>
  page.getByRole("button", { name: "Save settings", exact: true });
const status = (page: Page) => page.locator(".next-step .digit-status");
/** Whether the digits stand in the upper half, as in the reference photo. */
async function expectUpright(page: Page, digits: string, stage: string) {
  await expect(async () => {
    const frame = (await page.locator(stage).first().boundingBox())!;
    const digit = (await page.locator(digits).first().boundingBox())!;
    expect(digit.y + digit.height / 2).toBeLessThan(frame.y + frame.height / 2);
  }).toPass();
}
/** The app sees all photos as if they were taken some time ago. */
async function age(page: Page, seconds: number) {
  await page.route("**/meters/*/captures?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items)
      item.created_at = new Date(
        Date.parse(item.created_at) - seconds * 1000,
      ).toISOString();
    await route.fulfill({ response, json: body });
  });
}
function countPhotos(page: Page) {
  const photos: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/capture")) photos.push(request.url());
  });
  return photos;
}

test("a turned camera needs no action with detected areas", async ({
  page,
}) => {
  const meter = await prepare(page, "water-dials", true);
  const photos = countPhotos(page);
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await open(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText(upright, { timeout: 20_000 });
  await expect(status(page)).toContainText("Preview · 1");
  await expect(status(page)).toHaveClass(/ready/);
  await expect(save(page)).toBeDisabled();
  await expectUpright(page, ".roi-box", ".image-stage");
  // The photo was only seconds old.
  expect(photos).toHaveLength(0);
  // The next photo of the turned camera stays upright, and so does the meter page.
  await page.getByRole("button", { name: "Take new photo" }).click();
  await expect(status(page)).toContainText(upright, { timeout: 20_000 });
  await expect(save(page)).toBeDisabled();
  await page.goto(`/#/meters/${meter.id}`);
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await expectUpright(page, ".reading-photo-areas rect", ".reading-photo");
  // Turned back, everything is as before.
  await turnCamera(page, meter.device_id, 0);
  await photo(page, meter.id);
  await page.goto(`/#/meters/${meter.id}/settings`);
  await expect(status(page)).toHaveText(/^Preview · 1[\d.,]+ m³$/, {
    timeout: 20_000,
  });
  await expect(save(page)).toBeDisabled();
});

test("a saved zoom follows the turned camera", async ({ page }) => {
  const meter = await prepare(page, "water-dials", true);
  await call(page, "PUT", `/meters/${meter.id}/photo-view`, {
    photo_view: { zoom: 3, x: 0, y: -90 },
  });
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await open(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText(upright, { timeout: 20_000 });
  await expect(save(page)).toBeDisabled();
  const inside = async (area: string, stage: string) => {
    const frame = (await page.locator(stage).first().boundingBox())!;
    const digit = (await page.locator(area).nth(2).boundingBox())!;
    expect(digit.y).toBeGreaterThan(frame.y);
    expect(digit.y + digit.height).toBeLessThan(frame.y + frame.height);
  };
  await inside(".roi-box", ".image-stage");
  // A zoom that is changed now also fits the photos of the camera as it was before.
  await page.getByRole("slider", { name: "Zoom" }).press("ArrowRight");
  await save(page).click();
  await expect(save(page)).toBeDisabled();
  const { items } = await call(page, "GET", "/meters");
  const saved = items.find(({ id }: { id: string }) => id === meter.id);
  expect(saved.photo_view.zoom).toBeGreaterThan(3);
  expect(Math.abs(saved.photo_view.y + 90)).toBeLessThan(6);
  await page.goto(`/#/meters/${meter.id}`);
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await inside(".reading-photo-areas rect", ".reading-photo");
});

test("areas placed by hand are offered for saving", async ({ page }) => {
  const meter = await prepare(page, "water-wheels", false);
  await turnCamera(page, meter.device_id, 90);
  const taken = await photo(page, meter.id);
  const read = () =>
    call(page, "POST", `/meters/${meter.id}/preview`, { capture_id: taken });
  expect((await read()).candidate_value).toBeNull();
  await open(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText(realigned, { timeout: 20_000 });
  await expect(status(page)).toContainText("Preview · 1");
  await expect(save(page)).toBeEnabled();
  await expectUpright(page, ".roi-box", ".image-stage");
  await save(page).click();
  await expect(status(page)).toHaveText(/^Preview · 1[\d.,]+ m³$/, {
    timeout: 20_000,
  });
  await expect(save(page)).toBeDisabled();
  expect((await read()).candidate_value).toMatch(/^1\d+\.\d+$/);
  const profile = await call(page, "GET", `/meters/${meter.id}/profile`);
  expect(profile.reference_capture_id).toBe(taken);
  expect(profile.regions).toHaveLength(meter.regions.length);
});

test("opening the settings replaces an old photo once", async ({ page }) => {
  const meter = await prepare(page, "water-dials", true);
  await age(page, 120);
  const photos = countPhotos(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/capture", async (route) => {
    await held;
    await route.continue();
  });
  await open(page, `#/meters/${meter.id}/settings`);
  await expect.poll(() => photos.length, { timeout: 15_000 }).toBe(1);
  // The previous photo stays visible, and nothing can be saved meanwhile.
  await expect(page.locator(".next-step")).toContainText("Taking photo…");
  await expect(page.locator(".image-stage img")).toBeVisible();
  await expect(save(page)).toBeDisabled();
  const before = (
    await call(page, "GET", `/meters/${meter.id}/baseline-events`)
  ).items.length;
  release();
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  await expect(page.locator("[data-capture-id]")).not.toHaveAttribute(
    "data-capture-id",
    meter.reference,
  );
  // The photo is only for checking and does not become a reading.
  const after = await call(page, "GET", `/meters/${meter.id}/baseline-events`);
  expect(after.items).toHaveLength(before);
  await page.waitForTimeout(1500);
  expect(photos).toHaveLength(1);
});

test("a camera that does not answer leaves the old photo", async ({ page }) => {
  const meter = await prepare(page, "water-dials", true);
  await age(page, 120);
  await page.route("**/capture", (route) =>
    route.fulfill({
      status: 409,
      json: { error: { code: "busy", message: "Camera did not answer." } },
    }),
  );
  const photos = countPhotos(page);
  await open(page, `#/meters/${meter.id}/settings`);
  await expect(page.getByText("Camera did not answer.")).toBeVisible({
    timeout: 15_000,
  });
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  await expect(page.locator("[data-capture-id]")).toHaveAttribute(
    "data-capture-id",
    meter.reference,
  );
  await page.waitForTimeout(1000);
  expect(photos).toHaveLength(1);
});
