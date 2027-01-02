import { test, expect } from "@playwright/test";
test("manage a global update schedule and opt cameras in without exposing stored Wi-Fi", async ({
  page,
}) => {
  // One long run through every state, slower machines need more than the default.
  test.setTimeout(30_000);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const m = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Office meter",
        quantity: "water",
        device: {
          name: "Office light",
          board: "esp32cam-ai-thinker",
          snapshot_url: null,
        },
      },
    })
  ).json();
  const second = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Spare meter",
        quantity: "water",
        device: {
          name: "Spare light",
          board: "esp32cam-ai-thinker",
          snapshot_url: null,
        },
      },
    })
  ).json();
  let offer = false;
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const json = await response.json();
    Object.assign(
      json.items.find((d: { id: string }) => d.id === m.device_id),
      {
        native_host: "192.168.10.2",
        firmware_version: "0.1.0-alpha.1",
        update_available: offer,
      },
    );
    Object.assign(
      json.items.find((d: { id: string }) => d.id === second.device_id),
      {
        native_host: "192.168.10.3",
        firmware_version: "0.1.0-alpha.1",
        update_available: false,
      },
    );
    return route.fulfill({ response, json });
  });
  const base = "**/devices/" + m.device_id;
  const target = "0.1.0-alpha.2";
  let time = "03:00";
  let zone = "Europe/Berlin";
  let saved = false;
  let ssid: string | null = null;
  let enabled = false;
  let failToggle = false;
  let result: string | null = null;
  const toggles: boolean[] = [];
  await page.route("**/api/v1/update-settings", async (route) => {
    if (route.request().method() === "PUT") {
      const body = route.request().postDataJSON();
      if (body.network) {
        expect(body.network).toEqual({
          ssid: "Test room",
          password: "test-only",
        });
        saved = true;
        ssid = body.network.ssid;
      }
      if (body.time) {
        expect(body).not.toHaveProperty("network");
        time = body.time;
        zone = body.zone ?? zone;
      }
    }
    await route.fulfill({ json: { time, zone, saved, ssid } });
  });
  await page.route("**/devices/" + second.device_id + "/updates", (route) => {
    expect(route.request().method()).toBe("GET");
    return route.fulfill({
      json: { available: true, target, time, enabled: false, saved, zone },
    });
  });
  await page.route(base + "/updates", async (route) => {
    if (route.request().method() === "PUT") {
      const body = route.request().postDataJSON();
      expect(body).toEqual({ enabled: expect.any(Boolean) });
      if (body.enabled && !saved) {
        return route.fulfill({
          status: 409,
          json: {
            error: {
              message:
                "Save Wi-Fi in Settings before enabling automatic updates.",
            },
          },
        });
      }
      toggles.push(body.enabled);
      if (failToggle) {
        await route.fulfill({
          status: 500,
          json: { error: { message: "Could not save update preference." } },
        });
        return;
      }
      enabled = body.enabled;
    }
    await route.fulfill({
      json: {
        available: true,
        target,
        time,
        enabled,
        saved,
        zone,
        result,
        progress: result && result !== "interrupted" ? firmware : null,
      },
    });
  });
  const success = "Camera reconnected with the new firmware and a valid photo.";
  const firmware = {
    state: "idle",
    percent: 0,
    message: "",
    version: target,
    available: true,
  };
  await page.route(base + "/firmware", (r) => r.fulfill({ json: firmware }));
  await page.route(base + "/firmware/update*", (r) => {
    Object.assign(firmware, { state: "checking", message: "Checking." });
    result = "running";
    return r.fulfill({ json: firmware });
  });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  const row = page.locator(".device-row").filter({ hasText: "Office light" });
  const footer = row.locator(".camera-firmware-footer");
  await expect(footer).toBeVisible();
  const toggle = footer.getByRole("switch", { name: "Automatic updates" });
  await expect(toggle).not.toBeChecked();
  const spareToggle = page
    .locator(".device-row")
    .filter({ hasText: "Spare light" })
    .getByRole("switch", { name: "Automatic updates" });
  await expect(spareToggle).not.toBeChecked();
  const thumb = row.locator(".switch-thumb");
  await expect(thumb).toBeVisible();
  await expect(thumb).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(thumb).toHaveCSS("inset-inline-start", "1.8px");
  await expect(row.locator('input[type="time"]')).toHaveCount(0);
  const footerBox = (await footer.boundingBox())!;
  const rowBox = (await row.boundingBox())!;
  expect(
    Math.abs(footerBox.y + footerBox.height - rowBox.y - rowBox.height),
  ).toBeLessThanOrEqual(2);
  const cameraActions = row.getByRole("button", {
    name: "More camera actions",
  });
  await cameraActions.click();
  const cameraMenu = page.getByRole("menu", { name: "More camera actions" });
  await expect(cameraMenu).toBeFocused();
  await expect(cameraMenu).toHaveCSS("outline-style", "none");
  await page.keyboard.press("ArrowDown");
  const firstAction = cameraMenu.getByRole("menuitem").first();
  await expect(firstAction).toBeFocused();
  await expect(firstAction).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Escape");
  await expect(cameraActions).toBeFocused();
  await expect(cameraActions).toHaveCSS("outline-style", "solid");
  await cameraActions.click();
  await page.getByRole("menuitem", { name: "Prepare USB firmware" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Close dialog" }).click();
  await toggle.focus();
  await toggle.press("Space");
  await expect(
    row.getByText("Save Wi-Fi in Settings before enabling automatic updates."),
  ).toBeVisible();
  await expect(toggle).not.toBeChecked();
  expect(toggles).toEqual([]);
  await expect(
    row.locator('input[type="time"], input[type="password"]'),
  ).toHaveCount(0);

  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Firmware updates" }),
  ).toBeVisible();
  // Native iOS time controls grow past their column unless this is disabled.
  await expect(page.getByLabel("Daily at")).toHaveCSS("appearance", "none");
  await page.getByLabel("Daily at").fill("01:45");
  const picker = page.getByRole("combobox", { name: "Time zone" });
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(picker).toBeVisible();
    const clock = (await page.getByLabel("Daily at").boundingBox())!;
    const zoneBox = (await picker.boundingBox())!;
    if (width <= 550) {
      expect(zoneBox.y - clock.y - clock.height).toBeGreaterThanOrEqual(12);
      expect(Math.abs(clock.x - zoneBox.x)).toBeLessThan(1);
      expect(Math.abs(clock.width - zoneBox.width)).toBeLessThan(1);
    } else {
      expect(Math.abs(clock.y - zoneBox.y)).toBeLessThan(1);
      expect(zoneBox.x - clock.x - clock.width).toBeGreaterThanOrEqual(12);
    }
    expect(zoneBox.x + zoneBox.width).toBeLessThanOrEqual(width);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByLabel("Time zone").selectOption("UTC");
  await page.getByRole("button", { name: "Save schedule" }).click();
  await expect.poll(() => time).toBe("01:45");
  expect(zone).toBe("UTC");
  await page.getByLabel("Wi-Fi network name").fill("Test room");
  await page.getByLabel("Wi-Fi password").fill("test-only");
  await page.getByRole("button", { name: "Save Wi-Fi", exact: true }).click();
  await expect.poll(() => saved).toBe(true);
  await page.reload();
  await expect(page.getByLabel("Daily at")).toHaveValue("01:45");
  await expect(picker.locator("option:checked")).toHaveText("World time");
  await expect(
    page.locator(".workspace-settings > .firmware-settings"),
  ).toHaveCount(2);
  const wifiName = page.getByLabel("Wi-Fi network name");
  const wifiSave = page.getByRole("button", {
    name: "Save Wi-Fi",
    exact: true,
  });
  await expect(wifiName).toHaveValue("Test room");
  await expect(page.getByLabel("Wi-Fi password")).toHaveValue("");
  await expect(page.getByLabel("Wi-Fi password")).toHaveAttribute(
    "placeholder",
    "****",
  );
  await expect(wifiSave).toBeDisabled();
  await wifiName.fill("Renamed");
  await expect(wifiSave).toBeEnabled();
  await wifiName.fill("Test room");
  await expect(wifiSave).toBeDisabled();
  const wifiActions = page.getByRole("button", { name: "Wi-Fi actions" });
  await wifiActions.click();
  const wifiMenu = page.getByRole("menu", { name: "Wi-Fi actions" });
  const forgetWifi = page.getByRole("menuitem", { name: "Forget Wi-Fi" });
  await expect(forgetWifi).toBeVisible();
  await expect(wifiMenu).toBeFocused();
  await expect(wifiMenu).toHaveCSS("outline-style", "none");
  await page.keyboard.press("ArrowDown");
  await expect(forgetWifi).toBeFocused();
  await expect(forgetWifi).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Escape");
  await expect(wifiActions).toBeFocused();
  await expect(wifiActions).toHaveCSS("outline-style", "solid");
  await wifiActions.press("Enter");
  await expect(forgetWifi).toBeFocused();
  await expect(forgetWifi).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Escape");
  const viewport = page.viewportSize()!;
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page
        .locator(".firmware-network")
        .evaluate((panel) => panel.scrollWidth <= panel.clientWidth),
    )
    .toBe(true);
  await page.setViewportSize(viewport);
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  await expect(toggle).not.toBeChecked();
  await toggle.focus();
  await toggle.press("Space");
  await expect(toggle).toBeChecked();
  await expect.poll(() => enabled).toBe(true);
  expect(toggles).toEqual([true]);
  await expect(spareToggle).not.toBeChecked();
  await expect(thumb).toHaveCSS("inset-inline-start", "18px");
  await expect(row.locator(".switch-track")).toHaveCSS(
    "background-color",
    "rgb(0, 113, 227)",
  );
  await expect(
    row.locator('input[type="time"], input[type="password"]'),
  ).toHaveCount(0);
  await page.reload();
  await expect(toggle).toBeChecked();
  failToggle = true;
  await row.getByText("Automatic updates", { exact: true }).click();
  await expect(
    row.getByText("Could not save update preference."),
  ).toBeVisible();
  await expect(toggle).toBeChecked();
  failToggle = false;
  await row.getByText("Automatic updates", { exact: true }).click();
  await expect(toggle).not.toBeChecked();
  await expect.poll(() => enabled).toBe(false);
  expect(time).toBe("01:45");
  expect(toggles).toEqual([true, false, false]);
  await expect(thumb).toHaveCSS("inset-inline-start", "1.8px");
  await page.setViewportSize({ width: 390, height: 844 });
  offer = true;
  await page.reload();
  // The switch stays available while an update is offered.
  await expect(toggle).toBeVisible();
  const action = footer.getByRole("button", { name: "Update", exact: true });
  const titleBox = (await footer
    .getByText("Firmware update available", { exact: true })
    .boundingBox())!;
  const actionBox = (await action.boundingBox())!;
  expect(actionBox.x).toBeGreaterThan(titleBox.x + titleBox.width);
  expect(
    Math.abs(
      actionBox.y + actionBox.height / 2 - titleBox.y - titleBox.height / 2,
    ),
  ).toBeLessThan(2);

  // One click starts the update on the server. No dialog opens.
  const post = page.waitForRequest("**/firmware/update");
  await action.click();
  expect((await post).postData()).toBeNull();
  await expect(footer.getByText("Updating firmware…")).toBeVisible();
  await expect(footer.getByText("Checking.")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(action).toHaveCount(0);
  await cameraActions.click();
  for (const name of ["Prepare USB firmware", "Delete camera"])
    await expect(page.getByRole("menuitem", { name })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  await page.keyboard.press("Escape");

  // Another view and a reload both find the running update again.
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  Object.assign(firmware, {
    state: "building",
    message: "Compiling camera software",
    percent: 45,
  });
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  await expect(footer.getByText("≈ 45%")).toBeVisible();
  await page.reload();
  await expect(footer.getByText("≈ 45%")).toBeVisible();
  expect(
    await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    ),
  ).toBeLessThanOrEqual(0);

  // A failure stays on the card, also after a reload, until the next attempt.
  const failure =
    "Update stopped during uploading. Check the camera before retrying.";
  Object.assign(firmware, { state: "failed", message: failure });
  result = "failed";
  await expect(footer.getByText(failure)).toBeVisible();
  await page.reload();
  await expect(footer.getByText(failure)).toBeVisible();
  result = "interrupted";
  await page.reload();
  await expect(
    footer.getByText(
      "The update did not finish. Keep the camera powered and try again.",
    ),
  ).toBeVisible();
  await footer.getByRole("button", { name: "Try again" }).click();
  await expect(footer.getByText("Checking.")).toBeVisible();
  offer = false;
  Object.assign(firmware, { state: "succeeded", message: success });
  result = "succeeded";
  await expect(page.getByText(success, { exact: true })).toBeVisible();
  await expect(footer.getByRole("progressbar")).toHaveCount(0);
  await expect(action).toHaveCount(0);

  // Without saved Wi-Fi details the app asks for them first.
  offer = true;
  saved = false;
  result = null;
  await page.reload();
  await action.click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Wi-Fi network name").fill("Test room");
  await dialog.getByLabel("Wi-Fi password").fill("test-only");
  const typed = page.waitForRequest("**/firmware/update?remember=true");
  await dialog.getByRole("button", { name: "Update", exact: true }).click();
  expect((await typed).postDataJSON()).toEqual({
    ssid: "Test room",
    password: "test-only",
  });
  await expect(dialog).toHaveCount(0);
  await expect(footer.getByText("Checking.")).toBeVisible();
});
