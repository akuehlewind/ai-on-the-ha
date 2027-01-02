import { test, expect } from "@playwright/test";
import { readEveryArea, readLater } from "./photo-fixture";
test("set up a meter and check a photo across reloads", async ({ page }) => {
  await page.route("**/area-suggestions*", (route) =>
    route.fulfill({ json: { regions: [], uncertain_places: [] } }),
  );
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  await expect(page.getByRole("combobox", { name: "Language" })).toHaveCSS(
    "padding-right",
    "32.4px",
  );
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true }).first();
  await button("Add meter").click();
  const name = page.getByRole("textbox", { name: "Meter name" });
  await expect(name).toHaveValue("Water meter");
  const cardLabel = page.locator(".meter-choices .choice-card-label").first();
  await expect(cardLabel).toHaveCSS("font-size", "14.4px");
  await expect(cardLabel).toHaveCSS("font-weight", "500");
  await expect(name).toHaveCSS("font-size", "14.4px");
  await expect(name).toHaveCSS("font-weight", "400");
  const unit = page.getByRole("button", { name: /Unit/ });
  await expect(unit).toContainText("m³");
  await page
    .getByRole("radiogroup", { name: "Meter type" })
    .getByText("Energy", { exact: true })
    .click();
  await expect(name).toHaveValue("Electricity meter");
  await expect(unit).toContainText("kWh");
  await unit.click();
  await page.getByRole("option", { name: "Wh", exact: true }).click();
  await expect(unit).toContainText("Wh");
  await name.fill("Cold water");
  await page
    .getByRole("radiogroup", { name: "Meter type" })
    .getByText("Water", { exact: true })
    .click();
  await expect(name).toHaveValue("Cold water");
  await expect(unit).toContainText("m³");
  await button("Continue").click();
  await button("Back").click();
  await expect(name).toHaveValue("Cold water");
  await button("Continue").click();
  const source = page.getByRole("radiogroup", { name: "Image source" });
  await expect(
    page.getByRole("heading", { name: "Where does the photo come from?" }),
  ).toBeFocused();
  await expect(
    source.getByText("Plug in an ESP camera and install it."),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Where does the photo come from?" }),
  ).toHaveCSS("outline-style", "none");

  await expect(source.locator(".choice-card-label").first()).toHaveCSS(
    "font-weight",
    "500",
  );
  await expect(source.locator(".choice-card-description").first()).toHaveCSS(
    "font-size",
    "11.7px",
  );
  await expect(
    source.getByRole("radio", { name: /Set up a new camera over USB/ }),
  ).toBeChecked();
  await source.getByText("Network camera", { exact: true }).click();
  const address = page.getByRole("textbox", { name: "JPEG image URL" });
  await expect(address).toHaveCount(0);
  await button("Continue").click();
  await expect(address).toBeVisible();
  await expect(page.getByText(/RTSP streams/)).toBeVisible();
  await button("Back").click();
  await expect(
    source.getByRole("radio", { name: /Network camera/ }),
  ).toBeChecked();
  await expect(source.getByText("Start with a photo")).toHaveCount(0);
  await button("Continue").click();
  await address.fill("http://192.168.10.15/snapshot.jpg");
  const setupResult = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/setup") && r.request().method() === "POST",
  );
  await button("Create meter").click();
  const createdMeter = await (await setupResult).json();
  await expect(page).toHaveURL(
    new RegExp(`/meters/${createdMeter.id}/settings`),
  );
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 300;
    canvas.height = 120;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, 300, 120);
    ctx.fillStyle = "black";
    ctx.font = "20px sans-serif";
    ctx.fillText("8", 30, 30);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  await readEveryArea(page);
  const seeded = await page.request.post(
    `/api/v1/meters/${createdMeter.id}/fixture-image`,
    {
      headers: {
        Authorization: "Bearer test-only-workspace",
        "Content-Type": "image/jpeg",
      },
      data: Buffer.from(jpeg, "base64"),
    },
  );
  expect(seeded.ok()).toBe(true);
  await page.reload();
  await expect(page.locator(".image-stage img")).toBeVisible();
  // The app also tries the first photo of this unreachable camera.
  await page
    .getByRole("dialog", { name: "Allow this camera?" })
    .getByRole("button", { name: "Cancel" })
    .click();
  await button("Reading areas").click();
  await button("Position 1").click();
  await button("Number on a wheel").click();
  const photo = page.locator(".image-stage img");
  await photo.scrollIntoViewIfNeeded();
  const photoRect = (await photo.boundingBox())!;
  await page.mouse.move(photoRect.x + 10, photoRect.y + 10);
  await page.mouse.down();
  await page.mouse.move(
    photoRect.x + photoRect.width / 4,
    photoRect.y + photoRect.height / 2,
  );
  await page.mouse.up();
  await expect(page.getByText("Advanced reading regions")).toHaveCount(0);
  await expect(page.locator(".camera-extras .region-row")).toHaveCount(0);
  await button("Adjust the frame").click();
  const leftEdge = page.locator('.area-tools input[name="x"]');
  const originalX = Number(await leftEdge.inputValue());
  await button("Increase Left edge").click();
  await expect(leftEdge).toHaveValue(String(originalX + 1));
  await button("Decrease Left edge").click();
  await button("Use frame").click();
  await button("Reading areas").click();
  await button("Save settings").click();
  await page.reload();
  await button("Reading areas").click();
  await button("Position 1").click();
  await expect(page.getByRole("img", { name: "Selected crop" })).toBeVisible();
  const frame = page.locator(".image-stage img");
  await expect(frame).toBeVisible();
  await button("Clear marking").click();
  await button("Number on a wheel").click();
  await frame.scrollIntoViewIfNeeded();
  const rect = (await frame.boundingBox())!;
  await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
  await page.mouse.down();
  await page.mouse.move(rect.x + rect.width * 0.8, rect.y + rect.height * 0.8);
  await page.mouse.up();
  await page.locator(".roi-box").click();
  await expect(page.locator(".current .roi-resize")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".roi-box.current")).toHaveCount(0);
  await button("Save settings").click();
  await expect(button("Save settings")).toBeDisabled();
});

test("USB onboarding opens a device-specific build and supports download without serial access", async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "serial", {
      value: undefined,
      configurable: true,
    });
  });
  await page.route("**/api/v1/wifi-networks", (route) =>
    route.fulfill({
      json: [{ device_id: "saved-camera", ssid: "Saved network" }],
    }),
  );
  // Searching the real network can take longer than this test waits.
  await page.route("**/api/v1/devices/*/discover", (route) =>
    route.fulfill({
      status: 404,
      json: { error: { code: "not_found", message: "Camera not found." } },
    }),
  );
  let posts = 0;
  let buildState = "idle";
  let installState = "uploading";
  await page.route("**/api/v1/devices/*/firmware{,?remember=true}", (route) => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({
        ssid: "Test network",
        password: "test-password",
      });
      buildState = "building";
    }
    return route.fulfill({
      json: {
        available: true,
        state: posts ? installState : buildState,
        cancellable: buildState === "building" && !posts,
        elapsed: 30,
        percent: 46,
        remaining: 50,
        units: 302,
        build_id: "sample",
        version: "0.1.0",
        message: posts
          ? "Writing firmware over USB"
          : buildState === "cancelled"
            ? "Firmware build cancelled."
            : "Private Wi-Fi data inside.",
        hostname: "meter-test",
        host_port: "/dev/ttyUSB0",
      },
    });
  });
  await page.route("**/firmware/sample/factory", (route) =>
    route.fulfill({
      contentType: "application/octet-stream",
      body: "test-only",
    }),
  );
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true }).first();
  await button("Add meter").click();
  await page
    .getByRole("textbox", { name: "Meter name", exact: true })
    .fill("Basement");
  await button("Continue").click();
  await page.getByText("Set up a new camera over USB").click();
  await button("Continue").click();
  await expect(page.locator(".setup-options")).toHaveCount(0);
  await page.getByText("Other board", { exact: true }).click();
  await button("Continue").click();
  await expect(page.getByText(/USB can identify the ESP chip/)).toBeVisible();
  await button("Use a network camera").click();
  await expect(page.getByLabel("JPEG image URL")).toBeVisible();
  await button("Back").click();
  await page.getByText("Set up a new camera over USB", { exact: true }).click();
  await button("Continue").click();
  await page.getByText("ESP32-CAM · OV2640", { exact: true }).click();
  await expect(page.locator(".board-photo")).toHaveCount(2);
  await expect(page.locator(".board-photo").first()).toBeVisible();
  await expect(
    page.locator(".board-choices .react-aria-Radio").first(),
  ).toHaveCSS("display", "grid");

  await button("Continue to USB setup").click();
  await expect(page.getByText("Firmware for Basement")).toBeVisible();
  const hostRadio = page.getByRole("radio", { name: /Home Assistant/ });
  await expect(
    page
      .getByRole("radiogroup", { name: "USB connection" })
      .locator(".react-aria-Radio")
      .first(),
  ).toHaveCSS("display", "grid");

  await expect(page.getByLabel("Wi-Fi password")).toHaveCount(0);
  await expect(page.getByText("Dedicated port · /dev/ttyUSB0")).toBeVisible();
  await expect(
    page.getByText(/USB does not work in this browser/),
  ).toBeVisible();
  await button("Continue").click();
  await expect(
    page.getByRole("heading", { name: "Connect to Wi-Fi" }),
  ).toBeVisible();
  const wifi = page.getByRole("button", { name: /Choose Wi-Fi/ });
  await expect(wifi.locator(".react-aria-SelectValue")).toHaveText(
    "Saved network",
  );
  const preference = page.getByRole("switch", {
    name: "Save Wi-Fi for updates",
  });
  // A saved network needs no second confirmation.
  await expect(preference).toHaveCount(0);
  await wifi.click();
  await page.getByRole("option", { name: "Use another Wi-Fi network" }).click();
  await expect(preference).toBeChecked();
  await expect(preference).toHaveAccessibleDescription(
    "Backups may include the password.",
  );
  const preferenceRow = page
    .locator(".setting-switch")
    .filter({ has: preference });
  const viewport = page.viewportSize()!;
  for (const width of [viewport.width, 375]) {
    await page.setViewportSize({ width, height: viewport.height });
    await expect
      .poll(() =>
        wifi.evaluate((button) => {
          const bounds = button.getBoundingClientRect();
          const arrow = button.querySelector("svg")!.getBoundingClientRect();
          return (
            bounds.right - arrow.right >= 12.5 &&
            Math.abs(
              bounds.y + bounds.height / 2 - arrow.y - arrow.height / 2,
            ) < 2
          );
        }),
      )
      .toBe(true);
    await expect
      .poll(() =>
        preferenceRow.evaluate((row) => {
          const copy = row
            .querySelector(".setting-switch-copy")!
            .getBoundingClientRect();
          const track = row
            .querySelector(".switch-track")!
            .getBoundingClientRect();
          return (
            track.left > copy.right &&
            Math.abs(copy.y + copy.height / 2 - track.y - track.height / 2) < 2
          );
        }),
      )
      .toBe(true);
  }
  await page.setViewportSize(viewport);
  await page.getByLabel("Wi-Fi network name").fill("Test network");
  await page.getByLabel("Wi-Fi password").fill("test-password");
  await button("Back").click();
  await expect(
    page.getByRole("radio", { name: "This computer" }),
  ).toBeChecked();
  await button("Continue").click();
  await expect(page.getByLabel("Wi-Fi network name")).toHaveValue(
    "Test network",
  );
  await expect(page.getByLabel("Wi-Fi password")).toHaveValue("test-password");
  await button("Cancel setup").click();
  await page
    .getByRole("dialog", { name: "Discard setup?" })
    .getByRole("button", { name: "Continue setup" })
    .click();
  await expect(page.getByLabel("Wi-Fi password")).toHaveValue("test-password");
  await button("Build firmware").click();
  await expect(page.getByRole("progressbar")).toHaveAttribute("value", "46");
  await expect(page.getByText("About 0:50 left")).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveCSS("height", "9px");
  await expect(page.locator(".task-progress")).toHaveCSS("font-size", "14.4px");
  await expect(button("Back")).toHaveCount(0);
  await page.route("**/firmware/sample/cancel", (route) => {
    expect(route.request().method()).toBe("POST");
    buildState = "cancelled";
    return route.fulfill({
      json: {
        state: "cancelled",
        available: true,
        host_port: "/dev/ttyUSB0",
        message: "Firmware build cancelled.",
      },
    });
  });
  await button("Cancel firmware build").click();
  await expect(page.getByText("Firmware build cancelled.")).toBeVisible();
  await expect(page.getByLabel("Wi-Fi password")).toHaveValue("test-password");
  await button("Build firmware").click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  buildState = "ready";
  await expect(button("Flash via USB")).toHaveCount(0);
  const download = page.waitForEvent("download");
  await button("Download firmware").click();
  expect((await download).suggestedFilename()).toBe("Basement-factory.bin");
  const steps = page.locator(".firmware-steps li");
  await expect(steps).toHaveCount(4);
  await expect(
    steps.getByRole("link", { name: "Open ESPHome Web" }),
  ).toHaveAttribute("href", "https://web.esphome.io");
  await expect(button("Connect camera")).toHaveClass(/primary/);
  await button("Back").click();
  await expect(
    page.getByRole("heading", { name: "Connect to Wi-Fi" }),
  ).toBeVisible();
  await button("Back").click();
  await page.getByText("Home Assistant", { exact: true }).click();
  await expect(hostRadio).toBeChecked();
  await button("Continue").click();

  await page.route("**/firmware/sample/host-install", async (route) => {
    posts++;
    expect(route.request().postDataJSON()).toEqual({
      confirm_port: "/dev/ttyUSB0",
      confirm_erase: true,
    });
    await route.fulfill({ json: {} });
  });
  await button("Install via Home Assistant").click();
  await expect(page.getByText(/Basement at host port/)).toBeVisible();
  await button("Cancel").click();
  expect(posts).toBe(0);
  await button("Install via Home Assistant").click();
  await button("Erase and install").click();
  await expect.poll(() => posts).toBe(1);
  await expect(page.getByRole("progressbar")).toHaveCSS("height", "9px");
  await expect(button("Back")).toHaveCount(0);
  await expect(button("Download firmware")).toHaveCount(0);
  await expect(button("Install via Home Assistant")).toHaveCount(0);
  await expect(button("Cancel firmware build")).toHaveCount(0);
  installState = "succeeded";

  await expect(
    page.getByRole("radiogroup", { name: "Connection method" }),
  ).toBeVisible();
});

test.describe("Language preference", () => {
  test.use({ locale: "de-AT", viewport: { width: 375, height: 812 } });
  test("switches without losing input and persists an override", async ({
    page,
  }) => {
    // Scheduled photos of this unreachable camera fail at any time. Keep their result pending.
    await page.route("**/api/v1/jobs/*", () => {});
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "de-DE");
    await page
      .getByLabel("Oder lokalen Schlüssel einfügen")
      .fill("test-only-workspace");
    await page.getByLabel("Sprache", { exact: true }).selectOption("en");
    await expect(page.getByLabel("Or paste the local key")).toHaveValue(
      "test-only-workspace",
    );
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "en-GB");
    await page.getByLabel("Language", { exact: true }).selectOption("auto");
    await page
      .getByLabel("Oder lokalen Schlüssel einfügen")
      .fill("test-only-workspace");
    await page.getByRole("button", { name: /^Verbinden/ }).click();
    await page
      .getByRole("button", { name: "Zähler hinzufügen", exact: true })
      .first()
      .click();
    await expect(page.getByText("Was möchtest du ablesen?")).toBeVisible();
    await expect(
      page.getByRole("textbox", { name: "Zählername", exact: true }),
    ).toHaveValue(/^Wasserzähler(?: \d+)?$/);
    await page
      .getByRole("textbox", { name: "Zählername", exact: true })
      .fill("Wasseruhr");
    await page.getByRole("button", { name: "Weiter", exact: true }).click();
    await expect(
      page.getByText("Neue Kamera per USB einrichten"),
    ).toBeVisible();
    expect(
      await page.evaluate(() => {
        const root = document.documentElement;
        return root.scrollWidth - root.clientWidth;
      }),
    ).toBeLessThanOrEqual(0);
    await page.getByText("Netzwerkkamera", { exact: true }).click();
    await page.getByRole("button", { name: "Weiter", exact: true }).click();
    await page
      .getByLabel("Adresse des JPEG-Bilds")
      .fill("http://192.168.10.12/snapshot.jpg");
    await page.getByRole("button", { name: "Zähler anlegen" }).click();
    await page.locator(".breadcrumbs button").last().click();
    await page.getByRole("button", { name: "Startwert setzen" }).click();
    await page.getByLabel("Bestätigter Zählerstand").fill("7,250");
    await expect(page.getByLabel("Anmerkung (optional)")).toHaveValue("");
    await page.getByRole("button", { name: "Zählerstand speichern" }).click();
    await expect(page.getByText("7,250 m³").first()).toBeVisible();
    await page.getByLabel("Sprache", { exact: true }).selectOption("en");
    await expect(page.getByText("7.250 m³").first()).toBeVisible();
    await expect(page.getByText("Reading saved.")).toBeVisible();
  });
});

test("test photo stays with the chosen meter through a retake and calibration", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const initial = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Garden",
        quantity: "water",
        device: {
          name: "Garden camera",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
          board: "esp32cam-ai-thinker",
        },
      },
    })
  ).json();
  const second = await (
    await page.request.post("/api/v1/meters", {
      headers,
      data: {
        name: "Pool",
        device_id: initial.device_id,
        quantity: "water",
        unit: "m³",
        interval_seconds: 300,
      },
    })
  ).json();
  await page.route("**/api/v1/system", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    await route.fulfill({
      response,
      json: { ...(await response.json()), camera_networks_configured: true },
    });
  });
  const ids: string[] = [];
  await page.route("**/test-photo", async (route) => {
    expect(route.request().url()).toContain(
      "/devices/" + initial.device_id + "/meters/" + second.id + "/",
    );
    expect(route.request().postDataJSON()).toEqual({ host: "192.168.10.4" });
    const data = await page.evaluate((white) => {
      const canvas = document.createElement("canvas");
      canvas.width = 320;
      canvas.height = 160;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = white ? "white" : "black";
      ctx.fillRect(0, 0, 320, 160);
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }, ids.length > 0);
    const photo = await page.request.post(
      "/api/v1/meters/" + second.id + "/fixture-image",
      {
        headers: { ...headers, "Content-Type": "image/jpeg" },
        data: Buffer.from(data, "base64"),
      },
    );
    const capture = await photo.json();
    ids.push(capture.id);
    await route.fulfill({
      status: 201,
      json: {
        capture,
        exposure: ids.length === 1 ? "dark" : "bright",
        firmware_version: "0.2.0",
      },
    });
  });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  const gardenCamera = page
    .locator(".device-row")
    .filter({ hasText: "Garden camera" });
  await gardenCamera
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Connect camera" }).click();
  await page.getByText("IP address", { exact: true }).click();
  await page.getByLabel("Camera IP address").fill("192.168.10.4");
  await page.getByLabel("Save test photo to").selectOption(second.id);
  await page.getByRole("button", { name: "Check address" }).click();
  await expect(page.getByText(/photo looks dark/)).toBeVisible();
  await expect(page.getByAltText("Test photo of Pool")).toBeVisible();
  await page.getByRole("button", { name: "Take another photo" }).click();
  await expect(page.getByText(/photo looks bright/)).toBeVisible();
  await page
    .getByRole("button", { name: "Use photo and mark reading areas" })
    .click();
  await expect(page).toHaveURL(new RegExp(second.id + "/settings$"));
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    ids[1],
  );
  await expect(page.locator(".image-stage img")).toBeVisible();
  expect(ids).toHaveLength(2);
});

test("aligned preview uses the shifted frame and edits the current photo", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const initial = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Aligned register",
        quantity: "water",
        device: {
          name: "Alignment camera",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
          board: "esp32cam-ai-thinker",
        },
      },
    })
  ).json();
  const path = "/api/v1/meters/" + initial.id;
  async function photo(shift: number) {
    const data = await page.evaluate((dx) => {
      const c = document.createElement("canvas");
      c.width = 180;
      c.height = 110;
      const ctx = c.getContext("2d")!;
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, 180, 110);
      ctx.fillStyle = "black";
      for (const x of [15, 145]) {
        ctx.fillRect(x + dx + 3, 18, 14, 14);
      }
      ctx.fillRect(77 + dx, 50, 10, 37);
      return c.toDataURL("image/jpeg", 0.98).split(",")[1];
    }, shift);
    const response = await page.request.post(path + "/fixture-image", {
      headers: { ...headers, "Content-Type": "image/jpeg" },
      data: Buffer.from(data, "base64"),
    });
    expect(response.ok()).toBeTruthy();
    return (await response.json()).id;
  }
  const ref = await photo(0);
  const regions = [15, 145, 64].map((x, i) => ({
    x,
    id: "region" + i,
    label: "area" + i,
    y: i === 2 ? 40 : 15,
    width: i === 2 ? 40 : 20,
    height: i === 2 ? 56 : 20,
    kind: i === 2 ? "digit" : "anchor",
    decimal_place: 0,
  }));
  const profile = await page.request.post(path + "/profiles", {
    headers,
    data: { regions, expected_revision: 0, reference_capture_id: ref },
  });
  expect(profile.ok()).toBeTruthy();
  expect(
    (
      await page.request.put(path + "/examples", {
        headers,
        data: { capture_id: ref, revision: 1, region_id: "region2", digit: 1 },
      })
    ).ok(),
  ).toBeTruthy();
  await page.request.post(path + "/baseline-events", {
    headers,
    data: { value: "2", reason: "Fixture" },
  });
  const moved = await photo(6);
  await readEveryArea(page);
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  await page
    .locator(".usage-card")
    .filter({ hasText: "Aligned register" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await page.getByRole("button", { name: "Meter settings" }).first().click();
  await page
    .getByRole("button", { name: "Reading areas", exact: true })
    .click();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    moved,
  );
  await expect(page.locator(".roi-box.landmark")).toHaveCount(2);
  await expect(
    page.getByRole("button", { name: /area2, x 70,/ }),
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "View saved setup photo" }),
  ).toHaveCount(0);
  await expect(page.getByLabel("Capture image")).toHaveCount(0);
  await page.getByRole("button", { name: /area2, x 70,/ }).click();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    moved,
  );
  await expect(
    page.getByRole("button", { name: /area2, x 70,/ }),
  ).toBeEnabled();
  const saveButton = page.getByRole("button", {
    name: "Save settings",
    exact: true,
  });
  await expect(saveButton).toBeDisabled();
  const movedDigit = page.getByRole("button", { name: /area2, x 70,/ });
  const bounds = (await movedDigit.boundingBox())!;
  await page.mouse.move(
    bounds.x + bounds.width / 2,
    bounds.y + bounds.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    bounds.x + bounds.width / 2 + 8,
    bounds.y + bounds.height / 2,
  );
  await page.mouse.up();
  await page
    .getByRole("button", { name: "Save settings", exact: true })
    .click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`${path}/profile`, { headers })).json())
          .reference_capture_id,
    )
    .toBe(moved);
  await readLater(page);
  await page.locator(".breadcrumbs button").last().click();
  await page.getByRole("button", { name: "Meter settings" }).first().click();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    moved,
  );
  await page.reload();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    moved,
  );
});

test("local access rejects unrelated files and keeps only verified keys", async ({
  page,
}) => {
  await page.goto("/");
  const file = page.locator("input[type=file]");
  await file.setInputFiles({
    name: "notes",
    mimeType: "text/plain",
    buffer: Buffer.from("x".repeat(43)),
  });
  await expect(page.getByRole("alert")).toContainText("api-token");
  await page.getByLabel("Or paste the local key").fill("wrong");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("did not work");
  expect(
    await page.evaluate(() => sessionStorage.getItem("meter-token")),
  ).toBeNull();
  await page.route("**/api/v1/**", (route) => {
    const headers = route.request().headers();
    if (headers.authorization === "Bearer " + "a".repeat(43))
      headers.authorization = "Bearer test-only-workspace";
    return route.continue({ headers });
  });
  await file.setInputFiles({
    name: "api-token",
    mimeType: "text/plain",
    buffer: Buffer.from("a".repeat(43)),
  });
  await expect(page.getByText("Connected", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("Connected", { exact: true })).toBeVisible();
});

test("discard interrupted USB setup, delete an existing camera, and reload the current page", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const existing = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Removal meter",
      quantity: "water",
      device: {
        name: "Removal camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  const meter = await existing.json();
  await page.goto("/#/cameras");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Connect").click();
  await expect(
    page.getByRole("heading", { name: "Cameras", level: 1 }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Cameras", level: 1 }),
  ).toBeVisible();

  await button("Overview").click();
  await button("Add meter").click();
  await page
    .getByRole("textbox", { name: "Meter name", exact: true })
    .fill("Interrupted USB camera");
  await button("Continue").click();
  await page.getByText("Set up a new camera over USB").click();
  await button("Continue").click();
  await button("Continue to USB setup").click();
  const firmware = page.getByRole("dialog", {
    name: "Firmware for Interrupted USB camera",
  });
  await firmware.getByRole("button", { name: "Back" }).click();
  await expect(
    page.getByRole("heading", { name: "Choose your camera board" }),
  ).toBeVisible();
  await button("Back").click();
  await button("Back").click();
  await expect(page.getByRole("textbox", { name: "Meter name" })).toHaveValue(
    "Interrupted USB camera",
  );
  await button("Continue").click();
  await button("Continue").click();
  await button("Continue to USB setup").click();
  await firmware.getByRole("button", { name: "Cancel setup" }).click();
  const discard = page.getByRole("dialog", { name: "Discard setup?" });
  await expect(discard).toBeVisible();
  await discard.getByRole("button", { name: "Continue setup" }).click();
  await expect(firmware).toBeVisible();
  await expect(discard).toHaveCount(0);

  await page.route(
    "**/api/v1/devices/*?draft_only=true",
    (route) => route.fulfill({ status: 503, json: { detail: "Try again." } }),
    { times: 1 },
  );
  await firmware.getByRole("button", { name: "Cancel setup" }).click();
  const discardButton = discard.getByRole("button", { name: "Discard setup" });
  await discardButton.click();
  await expect(discard.getByRole("alert")).toContainText(
    "Could not discard setup.",
  );
  await discardButton.click();
  await expect(firmware).toHaveCount(0);
  await expect(discard).toHaveCount(0);
  await expect(
    page.getByText("Camera setup discarded.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Interrupted USB camera" }),
  ).toHaveCount(0);

  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Interrupted USB camera" }),
  ).toHaveCount(0);
  await button("Overview").click();
  await expect(
    page.locator(".usage-card").filter({ hasText: "Interrupted USB camera" }),
  ).toHaveCount(0);
  await page
    .locator(".usage-card")
    .filter({ hasText: "Removal meter" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await button("Meter settings").click();

  await expect(page).toHaveURL(new RegExp(`#/meters/${meter.id}/settings$`));
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Reading areas", exact: true }),
  ).toBeVisible();
  await page.goBack();
  await expect(button("Meter settings")).toBeVisible();
  await page.goForward();
  await expect(
    page.getByRole("heading", { name: "Reading areas", exact: true }),
  ).toBeVisible();

  await button("Cameras").click();
  const oldCard = page
    .locator(".device-row")
    .filter({ hasText: "Removal camera" });
  await oldCard.getByRole("heading", { name: "Removal camera" }).hover();
  await oldCard.getByRole("button", { name: "Edit camera name" }).click();
  await oldCard
    .getByRole("textbox", { name: "Camera name" })
    .fill("Camera to remove");
  await oldCard.getByRole("textbox", { name: "Camera name" }).press("Enter");
  await expect(
    page.getByRole("heading", { name: "Camera to remove" }),
  ).toBeVisible();
  await page.reload();
  const card = page
    .locator(".device-row")
    .filter({ hasText: "Camera to remove" });
  await expect(
    page.getByRole("menuitem", { name: "Delete camera", exact: true }),
  ).toHaveCount(0);
  await card.getByRole("button", { name: "More camera actions" }).click();
  await page
    .getByRole("menuitem", { name: "Delete camera", exact: true })
    .click();
  const remove = page.getByRole("dialog", { name: "Delete Camera to remove?" });
  await expect(
    remove.getByText("Removal meter", { exact: true }),
  ).toBeVisible();
  await remove.getByRole("button", { name: "Cancel" }).click();
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "More camera actions" }).click();
  await page
    .getByRole("menuitem", { name: "Delete camera", exact: true })
    .click();
  await remove
    .getByRole("button", { name: "Delete camera", exact: true })
    .click();
  await expect(card).toHaveCount(0);
  await page.goto(`/#/meters/${meter.id}`);
  await expect(page).toHaveURL(/#\/overview$/);
});

test("closing an existing draft preserves it until the user explicitly saves setup for later", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const draft = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      draft: true,
      name: "Deferred meter",
      quantity: "water",
      device: { board: "esp32cam-ai-thinker", snapshot_url: null },
    },
  });
  const { device_id } = await draft.json();
  await page.goto("/#/cameras");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const camera = page
    .locator(".device-row")
    .filter({ hasText: "Deferred meter" });
  await camera.getByRole("button", { name: "More camera actions" }).click();
  await page.getByRole("menuitem", { name: "Prepare USB firmware" }).click();
  const firmware = page.getByRole("dialog", {
    name: "Firmware for Deferred meter",
  });
  const deletionRequests: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "DELETE") deletionRequests.push(request.url());
  });
  await expect(firmware.getByRole("button", { name: "Back" })).toHaveCount(0);
  await firmware.getByRole("button", { name: "Close dialog" }).click();
  await expect(firmware).toHaveCount(0);
  await expect(
    page.getByRole("dialog", { name: "Discard setup?" }),
  ).toHaveCount(0);
  await expect(camera).toBeVisible();

  await camera.getByRole("button", { name: "More camera actions" }).click();
  await page.getByRole("menuitem", { name: "Connect camera" }).click();
  const connection = page.getByRole("dialog", {
    name: "Connect Deferred meter",
  });
  await connection.getByRole("button", { name: "Stop searching" }).click();
  await connection.getByRole("button", { name: "Close dialog" }).click();
  await expect(connection).toHaveCount(0);
  await expect(
    page.getByRole("dialog", { name: "Discard setup?" }),
  ).toHaveCount(0);
  expect(deletionRequests).toEqual([]);

  await page.reload();
  await expect(camera).toBeVisible();
  expect(
    (await (await page.request.get("/api/v1/devices", { headers })).json())
      .items,
  ).toContainEqual(
    expect.objectContaining({ id: device_id, setup_draft: true }),
  );
  await camera.getByRole("button", { name: "More camera actions" }).click();
  await page.getByRole("menuitem", { name: "Prepare USB firmware" }).click();
  await firmware.getByRole("button", { name: "Keep setup for later" }).click();
  await expect(firmware).toHaveCount(0);
  await page.reload();
  await expect(camera).toBeVisible();

  const devices = await page.request.get("/api/v1/devices", { headers });
  expect((await devices.json()).items).toContainEqual(
    expect.objectContaining({ id: device_id, setup_draft: false }),
  );
});

test("USB installation stops after the active flash command and permits retry", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const draft = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      draft: true,
      name: "USB recovery test",
      quantity: "water",
      device: { board: "esp32cam-ai-thinker", snapshot_url: null },
    },
  });
  const { device_id } = await draft.json();
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "serial", {
      configurable: true,
      value: { requestPort: async () => ({}) },
    });
  });
  await page.route(`**/devices/${device_id}/firmware`, (route) =>
    route.fulfill({
      json: {
        state: "ready",
        available: true,
        chip: "ESP32",
        flash_mb: 4,
        image_header: 4096,
        build_id: "usb-demo",
        version: "0.1.0",
      },
    }),
  );
  const image = Buffer.alloc(65537);
  image[4096] = 0xe9;
  await page.route("**/firmware/usb-demo/factory", (route) =>
    route.fulfill({ contentType: "application/octet-stream", body: image }),
  );
  await page.route("**/assets/lib-*.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: `
        window.flashCommands = [];
        export class Transport {
          async disconnect() { window.flashCommands.push("disconnect"); }
        }
        export class ESPLoader {
          chip = { CHIP_NAME: "ESP32" };
          async main() { return "ESP32"; }
          async getFlashSize() { return 4096; }
          async checkCommand(name) {
            window.flashCommands.push(name);
            if (name === "erase") await new Promise(resolve => { window.finishErase = resolve; });
            return 0;
          }
          async writeFlash() {
            await this.checkCommand("erase");
            await this.checkCommand("write");
          }
        }
      `,
    }),
  );
  await page.goto("/#/cameras");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page
    .locator(".device-row")
    .filter({ hasText: "USB recovery test" })
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Prepare USB firmware" }).click();
  const firmware = page.getByRole("dialog", {
    name: "Firmware for USB recovery test",
  });
  await firmware.getByRole("button", { name: "Continue", exact: true }).click();
  const flash = firmware.getByRole("button", { name: "Flash via USB" });
  page.once("dialog", (confirmation) => confirmation.accept());
  await flash.click();
  const commands = () =>
    page.evaluate(
      () => (window as unknown as { flashCommands: string[] }).flashCommands,
    );
  await expect.poll(commands).toEqual(["erase"]);

  const cancel = firmware.getByRole("button", {
    name: "Cancel USB installation",
    exact: true,
  });
  const confirmation = page.getByRole("dialog", {
    name: "Cancel USB installation?",
  });
  await cancel.click();
  await confirmation
    .getByRole("button", { name: "Continue installation" })
    .click();
  await expect.poll(commands).toEqual(["erase"]);
  await cancel.click();
  await confirmation
    .getByRole("button", { name: "Cancel USB installation", exact: true })
    .click();
  await expect(firmware.getByText("Stopping USB installation…")).toBeVisible();
  await expect.poll(commands).toEqual(["erase"]);
  await page.evaluate(() =>
    (window as unknown as { finishErase: () => void }).finishErase(),
  );
  await expect(firmware.getByRole("alert")).toContainText(
    "Install the firmware again over USB",
  );
  await expect.poll(commands).toEqual(["erase", "disconnect"]);
  await expect(flash).toBeEnabled();
});

test("generic meters accept suggested or custom cumulative units", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  await page
    .getByRole("button", { name: "Add meter", exact: true })
    .first()
    .click();
  const dialog = page.getByRole("dialog");
  const meterType = dialog.getByRole("radiogroup", { name: "Meter type" });
  await meterType.getByText("Generic meter", { exact: true }).click();
  const name = dialog.getByRole("textbox", { name: "Meter name" });
  await expect(name).toHaveValue("Meter");
  await expect(dialog.getByText(/cumulative numeric totals/)).toBeVisible();
  const unit = dialog.getByRole("button", { name: /Unit/ });
  await expect(unit).toContainText("L");
  await unit.click();
  await page.getByRole("option", { name: "h", exact: true }).click();
  await expect(unit).toContainText("h");
  await unit.click();
  await page.getByRole("option", { name: "Custom", exact: true }).click();
  const custom = dialog.getByRole("textbox", { name: "Custom unit" });
  await expect(custom).toBeVisible();
  await custom.fill("   ");
  await dialog.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "Enter a unit between 1 and 32 characters",
  );
  await custom.fill("cycles");
  const next = dialog.getByRole("button", { name: "Continue", exact: true });
  await next.click();
  await dialog.getByRole("button", { name: "Back", exact: true }).click();
  await expect(custom).toHaveValue("cycles");
  await next.click();
  await dialog.getByText("Network camera", { exact: true }).click();
  await next.click();
  const submitted = page.waitForRequest(
    (request) =>
      request.url().endsWith("/api/v1/setup") && request.method() === "POST",
  );
  await dialog
    .getByLabel("JPEG image URL")
    .fill("http://192.168.10.12/snapshot.jpg");
  await dialog.getByRole("button", { name: "Create meter" }).click();
  expect((await submitted).postDataJSON()).toMatchObject({
    quantity: "generic",
    unit: "cycles",
  });
  await expect(dialog).toHaveCount(0);
});

test("create a generic meter without a unit", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  await page
    .getByRole("button", { name: "Add meter", exact: true })
    .first()
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("Generic meter", { exact: true }).click();
  await dialog.getByRole("button", { name: /Unit/ }).click();
  await page.getByRole("option", { name: "No unit", exact: true }).click();
  const next = dialog.getByRole("button", { name: "Continue", exact: true });
  await next.click();
  await dialog.getByText("Network camera", { exact: true }).click();
  await next.click();
  const created = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/setup") && r.request().method() === "POST",
  );
  await dialog
    .getByLabel("JPEG image URL")
    .fill("http://192.168.10.12/snapshot.jpg");
  await dialog.getByRole("button", { name: "Create meter" }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  expect(await response.json()).toMatchObject({
    quantity: "generic",
    unit: "",
  });
});
