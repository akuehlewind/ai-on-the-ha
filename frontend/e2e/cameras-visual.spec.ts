import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import type { components } from "../src/generated-api";

type Device = components["schemas"]["DeviceOut"];
type Meter = components["schemas"]["MeterOut"];
type UpdatePlan = components["schemas"]["UpdateInfo"];

const createdAt = "2026-07-14T09:30:00Z";
const devices: Device[] = [
  {
    id: "camera-current",
    name: "Wasserzähler Keller",
    native_host: "192.168.10.11",
    firmware_version: "0.1.0-alpha.2",
    update_available: false,
  },
  {
    id: "camera-update",
    name: "Gaszähler Hausanschluss",
    native_host: "192.168.10.12",
    firmware_version: "0.1.0-alpha.1",
    update_available: true,
  },
  {
    id: "camera-unverified",
    name: "Stromzähler Garage",
    native_host: null,
    firmware_version: null,
    update_available: false,
  },
].map((device) => ({
  ...device,
  board: "esp32cam-ai-thinker",
  snapshot_url: null,
  created_at: createdAt,
  checked_at: null,
  assigned_meter_count: 1,
  setup_draft: false,
  dimmable: false,
  autonomous_capture: false,
}));

const meters: Meter[] = devices.map((device, index) => ({
  id: "meter-" + index,
  name: ["Wasser Keller", "Gas Hausanschluss", "Strom Garage"][index],
  device_id: device.id,
  quantity: ["water", "gas", "energy"][index],
  unit: index === 2 ? "kWh" : "m³",
  interval_seconds: 900,
  enabled: true,
  profile_revision: 0,
  baseline_value: null,
  baseline_at: null,
  last_capture_id: index === 0 ? "fixture-photo" : null,
  last_capture_at: index === 0 ? createdAt : null,
  capture_count: index === 0 ? 1 : 0,
  camera_calibration_required: false,
  max_increase_per_hour: "10",
}));

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 900 },
]) {
  test.describe(`Camera list at ${viewport.width}px`, () => {
    test.use({
      viewport,
      locale: "de-DE",
      timezoneId: "Europe/Berlin",
      colorScheme: "light",
    });

    test("camera cards and their firmware footers", async ({ page }) => {
      await page.route("**/api/v1/devices", (route) =>
        route.fulfill({ json: { items: devices } }),
      );
      await page.route("**/api/v1/meters", (route) =>
        route.fulfill({ json: { items: meters } }),
      );
      await page.route("**/api/v1/meters/*/captures?*", (route) =>
        route.fulfill({ json: { items: [] } }),
      );
      await page.route("**/api/v1/devices/reachability", (route) =>
        route.fulfill({
          json: {
            "camera-current": "online",
            "camera-update": "offline",
          },
        }),
      );
      await page.route("**/api/v1/devices/*/updates", (route) => {
        const plan: UpdatePlan = {
          available: true,
          target: "0.1.0-alpha.2",
          time: "03:00",
          zone: "Europe/Berlin",
          enabled: route.request().url().includes("camera-current"),
          saved: true,
          result: null,
          attempted: null,
        };
        return route.fulfill({ json: plan });
      });
      await page.route("**/captures/fixture-photo/thumbnail?*", (route) =>
        route.fulfill({
          path: fileURLToPath(
            new URL(
              "../../tests/fixtures/printed-meter-face.png",
              import.meta.url,
            ),
          ),
          contentType: "image/png",
        }),
      );
      await page.addInitScript(() => {
        sessionStorage.setItem("meter-token", "test-only-workspace");
        localStorage.setItem("meter-language", "de");
      });
      await page.goto("/#/cameras");
      const list = page.locator(".camera-list");
      const cards = list.locator(".device-row");
      await expect(cards).toHaveCount(3);
      await expect(cards.nth(0).locator(".firmware-strip-version")).toHaveText(
        "Firmware aktuell",
      );
      await expect(cards.nth(1).locator(".firmware-strip-version")).toHaveText(
        "Firmware-Update verfügbar",
      );
      await expect(cards.nth(2).locator(".firmware-strip-version")).toHaveText(
        "Firmware nicht verifiziert",
      );
      const card = cards.first();
      const bounds = async (selector: string) =>
        (await card.locator(selector).boundingBox())!;
      const status = await bounds(".camera-ip-badge");
      const menu = await bounds(".overflow-trigger");
      expect(status.height).toBe(menu.height);
      expect(status.y).toBe(menu.y);
      const metadata = await bounds(".camera-metadata");
      expect(metadata.x + metadata.width).toBeCloseTo(menu.x + menu.width, 0);
      expect(metadata.y).toBeGreaterThanOrEqual(menu.y + menu.height);
      expect(
        await card.locator(".camera-capture-date").evaluate((element) => {
          const range = document.createRange();
          range.selectNodeContents(element);
          return new Set(
            Array.from(range.getClientRects(), (rect) => Math.round(rect.top)),
          ).size;
        }),
      ).toBe(1);
      const unknown = cards.nth(2).locator(".camera-ip-badge");
      await expect(unknown).toHaveAttribute("title", "IP-Status unbekannt");
      await expect(unknown).toHaveCSS("white-space", "nowrap");
      expect((await unknown.boundingBox())!.height).toBe(menu.height);
      await expect(cards.nth(0).getByRole("switch")).toBeChecked();
      await expect(
        cards.nth(1).locator(".firmware-update-button"),
      ).toBeVisible();
      await expect(cards.nth(1).getByRole("switch")).toBeVisible();
      await expect(cards.nth(2).getByRole("switch")).toHaveCount(0);
      await expect(cards.nth(0).locator(".camera-ip-badge")).toHaveText(
        "Online",
      );
      await expect(cards.nth(1).locator(".camera-ip-badge")).toHaveText(
        "Offline",
      );
      await expect
        .poll(() =>
          cards
            .nth(0)
            .locator("img")
            .evaluate((image: HTMLImageElement) => image.naturalWidth),
        )
        .toBeGreaterThan(0);
      await expect
        .poll(() =>
          cards
            .locator(".camera-firmware-footer")
            .evaluateAll(
              (footers) =>
                new Set(
                  footers.map(
                    (footer) => footer.getBoundingClientRect().height,
                  ),
                ).size,
            ),
        )
        .toBe(viewport.width > 600 ? 1 : 2);
      expect(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth -
            document.documentElement.clientWidth,
        ),
      ).toBeLessThanOrEqual(0);
      if (process.platform === "linux") {
        // Keep the fixed navigation outside the captured component.
        await page.addStyleTag({ content: ".sidebar { visibility: hidden; }" });
        await list.evaluate((element) =>
          element.scrollIntoView({ block: "center" }),
        );
        await expect(list).toHaveScreenshot(
          `camera-list-${viewport.width}.png`,
          { maxDiffPixelRatio: 0.005 },
        );
      }
    });
  });
}
