import { expect, test, type Page } from "@playwright/test";

// The first photo takes seconds, because the app looks for the best light and orientation.
test.describe.configure({ timeout: 45_000 });

const headers = { Authorization: "Bearer test-only-workspace" };

async function open(page: Page, hash = "#/overview", language = "en") {
  await page.addInitScript((language) => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", language);
  }, language);
  await page.goto("/" + hash);
}

async function create(page: Page, name: string, instrument = "water-dials") {
  const found = await page.request.get("/api/v1/virtual-instruments", {
    headers,
  });
  const { quantity, unit } = (await found.json()).find(
    ({ id }: { id: string }) => id === instrument,
  );
  const device = { board: "virtual-camera", snapshot_url: null, instrument };
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: { name, quantity, unit, device },
  });
  expect(response.ok()).toBe(true);
  return response.json();
}

const settingsOf = async (page: Page, device: string) =>
  (
    await page.request.get(`/api/v1/devices/${device}/virtual-camera`, {
      headers,
    })
  ).json();
const dialog = (page: Page) =>
  page.getByRole("dialog", { name: "Adjust virtual camera" });
const preview = (page: Page) =>
  dialog(page).getByRole("img", { name: "Photo", exact: true });
const start = (page: Page) =>
  page.getByRole("button", { name: "Looks right, start reading" });
const save = (page: Page) =>
  page.getByRole("button", { name: "Save settings", exact: true });

test("without hardware from the first click to a reading", async ({ page }) => {
  await create(page, "Neighbor");
  await open(page);
  await page.getByRole("button", { name: "Add meter" }).first().click();
  const wizard = page.getByRole("dialog", { name: "Add meter" });
  await wizard.getByLabel("Meter name").fill("Trial water");
  await wizard.getByRole("button", { name: "Continue" }).click();
  await wizard.getByText("Virtual camera for trying out").click();
  await wizard.getByRole("button", { name: "Continue" }).click();
  const choice = wizard.getByRole("radiogroup", {
    name: "What does the camera look at?",
  });
  // Only instruments of the chosen meter type are offered.
  await expect(choice.locator(".choice-card-label")).toHaveText([
    "Water meter with wheels and dials",
    "Water meter with wheels",
  ]);
  await expect(choice.locator("img")).toHaveCount(2);
  await wizard.getByRole("button", { name: "Create meter" }).click();
  await expect(page.locator(".meter-camera-assignment .test-badge")).toHaveText(
    "Test",
  );
  await expect(
    page.getByRole("button", { name: "Connect camera" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Take new photo" }).click();
  await expect(start(page)).toBeEnabled({ timeout: 30_000 });
  // The next step belongs to the camera and stands above the photo.
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(start(page)).toBeInViewport({ ratio: 1 });
  const box = async (part: string) => (await page.locator(part).boundingBox())!;
  const camera = await box(".meter-camera-assignment");
  const step = await box(".next-step");
  expect(Math.abs(step.y - camera.y - camera.height)).toBeLessThan(2);
  expect((await box(".calibration-grid")).y).toBeGreaterThan(
    step.y + step.height,
  );
  // Another value before the first save needs another photo. The old one is outdated.
  const settings = page.url();
  await page.goto("/#/cameras");
  await page
    .locator('[id^="camera-"]', { hasText: "Trial water" })
    .first()
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Adjust virtual camera" }).click();
  await dialog(page)
    .getByRole("textbox", { name: /Shown value/ })
    .fill("02468.123");
  await dialog(page)
    .getByRole("textbox", { name: /Consumption per hour/ })
    .fill("0");
  await dialog(page).getByRole("button", { name: "Save settings" }).click();
  await expect(dialog(page)).toHaveCount(0);
  const photo = page.waitForResponse("**/capture");
  await page.goto(settings);
  await photo;
  await expect(start(page)).toBeEnabled({ timeout: 30_000 });
  await start(page).click();
  await expect(page.getByText(/^Setup complete/)).toBeVisible();
  await expect(page.locator(".page-description .test-badge")).toBeVisible();
  await expect(page.getByText(/2468\.12/).first()).toBeVisible();
  await page.goto("/#/overview");
  const card = page.locator(".usage-card", { hasText: "Trial water" }).first();
  await expect(card.locator(".test-badge")).toHaveText("Test");
});

test("the meter settings are the same as with a real camera", async ({
  page,
}) => {
  const meter = await create(page, "Same controls");
  await open(page, `#/meters/${meter.id}/settings/reading-setup`);
  await expect(start(page)).toBeEnabled({ timeout: 30_000 });
  // On a phone, the next step is visible without scrolling, too.
  const full = page.viewportSize()!;
  await page.setViewportSize({ width: 375, height: 740 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(start(page)).toBeInViewport({ ratio: 1 });
  await start(page).click({ trial: true });
  await page.setViewportSize(full);
  await expect(page.locator(".meter-camera-assignment button")).toHaveCount(0);
  await expect(page.locator(".photo-caption button")).toHaveText([
    "Replace camera",
    "Reset",
  ]);
  await expect(page.getByText("Adjust virtual camera")).toHaveCount(0);
  await page.getByRole("button", { name: "Light and picture" }).click();
  const controls = page.locator(".camera-options");
  await expect(
    controls.getByLabel("Use the flash for each photo"),
  ).toBeChecked();
  for (const name of ["Flash intensity", "Brightness", "Contrast", "Sharpness"])
    await expect(controls.getByRole("slider", { name })).toBeVisible();
  await expect(controls.getByText("Automatic exposure")).toBeVisible();
  const shown = page.locator(".image-stage img").first();
  const before = await shown.getAttribute("src");
  const trial = page.waitForResponse("**/trial-photo?**");
  await controls.getByRole("slider", { name: "Flash intensity" }).focus();
  await page.keyboard.press("PageDown");
  expect((await trial).ok()).toBe(true);
  await expect.poll(() => shown.getAttribute("src")).not.toBe(before);
  await expect(start(page)).toBeEnabled({ timeout: 30_000 });
  await start(page).click();
  await expect(page.getByText(/^Setup complete/)).toBeVisible();
  const stored = await page.request.get(
    `/api/v1/devices/${meter.device_id}/photo-settings`,
    { headers },
  );
  expect((await stored.json()).flash).toBeLessThan(100);
});

test("the picture changes right away and is only saved on request", async ({
  page,
}) => {
  const meter = await create(page, "Slider", "gas-wheels");
  await open(page, "#/cameras");
  const card = page.locator("#camera-" + meter.device_id);
  await expect(card.locator(".test-badge")).toHaveText("Test");
  await expect(card.getByText("Firmware")).toHaveCount(0);
  await card.getByRole("button", { name: "More camera actions" }).click();
  await expect(page.getByRole("menuitem")).toHaveText([
    "Take test photo",
    "Adjust virtual camera",
    "Device details",
    "Delete camera",
  ]);
  await page.getByRole("menuitem", { name: "Adjust virtual camera" }).click();
  const photo = () => preview(page).getAttribute("src");
  await expect(preview(page)).toBeVisible();
  const first = await photo();
  const quality = dialog(page).getByRole("button", { name: /Picture quality/ });
  await quality.click();
  await page.getByRole("option", { name: "Blurred" }).click();
  await expect.poll(photo).not.toBe(first);
  const second = await photo();
  // The single controls only show up when they are wanted.
  const light = dialog(page).getByRole("slider", { name: "Brightness" });
  await expect(light).toHaveCount(0);
  await quality.click();
  await page.getByRole("option", { name: "Adjust it yourself" }).click();
  await expect(dialog(page).getByRole("slider", { name: "Blur" })).toHaveValue(
    "45",
  );
  await light.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(light).toHaveValue("99");
  await expect(quality).toContainText("Adjust it yourself");
  await expect.poll(photo).not.toBe(second);
  expect((await settingsOf(page, meter.device_id)).picture.blur).toBe(0);

  const value = dialog(page).getByRole("textbox", { name: /Shown value/ });
  await value.fill("100000");
  await expect(save(page)).toBeDisabled();
  await expect(dialog(page)).toContainText(
    /Possible values: \W*0\W* to \W*99999\.999/,
  );
  // The photo keeps the last possible value and still follows the picture.
  const third = await photo();
  await light.focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(photo).not.toBe(third);
  await light.focus();
  await page.keyboard.press("ArrowLeft");
  await value.fill("0077.5");
  await dialog(page)
    .getByRole("textbox", { name: /Consumption per hour/ })
    .fill("0");
  await save(page).click();
  await expect(dialog(page)).toHaveCount(0);
  await expect(
    page.getByText("Settings saved. The next photo shows them."),
  ).toBeVisible();
  const saved = await settingsOf(page, meter.device_id);
  expect(saved).toMatchObject({
    value: "77.500",
    per_hour: "0",
    publish: false,
    picture: { blur: 45, light: 99 },
  });
});

test("a failed preview and a failed save can be repeated", async ({ page }) => {
  const meter = await create(page, "Failure", "vacuum");
  await open(page, "#/cameras");
  await page.route("**/virtual-camera/photo", (route) => route.abort());
  await page
    .locator("#camera-" + meter.device_id)
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Adjust virtual camera" }).click();
  const alert = dialog(page).getByRole("alert");
  await expect(alert).toBeVisible();
  await page.unroute("**/virtual-camera/photo");
  await alert.getByRole("button", { name: "Try again" }).click();
  await expect(preview(page)).toBeVisible();
  await expect(alert).toHaveCount(0);

  await page.route("**/virtual-camera", (route) =>
    route.request().method() === "PUT" ? route.abort() : route.continue(),
  );
  const value = dialog(page).getByRole("textbox", { name: /Shown value/ });
  await expect(value).toHaveAttribute("inputmode", "text");
  await value.fill("-0.4");
  await save(page).click();
  await expect(alert).toBeInViewport();
  await value.fill("-0.6");
  await expect(alert).toHaveCount(0);
  await page.unroute("**/virtual-camera");
  await save(page).click();
  await expect(dialog(page)).toHaveCount(0);
  expect((await settingsOf(page, meter.device_id)).value).toBe("-0.600");
});

test("a slow photo of an earlier setting never replaces a later one", async ({
  page,
}) => {
  const meter = await create(page, "Order", "vacuum");
  await open(page, "#/cameras");
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/virtual-camera/photo", async (route) => {
    const slow = route.request().postDataJSON().picture.turn === 180;
    if (slow) await held;
    await route.continue().catch(() => {});
  });
  await page
    .locator("#camera-" + meter.device_id)
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Adjust virtual camera" }).click();
  await expect(preview(page)).toBeVisible();
  const choose = async (name: string) => {
    await dialog(page)
      .getByRole("button", { name: /Picture quality/ })
      .click();
    await page.getByRole("option", { name }).click();
  };
  const slow = page.waitForRequest("**/virtual-camera/photo");
  await choose("Upside down");
  await slow;
  await expect(dialog(page).getByText("Loading photo…")).toBeVisible();
  await choose("Dark");
  await expect(dialog(page).getByText("Loading photo…")).toHaveCount(0);
  const shown = await preview(page).getAttribute("src");
  release();
  await page.waitForTimeout(300);
  expect(await preview(page).getAttribute("src")).toBe(shown);
  // A new camera moves its needle by itself.
  await expect(dialog(page)).toContainText("The needle moves slowly");
  await dialog(page).getByText("Natural course").click();
  await dialog(page).getByText("Send to Home Assistant").click();
  await save(page).click();
  await expect(dialog(page)).toHaveCount(0);
  expect(await settingsOf(page, meter.device_id)).toMatchObject({
    moving: false,
    publish: true,
  });
});

test("a virtual camera can be added first and only fits its meter type", async ({
  page,
}) => {
  await open(page, "#/cameras");
  await page.getByRole("button", { name: "Add camera" }).first().click();
  const form = page.getByRole("dialog", { name: "Add camera" });
  await form.getByLabel("Camera name").fill("Pump room");
  await form.getByLabel("Camera board").selectOption("virtual-camera");
  await expect(form.getByRole("radio")).toHaveCount(13);
  await form.getByText("0 … 16 bar").click();
  await form.getByRole("button", { name: "Add camera" }).click();
  await expect(form).toHaveCount(0);
  await expect(page.getByText("Pump room")).toBeVisible();
  await expect(page.getByText("Prepare USB firmware")).toHaveCount(0);

  await page.goto("/#/overview");
  const wizard = page.getByRole("dialog", { name: "Add meter" });
  const cameras = async (type: string) => {
    await page.getByRole("button", { name: "Add meter" }).first().click();
    await wizard.getByText(type, { exact: true }).click();
    await wizard.getByLabel("Meter name").fill("Pressure");
    await wizard.getByRole("button", { name: "Continue" }).click();
  };
  await create(page, "Any");
  await page.reload();
  await cameras("Gas");
  const added = wizard.getByText("Camera already added");
  if (await added.count()) {
    await added.click();
    await wizard.getByRole("button", { name: "Continue" }).click();
    await expect(
      wizard.getByLabel("Available cameras").locator("option"),
    ).not.toContainText(["Pump room"]);
  }
  await wizard.getByRole("button", { name: "Close dialog" }).click();
  await cameras("Gauge with a needle");
  await added.click();
  await wizard.getByRole("button", { name: "Continue" }).click();
  await wizard
    .getByLabel("Available cameras")
    .selectOption({ label: "Pump room" });
  const created = page.waitForResponse("**/api/v1/meters");
  await wizard.getByRole("button", { name: "Create meter" }).click();
  expect(await (await created).json()).toMatchObject({
    quantity: "gauge",
    unit: "bar",
    test: "silent",
  });
});

test("a test meter only gets another virtual camera of its kind", async ({
  page,
}) => {
  const meter = await create(page, "Replace me");
  await page.request.post("/api/v1/devices", {
    headers,
    data: {
      name: "Wrong kind",
      board: "virtual-camera",
      snapshot_url: null,
      instrument: "pressure-10",
    },
  });
  await open(page, `#/meters/${meter.id}/settings/reading-setup`);
  // Opening the settings takes the first photo, which blocks the other actions.
  await expect(start(page)).toBeEnabled({ timeout: 30_000 });
  await page.getByRole("button", { name: "Replace camera" }).click();
  const form = page.getByRole("dialog", { name: "Replace camera" });
  await expect(form).not.toContainText("Wrong kind");
  const fresh = form.getByText("Register a new camera");
  if (await fresh.count()) await fresh.click();
  await form.getByLabel("Camera name").fill("Second");
  await expect(form.getByLabel("Camera board")).toHaveCount(0);
  await expect(form).toContainText("To use a real camera, add a new meter.");
  await form.getByText("Water meter with wheels", { exact: true }).click();
  await form.getByRole("button", { name: "Replace camera" }).click();
  await expect(form).toHaveCount(0);
  await expect(page.locator(".meter-camera-assignment strong")).toHaveText(
    "Second",
  );
});

for (const [language, action] of [
  ["de", "Virtuelle Kamera einstellen"],
  ["ar", "ضبط الكاميرا الافتراضية"],
])
  test(`the settings fit on a phone in ${language}`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 740 });
    const meter = await create(page, "Phone");
    await open(page, "#/cameras", language);
    await page
      .locator(`#camera-${meter.device_id} [aria-haspopup]`)
      .last()
      .click();
    await page.getByRole("menuitem", { name: action }).click();
    const modal = page.locator(".virtual-camera");
    await expect(modal.locator("img")).toBeVisible();
    await modal.locator(".select-field-trigger").click();
    await page.getByRole("option").last().click();
    const slider = modal.getByRole("slider").last();
    await slider.scrollIntoViewIfNeeded();
    // Going back with the keyboard never hides a control behind the photo.
    await slider.focus();
    for (let step = 0; step < 8; step++) await page.keyboard.press("Shift+Tab");
    const covered = await modal.evaluate((element) => {
      const photo = element.querySelector(".virtual-camera-photo")!;
      return (
        document.activeElement!.getBoundingClientRect().top -
        photo.getBoundingClientRect().bottom
      );
    });
    expect(covered).toBeGreaterThanOrEqual(0);
    await slider.scrollIntoViewIfNeeded();
    // The photo stays in view next to the control that changes it.
    await expect(modal.locator("img")).toBeInViewport({ ratio: 0.95 });
    const spare = await modal.evaluate((element) =>
      Math.max(
        ...[element, element.querySelector(".dialog-content")!].map(
          (entry) => entry.scrollWidth - entry.clientWidth,
        ),
      ),
    );
    expect(spare).toBeLessThanOrEqual(0);
    await expect(page.locator("body")).not.toContainText("Natural course");
  });
