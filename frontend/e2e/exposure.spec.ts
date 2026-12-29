import { expect, test, type Page } from "@playwright/test";
import { readEveryArea } from "./photo-fixture";

const headers = { Authorization: "Bearer test-only-workspace" };

const picture = async (page: Page, color: string) =>
  Buffer.from(
    await page.evaluate((color) => {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 100;
      const context = canvas.getContext("2d")!;
      context.fillStyle = color;
      context.fillRect(0, 0, 160, 100);
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }, color),
    "base64",
  );

/** Light settings can only be checked on a meter with a photo and an area. */
async function saveArea(page: Page, meterId: string) {
  const path = `/api/v1/meters/${meterId}`;
  const photo = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: await picture(page, "gray"),
  });
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: (await photo.json()).id,
      regions: [
        {
          id: "ones",
          label: "Ones",
          kind: "digit",
          decimal_place: 0,
          x: 60,
          y: 30,
          width: 20,
          height: 24,
          zero_degrees: 0,
          clockwise: true,
        },
      ],
    },
  });
  expect(saved.ok()).toBe(true);
  const reading = await page.request.post(`${path}/baseline-events`, {
    headers,
    data: { value: "1", reason: "Fixture" },
  });
  expect(reading.ok()).toBe(true);
}

test("adjust exposure without entering sensor codes", async ({ page }) => {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Exposure meter",
        quantity: "water",
        device: {
          name: "Exposure camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
        },
      },
    })
  ).json();
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const json = await response.json();
    Object.assign(
      json.items.find((d: { id: string }) => d.id === meter.device_id),
      { native_host: "192.168.10.2", autonomous_capture: true, dimmable: true },
    );
    await route.fulfill({ response, json });
  });
  let cameraState = "offline";
  await page.route("**/devices/reachability", (route) =>
    route.fulfill({ json: { [meter.device_id]: cameraState } }),
  );
  const settings = {
    flash: 80,
    brightness: 100,
    contrast: 100,
    sharpness: 100,
    exposure_mode: "auto",
    exposure_value: 400,
    sensor_gain: -1,
    exposure_compensation: 1,
    light_settle_ms: 750,
  };
  let savedSettings = settings;
  let tried = settings;
  await readEveryArea(page);
  await saveArea(page, meter.id);
  const bright = await picture(page, "white");
  await page.route("**/trial-photo*", (route) => {
    tried = route.request().postDataJSON();
    return route.fulfill({ contentType: "image/jpeg", body: bright });
  });
  await page.route("**/photo-settings", (route) => {
    if (route.request().method() === "PUT") savedSettings = tried;
    return route.fulfill({ json: savedSettings });
  });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page
    .locator(".usage-card")
    .filter({ hasText: "Exposure meter" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await page.getByRole("button", { name: "Meter settings" }).click();
  await page.getByRole("button", { name: "Light and picture" }).click();
  await expect(
    page.getByRole("button", { name: "Take new photo" }),
  ).toBeVisible();
  const takePhoto = page.getByRole("button", { name: "Take new photo" });
  await expect(takePhoto).toBeDisabled();
  cameraState = "online";
  await page.getByTitle("Refresh data").click();
  await expect(takePhoto).toBeEnabled();
  const auto = page.getByRole("switch", { name: "Automatic exposure" });
  const slider = page.getByRole("slider", { name: "Photo exposure" });
  await expect(auto).toBeVisible();
  await expect(slider).toBeHidden();
  await expect(
    page.getByRole("button", { name: "Reset controls" }),
  ).toHaveClass("button secondary");
  await expect(auto).toBeChecked();
  await expect(page.getByText("Darker", { exact: true })).toBeHidden();
  await expect(page.getByText("Brighter", { exact: true })).toBeHidden();
  await expect(page.getByText("Wait before taking photo")).toBeHidden();
  await auto.focus();
  await auto.press("Space");
  await expect(slider).toBeVisible();
  await expect(slider).toHaveValue("400");
  await expect(
    page.getByRole("button", { name: "Take new photo" }),
  ).toBeVisible();
  await auto.focus();
  await auto.press("Space");
  await expect(slider).toBeHidden();
  await expect(
    page.getByRole("button", { name: "Take new photo" }),
  ).toBeVisible();
  await auto.focus();
  await auto.press("Space");
  await slider.press("ArrowRight");
  const advanced = page.locator(".exposure-advanced");
  const disclosure = advanced.locator("summary");
  const advancedBox = (await advanced.boundingBox())!;
  const disclosureBox = (await disclosure.boundingBox())!;
  expect(advancedBox.x + advancedBox.width).toBeCloseTo(
    disclosureBox.x + disclosureBox.width,
    0,
  );
  await disclosure.focus();
  await disclosure.press("Enter");
  await expect(advanced).toHaveAttribute("open", "");
  const gain = page.getByRole("switch", { name: "Automatic sensor gain" });
  await expect(gain).toBeChecked();
  await gain.focus();
  await gain.press("Space");
  const save = page.waitForRequest(
    (req) => req.method() === "PUT" && req.url().endsWith("/photo-settings"),
  );
  const saveSettings = page.getByRole("button", {
    name: "Save settings",
    exact: true,
  });
  await saveSettings.click();
  // The server saves the light of the checked photo.
  expect((await save).postDataJSON().trial_id).toBeTruthy();
  expect(savedSettings).toEqual({
    ...settings,
    exposure_mode: "manual",
    exposure_value: 401,
    sensor_gain: 0,
  });
  await expect(saveSettings).toBeDisabled();
  await page.reload();
  await page.getByRole("button", { name: "Light and picture" }).click();
  await expect(auto).not.toBeChecked();
  await expect(slider).toHaveValue("401");
  await expect(saveSettings).toBeDisabled();
});

test("shows the effect of light settings before they are saved", async ({
  page,
}) => {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Trial meter",
        quantity: "water",
        device: {
          name: "Trial camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
        },
      },
    })
  ).json();
  const bright = await picture(page, "white");
  await saveArea(page, meter.id);
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    for (const device of json.items)
      if (device.id === meter.device_id)
        Object.assign(device, { native_host: "192.168.10.2", dimmable: true });
    await route.fulfill({ response, json });
  });
  await page.route("**/devices/reachability", (route) =>
    route.fulfill({ json: { [meter.device_id]: "online" } }),
  );
  let detections = 0;
  await page.route("**/area-suggestions*", (route) => {
    detections++;
    return route.fulfill({ json: { regions: [], uncertain_places: [] } });
  });
  await readEveryArea(page);
  const trials: { flash: number }[] = [];
  let saved = {
    flash: 50,
    brightness: 100,
    contrast: 100,
    sharpness: 100,
    exposure_mode: "auto",
    exposure_value: 300,
    exposure_compensation: 0,
    sensor_gain: -1,
    light_settle_ms: 750,
  };
  let writes = 0;
  await page.route("**/photo-settings", (route) => {
    if (route.request().method() === "PUT") {
      writes++;
      saved = { ...saved, flash: trials.at(-1)!.flash };
    }
    return route.fulfill({ json: saved });
  });
  let captures = 0;
  await page.route("**/capture", (route) => {
    captures++;
    return route.fulfill({
      json: { id: "real", meter_id: meter.id, state: "queued" },
    });
  });
  await page.route("**/jobs/real", (route) =>
    route.fulfill({
      json: {
        id: "real",
        meter_id: meter.id,
        state: "failed",
        error_code: "photo_timeout",
      },
    }),
  );
  let answer = (_: boolean) => {};
  await page.route("**/trial-photo*", async (route) => {
    trials.push(route.request().postDataJSON());
    const success = await new Promise<boolean>((resolve) => {
      answer = resolve;
    });
    await route.fulfill(
      success
        ? { contentType: "image/jpeg", body: bright }
        : { status: 502, json: { error: { code: "photo_timeout" } } },
    );
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto(`/#/meters/${meter.id}/settings`);
  await page
    .getByRole("button", { name: "Light and picture", exact: true })
    .click();
  const slider = page.getByRole("slider", { name: "Light intensity" });
  const progress = page.locator(".photo-progress");
  const save = page.getByRole("button", { name: "Save settings", exact: true });
  const take = page.getByRole("button", { name: "Take new photo" });
  const summary = page.locator(".reference-summary");
  const status = page.locator(".calibration-footer");
  const value = page.locator(".light-review .area-suggestion-value");
  await expect(value).toHaveText("1 m³");
  await expect(slider).toBeEnabled();
  await expect(take).toBeEnabled();

  // Quick changes give one photo, and nothing can interfere with it.
  for (let step = 0; step < 5; step++) await slider.press("ArrowRight");
  await expect(progress).toHaveText("Taking photo…");
  await expect(save).toBeDisabled();
  await expect(take).toBeDisabled();
  await expect(slider).toBeDisabled();
  expect(trials.map((trial) => trial.flash)).toEqual([55]);
  answer(true);
  await expect(progress).toHaveCount(0);
  await expect(summary).toContainText("Trial photo, not saved yet");
  await expect(slider).toBeFocused();
  await expect(value).toHaveText("1 m³");
  await expect(save).toBeEnabled();
  expect(writes).toBe(0);
  expect(captures).toBe(0);

  // Without a photo in this light nobody knows whether the meter is readable.
  await slider.press("ArrowRight");
  await expect(progress).toBeVisible();
  answer(false);
  await expect(page.locator(".alert.danger")).toContainText(
    "The trial photo failed.",
  );
  await expect(summary).toContainText("Trial photo, not saved yet");
  await expect(slider).toHaveValue("56");
  await expect(save).toBeDisabled();
  await expect(status).toContainText("There is no photo in this light yet.");

  // Another try uses the same unsaved settings.
  await take.click();
  await expect.poll(() => trials.length).toBe(3);
  answer(true);
  await expect(progress).toHaveCount(0);
  await expect(save).toBeEnabled();

  // Going back to the saved light shows the saved photo.
  for (let step = 0; step < 6; step++) await slider.press("ArrowLeft");
  await expect(summary).not.toContainText("Trial photo");
  await expect(save).toBeDisabled();
  expect(trials).toHaveLength(3);

  // Saving continues with a real photo.
  await slider.press("ArrowRight");
  await expect.poll(() => trials.length).toBe(4);
  answer(true);
  await save.click();
  await expect.poll(() => captures).toBe(1);
  expect(saved.flash).toBe(51);
  expect(writes).toBe(1);
  expect(detections).toBe(0);
});

test("locks saving while the light hides the meter", async ({ page }) => {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Dark meter",
        quantity: "water",
        device: {
          name: "Dark camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
        },
      },
    })
  ).json();
  await saveArea(page, meter.id);
  const dark = await picture(page, "black");
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    for (const device of json.items)
      if (device.id === meter.device_id)
        Object.assign(device, { native_host: "192.168.10.2", dimmable: true });
    await route.fulfill({ response, json });
  });
  await page.route("**/devices/reachability", (route) =>
    route.fulfill({ json: { [meter.device_id]: "online" } }),
  );
  await page.route("**/photo-settings", (route) =>
    route.fulfill({
      json: {
        flash: 50,
        brightness: 100,
        contrast: 100,
        sharpness: 100,
        exposure_mode: "auto",
        exposure_value: 300,
        exposure_compensation: 0,
        sensor_gain: -1,
        light_settle_ms: 750,
      },
    }),
  );
  await page.route("**/trial-photo*", (route) =>
    route.fulfill({ contentType: "image/jpeg", body: dark }),
  );
  await page.route("**/area-suggestions*", (route) =>
    route.fulfill({
      json: { regions: [], uncertain_places: [], readable: false },
    }),
  );
  await readEveryArea(page);
  // The meter is only readable in the saved light.
  await page.route("**/preview-draft", async (route) => {
    const draft = route.request().postDataJSON();
    if (!draft.trial_id) return route.fallback();
    await route.fulfill({
      json: {
        capture_id: draft.capture_id,
        profile_revision: 1,
        candidate_value: null,
        status: "needs_review",
        reason: "",
        regions: [],
        dx: 0,
        dy: 0,
        learned_digits: [],
        warnings: [],
      },
    });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto(`/#/meters/${meter.id}/settings`);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const save = button("Save settings");
  const status = page.locator(".calibration-footer .digit-status");
  const slider = page.getByRole("slider", { name: "Light intensity" });
  await button("Light and picture").click();
  await expect(page.locator(".area-suggestion-value")).toHaveText("1 m³");
  const place = (await save.boundingBox())!;

  await slider.press("End");
  await expect(status).toHaveText(
    "The meter is not readable in this light. Reset the controls or try another setting.",
  );
  await expect(save).toBeDisabled();
  await expect(page.locator(".area-suggestion-value")).toHaveCount(0);

  // The other view has the same button in the same state.
  await button("Reading areas").click();
  await expect(status).toContainText("not readable in this light");
  await expect(save).toBeDisabled();
  expect((await save.boundingBox())!.x).toBeCloseTo(place.x, 0);
  await expect(page.locator(".roi-box")).toHaveCount(1);

  // Resetting the controls leads back to the readable meter.
  await button("Reset controls").click();
  await expect(status).toContainText("Preview · 1 m³");
  await button("Light and picture").click();
  await expect(slider).toHaveValue("50");
  await expect(page.locator(".area-suggestion-value")).toHaveText("1 m³");
  await slider.press("ArrowRight");
  await expect(status).toContainText("not readable in this light");
  await expect(save).toBeDisabled();
});
