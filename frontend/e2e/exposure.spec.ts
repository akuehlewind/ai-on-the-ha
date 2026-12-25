import { expect, test } from "@playwright/test";

test("adjust exposure without entering sensor codes", async ({ page }) => {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers: { Authorization: "Bearer test-only-workspace" },
      data: {
        name: "Exposure meter",
        quantity: "water",
        device: {
          name: "Exposure camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: null,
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
  let captures = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/capture")) captures++;
  });
  await page.route("**/photo-settings", (route) => {
    if (route.request().method() === "PUT")
      savedSettings = route.request().postDataJSON();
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
    page.getByRole("button", { name: "Save and take photo" }),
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
  expect((await save).postDataJSON()).toEqual({
    ...settings,
    exposure_mode: "manual",
    exposure_value: 401,
    sensor_gain: 0,
  });
  await expect(saveSettings).toBeDisabled();
  await page.reload();
  await expect(auto).not.toBeChecked();
  await expect(slider).toHaveValue("401");
  await expect(saveSettings).toBeDisabled();
  expect(captures).toBe(0);
});
