import { expect, test, type Locator, type Page } from "@playwright/test";
import { readEveryArea } from "./photo-fixture";
import type { components } from "../src/generated-api";

type Capture = components["schemas"]["CaptureOut"];
type Device = components["schemas"]["DeviceOut"];
type Region = components["schemas"]["Region"];
const headers = { Authorization: "Bearer test-only-workspace" };
const photoDate = "2026-01-15T11:00:00Z";

async function useGermanFixture(page: Page) {
  await page.clock.setFixedTime(new Date("2026-01-15T12:00:00Z"));
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
}

async function captureReference(section: Locator, name: string) {
  if (process.platform !== "linux") return;
  const page = section.page();
  await page.mouse.move(0, 0);
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await section.evaluate((element) =>
    element.scrollIntoView({ block: "center" }),
  );
  await expect(section).toHaveScreenshot(name, { maxDiffPixelRatio: 0.005 });
}

async function seedLightEditor(page: Page) {
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Wasserzähler",
      quantity: "water",
      device: {
        name: "Zählerkamera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}`;
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 240;
    canvas.height = 140;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#d2d2ce";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#253039";
    ctx.beginPath();
    ctx.roundRect(24, 21, 192, 106, 12);
    ctx.fill();
    ctx.fillStyle = "#f4f3e8";
    ctx.fillRect(34, 32, 113, 43);
    ctx.font = "27px sans-serif";
    ctx.fillStyle = "#242321";
    for (const [index, digit] of [2, 5, 6].entries()) {
      ctx.fillText(String(digit), 41 + index * 29, 62);
    }
    ctx.fillStyle = "#f3f0e2";
    ctx.beginPath();
    ctx.arc(178, 98, 25, 0, 2 * Math.PI);
    ctx.fill();
    ctx.strokeStyle = "#33342f";
    ctx.lineWidth = 1.6;
    for (let tick = 0; tick < 10; tick++) {
      const a = (tick * Math.PI) / 5;
      ctx.beginPath();
      ctx.moveTo(178 + 18 * Math.sin(a), 98 - 18 * Math.cos(a));
      ctx.lineTo(178 + 23 * Math.sin(a), 98 - 23 * Math.cos(a));
      ctx.stroke();
    }
    ctx.strokeStyle = "#be322d";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(178, 98);
    ctx.lineTo(190, 84);
    ctx.stroke();
    ctx.fillStyle = "#be322d";
    ctx.beginPath();
    ctx.arc(178, 98, 3, 0, 2 * Math.PI);
    ctx.fill();
    return canvas.toDataURL("image/jpeg", 0.95).split(",")[1];
  });
  const uploaded = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: Buffer.from(jpeg, "base64"),
  });
  expect(uploaded.ok()).toBe(true);
  const capture: Capture = await uploaded.json();
  const regions: Region[] = [2, 1, 0].map((place, index) => ({
    id: `number-${place}`,
    label: `Stelle ${index + 1}`,
    kind: "digit",
    decimal_place: place,
    x: 38 + index * 29,
    y: 35,
    width: 25,
    height: 34,
    zero_degrees: 0,
    clockwise: true,
  }));
  regions.push({
    id: "dial-tenths",
    label: "Rundskala",
    kind: "dial",
    decimal_place: -1,
    x: 151,
    y: 71,
    width: 54,
    height: 54,
    zero_degrees: 0,
    clockwise: true,
  });
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: { expected_revision: 0, reference_capture_id: capture.id, regions },
  });
  expect(saved.ok()).toBe(true);
  // The photo is recent, so the settings do not take another one.
  await page.clock.setFixedTime(new Date(photoDate));
  await page.route(`**${path}/captures?*`, async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    const json = await response.json();
    json.items = json.items.map((item: Capture) => ({
      ...item,
      created_at: photoDate,
    }));
    return route.fulfill({ response, json });
  });
  await page.route(`**${path}/profile`, async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    const json = await response.json();
    json.reference.created_at = photoDate;
    return route.fulfill({ response, json });
  });
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    const json = await response.json();
    Object.assign(
      json.items.find((device: Device) => device.id === meter.device_id),
      {
        native_host: "192.168.10.2",
        autonomous_capture: true,
        dimmable: true,
      },
    );
    return route.fulfill({ response, json });
  });
  await page.route("**/api/v1/devices/reachability", (route) =>
    route.fulfill({ json: { [meter.device_id]: "online" } }),
  );
  await page.route(`**/devices/${meter.device_id}/photo-settings`, (route) =>
    route.fulfill({
      json: {
        flash: 80,
        brightness: 110,
        contrast: 95,
        sharpness: 125,
        exposure_mode: "auto",
        exposure_value: 400,
        sensor_gain: -1,
        exposure_compensation: 1,
        light_settle_ms: 750,
      },
    }),
  );
  await readEveryArea(page);
  await page.goto(`/#/meters/${meter.id}/settings`);
  return { meter, capture };
}

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 900 },
]) {
  test.describe(`Meter visual layout at ${viewport.width}px`, () => {
    test.use({
      viewport,
      locale: "de-DE",
      timezoneId: "Europe/Berlin",
      colorScheme: "light",
      deviceScaleFactor: 1,
    });

    test("light and picture editor shows saved overlays, controls and rotation", async ({
      page,
    }) => {
      await useGermanFixture(page);
      const fixture = await seedLightEditor(page);
      const grid = page.locator(".meter-editor .calibration-grid");
      const photoPanel = grid.locator(".image-panel");
      const inspector = grid.locator(".camera-inspector");
      const photo = photoPanel.locator(".image-stage img");
      const frames = photoPanel.locator(".roi-box");
      const rotate = grid.getByRole("button", {
        name: "Foto 90° im Uhrzeigersinn drehen",
        exact: true,
      });
      const fine = grid.getByLabel("Fein drehen");
      await grid
        .getByRole("button", { name: "Licht und Bild", exact: true })
        .click();
      await expect(photo).toBeVisible();
      await expect(photoPanel.locator(".reference-head")).toHaveAttribute(
        "data-capture-id",
        fixture.capture.id,
      );
      await expect(frames).toHaveCount(4);
      await expect(photoPanel.locator(".roi-box.dial-frame")).toHaveCount(1);
      await expect(photoPanel.locator(".roi-resize, .roi-zero")).toHaveCount(0);
      await expect(rotate).toBeEnabled();
      await expect(fine).toBeVisible();
      await expect(
        photoPanel.getByRole("button", {
          name: "Neues Kamerafoto aufnehmen",
          exact: true,
        }),
      ).toBeVisible();
      const bar = (await photoPanel.locator(".reference-head").boundingBox())!;
      const image = (await photoPanel.locator(".image-stage").boundingBox())!;
      expect(image.y - bar.y - bar.height).toBeCloseTo(14.4, 1);
      expect(Math.abs(bar.x - image.x)).toBeLessThan(1);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
      const photoBox = (await photoPanel.boundingBox())!;
      const inspectorBox = (await inspector.boundingBox())!;
      if (viewport.width === 1280) {
        expect(Math.abs(photoBox.y - inspectorBox.y)).toBeLessThan(1);
        expect(inspectorBox.x).toBeGreaterThanOrEqual(
          photoBox.x + photoBox.width - 1,
        );
        await captureReference(
          grid,
          `meter-light-editor-${viewport.width}.png`,
        );
      } else {
        expect(Math.abs(photoBox.x - inspectorBox.x)).toBeLessThan(1);
        expect(inspectorBox.y).toBeGreaterThanOrEqual(
          photoBox.y + photoBox.height - 1,
        );
        await captureReference(
          photoPanel,
          `meter-light-photo-${viewport.width}.png`,
        );
        await captureReference(
          inspector,
          `meter-light-controls-${viewport.width}.png`,
        );
      }
      await rotate.click();
      await expect(
        photoPanel.locator(".photo-orientation output").first(),
      ).toHaveText("90°");
      await expect
        .poll(() =>
          photo.evaluate((img: HTMLImageElement) => [
            img.naturalWidth,
            img.naturalHeight,
          ]),
        )
        .toEqual([140, 240]);
      await expect(frames).toHaveCount(4);
      await expect(photoPanel.locator(".roi-box.dial-frame")).toHaveCount(1);
      await expect(photoPanel.locator(".roi-resize, .roi-zero")).toHaveCount(0);
      await expect(
        page.getByRole("button", {
          name: "Einstellungen speichern",
          exact: true,
        }),
      ).toBeEnabled();
      await captureReference(
        viewport.width === 1280 ? grid : photoPanel,
        `meter-light-rotated-${viewport.width}.png`,
      );
    });

    test("meter setup keeps choice cards and their selected states visible", async ({
      page,
    }) => {
      await useGermanFixture(page);
      // The setup references always represent the first meter on a fresh instance.
      await page.route("**/api/v1/meters", (route) =>
        route.fulfill({ json: { items: [] } }),
      );
      await page.route("**/api/v1/devices", (route) =>
        route.fulfill({ json: { items: [] } }),
      );
      await page.goto("/");
      await page
        .getByRole("button", { name: "Zähler hinzufügen", exact: true })
        .first()
        .click();
      const dialog = page.getByRole("dialog");
      const surface = page.locator(".setup-modal");
      const next = dialog.getByRole("button", { name: "Weiter", exact: true });
      const group = dialog.getByRole("radiogroup");
      await expect(group.getByRole("radio")).toHaveCount(5);
      await expect(group.getByRole("radio").first()).toBeChecked();
      await expect(
        dialog.getByRole("textbox", { name: "Zählername" }),
      ).toHaveValue("Wasserzähler");
      await captureReference(
        surface,
        `meter-setup-quantity-${viewport.width}.png`,
      );
      await next.click();
      await expect(group.getByRole("radio")).toHaveCount(3);
      await expect(group.getByRole("radio").first()).toBeChecked();
      await captureReference(
        surface,
        `meter-setup-source-${viewport.width}.png`,
      );
      await next.click();
      await expect(
        dialog.getByRole("heading", { name: "Welche Platine hast du?" }),
      ).toBeVisible();
      await expect(group.getByRole("radio")).toHaveCount(3);
      await expect(group.getByRole("radio").first()).toBeChecked();
      await dialog
        .locator(".board-photo")
        .evaluateAll((images) =>
          Promise.all(
            images.map((image) => (image as HTMLImageElement).decode()),
          ),
        );
      await captureReference(
        surface,
        `meter-setup-board-${viewport.width}.png`,
      );
      const box = (await surface.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(viewport.width + 1);
    });
  });
}
