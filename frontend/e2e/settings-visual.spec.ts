import { expect, test } from "@playwright/test";
import type { components } from "../src/generated-api";

type Broker = components["schemas"]["BrokerStatus"];
type Preferences = components["schemas"]["GlobalUpdateInfo"];
type Storage = components["schemas"]["StorageOut"];
type Collection = components["schemas"]["PhotoCollectionOut"];

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 900 },
]) {
  test.describe(`Workspace settings at ${viewport.width}px`, () => {
    test.use({
      viewport,
      locale: "de-DE",
      timezoneId: "Europe/Berlin",
      colorScheme: "light",
    });

    for (const enabled of [true, false]) {
      test(`MQTT ${enabled ? "enabled" : "disabled"}, update schedule and Wi-Fi`, async ({
        page,
      }) => {
        const broker: Broker = {
          host: "mqtt.example",
          port: 8883,
          username: "zaehler",
          tls: true,
          enabled,
          password_set: true,
          configured: enabled,
          editable: true,
          source: "standalone",
        };
        const preferences: Preferences = {
          time: "03:00",
          zone: "Europe/Berlin",
          saved: true,
          ssid: "Hausnetz",
          legacy_saved: 0,
        };
        const storage: Storage = {
          capture_count: 24,
          artifact_bytes: 5347738,
          keep_per_meter: 3,
          editable: true,
        };
        const collection: Collection = {
          active: enabled,
          until: enabled ? "2026-01-22T12:00:00Z" : null,
          deleted_at: null,
          photo_count: enabled ? 112 : 0,
          photo_bytes: enabled ? 17406361 : 0,
          full: false,
        };
        await page.route("**/api/v1/photo-collection", (route) =>
          route.fulfill({ json: collection }),
        );
        await page.route("**/api/v1/devices", (route) =>
          route.fulfill({ json: { items: [] } }),
        );
        await page.route("**/api/v1/meters", (route) =>
          route.fulfill({ json: { items: [] } }),
        );
        await page.route("**/api/v1/settings/mqtt", (route) =>
          route.fulfill({ json: broker }),
        );
        await page.route("**/api/v1/update-settings", (route) =>
          route.fulfill({ json: preferences }),
        );
        await page.route("**/api/v1/storage", (route) =>
          route.fulfill({ json: storage }),
        );
        await page.addInitScript(() => {
          sessionStorage.setItem("meter-token", "test-only-workspace");
          localStorage.setItem("meter-language", "de");
        });
        await page.goto("/#/settings");
        const settings = page.locator(".workspace-settings");
        const mqtt = settings.locator(".mqtt-settings");
        const toggle = mqtt.getByRole("switch");
        if (enabled) {
          await expect(toggle).toBeChecked();
          await expect(mqtt.getByLabel("Broker-Adresse")).toHaveValue(
            "mqtt.example",
          );
          await expect(
            mqtt.getByRole("button", { name: "Verbindung testen" }),
          ).toBeEnabled();
        } else {
          await expect(toggle).not.toBeChecked();
          await expect(mqtt.locator("form")).toHaveCount(0);
        }
        await expect(settings.getByLabel("Täglich um")).toHaveValue("03:00");
        await expect(settings.getByLabel("Zeitzone")).toHaveValue(
          "Europe/Berlin",
        );
        await expect(settings.getByLabel("WLAN-Name")).toHaveValue("Hausnetz");
        await expect(settings.getByLabel("WLAN-Passwort")).toHaveAttribute(
          "placeholder",
          "****",
        );
        // The menu stays in the top right corner of its card.
        const network = settings.locator(".firmware-network");
        const menu = await network
          .getByRole("button", { name: "WLAN-Aktionen" })
          .boundingBox();
        const title = await network.getByRole("heading").boundingBox();
        const field = await network.getByLabel("WLAN-Passwort").boundingBox();
        expect(Math.abs(menu!.y - title!.y)).toBeLessThan(8);
        expect(
          Math.abs(menu!.x + menu!.width - field!.x - field!.width),
        ).toBeLessThan(20);
        await expect(settings.locator(".photo-storage")).toContainText("24");
        // Diagnostics stay available before the first camera exists.
        await expect(
          settings.getByRole("button", {
            name: "Diagnosedaten herunterladen",
            exact: true,
          }),
        ).toBeEnabled();
        const collecting = settings.locator(".photo-collection");
        if (enabled) {
          await expect(collecting.getByRole("switch")).toBeChecked();
          await expect(collecting).toContainText("112 Fotos · 16,6 MB");
        } else {
          await expect(collecting.getByRole("switch")).toBeEnabled();
        }
        expect(
          await page.evaluate(
            () =>
              document.documentElement.scrollWidth -
              document.documentElement.clientWidth,
          ),
        ).toBeLessThanOrEqual(0);
        if (process.platform === "linux") {
          // Keep the fixed navigation outside the captured component.
          await page.addStyleTag({
            content: ".sidebar { visibility: hidden; }",
          });
          await settings.evaluate((element) =>
            element.scrollIntoView({ block: "start" }),
          );
          await expect(settings).toHaveScreenshot(
            `settings-mqtt-${enabled ? "enabled" : "disabled"}-${viewport.width}.png`,
            { maxDiffPixelRatio: 0.005 },
          );
        }
      });
    }
  });
}
