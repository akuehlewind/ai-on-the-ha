import { expect, test, type Page, type Locator } from "@playwright/test";
import type { components } from "../src/generated-api";

type Schema = components["schemas"];
const headers = { Authorization: "Bearer test-only-workspace" };
const captureTime = "2026-01-15T10:42:00Z";
const currentValue = "125.6";

async function createMeter(page: Page, name: string, quantity: string) {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name,
      quantity,
      device: {
        name: name + "kamera",
        board: "esp32cam-ai-thinker",
        snapshot_url:
          quantity === "water" ? "http://192.168.10.8/image.jpg" : null,
      },
    },
  });
  expect(response.ok()).toBe(true);
  return response.json();
}

async function fixturePhoto(page: Page) {
  return Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 640;
      canvas.height = 400;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "#b3b0a7";
      ctx.fillRect(0, 0, 640, 400);
      ctx.fillStyle = "#686b67";
      ctx.beginPath();
      ctx.ellipse(320, 200, 307, 193, 0, 0, 2 * Math.PI);
      ctx.fill();
      ctx.fillStyle = "#e4e0ce";
      ctx.beginPath();
      ctx.ellipse(320, 200, 285, 172, 0, 0, 2 * Math.PI);
      ctx.fill();
      ctx.fillStyle = "#202421";
      ctx.fillRect(102, 150, 296, 94);
      ctx.font = "64px sans-serif";
      ctx.textAlign = "center";
      [..."0125"].forEach((digit, index) => {
        const x = 119 + 69 * index;
        ctx.fillStyle = "#e8e4d7";
        ctx.fillRect(x, 164, 56, 68);
        ctx.fillStyle = "#242520";
        ctx.fillText(digit, x + 28, 220);
      });
      ctx.fillStyle = "#242520";
      ctx.font = "26px sans-serif";
      ctx.fillText("m³", 250, 286);
      ctx.beginPath();
      ctx.arc(478, 219, 47, 0, 2 * Math.PI);
      ctx.strokeStyle = "#555750";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.font = "12px sans-serif";
      for (let index = 0; index < 10; index++) {
        const angle = (index * Math.PI) / 5 - Math.PI / 2;
        ctx.fillText(
          String(index),
          478 + 33 * Math.cos(angle),
          222 + 33 * Math.sin(angle),
        );
      }
      ctx.strokeStyle = "#a8342c";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(478, 219);
      ctx.lineTo(458, 242);
      ctx.stroke();
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
}

async function openFixture(page: Page) {
  const water = await createMeter(page, "Wasserzähler", "water");
  const gas = await createMeter(page, "Gaszähler", "gas");
  const path = `/api/v1/meters/${water.id}`;
  const photo = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: await fixturePhoto(page),
  });
  expect(photo.ok()).toBe(true);
  const capture = await photo.json();
  const regions: Schema["Region"][] = [
    ...Array.from({ length: 4 }, (_, index) => ({
      id: `digit-${index}`,
      label: `Stelle ${index + 1}`,
      kind: "digit" as const,
      decimal_place: 3 - index,
      x: 119 + 69 * index,
      y: 164,
      width: 56,
      height: 68,
      clockwise: true,
      zero_degrees: 0,
    })),
    {
      id: "dial",
      label: "Zeiger",
      kind: "dial",
      decimal_place: -1,
      x: 431,
      y: 172,
      width: 94,
      height: 94,
      clockwise: true,
      zero_degrees: 0,
    },
  ];
  const profile = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: capture.id,
      regions,
    },
  });
  expect(profile.ok()).toBe(true);
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    const data: Schema["MeterList"] = await response.json();
    await route.fulfill({
      response,
      json: {
        items: [water.id, gas.id].map((id) => {
          const meter = data.items.find((meter) => meter.id === id)!;
          return id === water.id
            ? {
                ...meter,
                name: "Wasserzähler",
                baseline_id: "confirmed-reading-0",
                baseline_value: currentValue,
                baseline_at: captureTime,
                last_capture_at: captureTime,
                latest_analysis: "confirmed",
              }
            : { ...meter, name: "Gaszähler" };
        }),
      },
    });
  });
  const hourly = [
    null,
    null,
    null,
    null,
    null,
    "0.03",
    "0.09",
    "0.02",
    "0.06",
    "0.04",
    null,
    "0.12",
    "0.01",
    "0.05",
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null,
  ];
  const midnight = Date.parse("2026-01-14T23:00:00Z") / 1000;
  await page.route("**/usage?*", (route) => {
    const isWater = route.request().url().includes(water.id);
    const usage: Schema["Usage"] = {
      amount: isWater ? "0.42" : null,
      buckets: hourly.map((amount, index) => ({
        start: midnight + index * 3600,
        end: midnight + (index + 1) * 3600,
        amount: isWater ? amount : null,
      })),
    };
    return route.fulfill({ json: usage });
  });
  await page.route(`**${path}/baseline-history?*`, (route) => {
    const history: Schema["BaselineGroupList"] = {
      items: [currentValue, "125.54", "125.42"].map((value, index) => {
        const entry: Schema["BaselineOut"] = {
          id: `confirmed-reading-${index}`,
          meter_id: water.id,
          value,
          reason: "Test fixture",
          created_at: [
            captureTime,
            "2026-01-15T09:30:00Z",
            "2026-01-15T06:00:00Z",
          ][index],
        };
        return {
          latest: entry,
          earliest: entry,
          earliest_at: entry.created_at,
          count: 1,
          notes: [],
        };
      }),
      total: 3,
    };
    return route.fulfill({ json: history });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto("/#/overview");
}

async function expectMeterLayout(detail: Locator, twoColumns: boolean) {
  const parts = await detail.evaluate((grid) =>
    [".consumption", ".current-reading", ".latest-meter-photo", ".logbook"].map(
      (selector) => {
        const box = grid.querySelector(selector)!.getBoundingClientRect();
        return { left: box.left, top: box.top, bottom: box.bottom };
      },
    ),
  );
  const [chart, current, photo, readings] = parts;
  if (twoColumns) {
    expect(current.left).toBeGreaterThan(chart.left);
    expect(current.top).toBe(chart.top);
    expect(readings.left).toBe(chart.left);
    // The gap stays the same however tall the side column is.
    expect(readings.top - chart.bottom).toBeCloseTo(
      photo.top - current.bottom,
      0,
    );
    return;
  }
  for (const [index, part] of parts.slice(1).entries()) {
    expect(part.left).toBe(chart.left);
    expect(part.top).toBeGreaterThan(parts[index].bottom);
  }
}

async function compareView(page: Page, name: string) {
  await page.mouse.move(0, 0);
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  if (process.platform === "linux")
    await expect(page).toHaveScreenshot(name, {
      maxDiffPixelRatio: 0.005,
    });
}

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 900 },
]) {
  test.describe(`Meter visual references at ${viewport.width}px`, () => {
    test.use({
      viewport,
      locale: "de-DE",
      timezoneId: "Europe/Berlin",
      colorScheme: "light",
      deviceScaleFactor: 1,
    });
    test("renders overview, detail, and reading frames", async ({ page }) => {
      await page.clock.setFixedTime(new Date("2026-01-15T12:00:00Z"));
      await openFixture(page);
      await expect(
        page.getByRole("heading", { name: "Übersicht" }),
      ).toBeVisible();
      const waterCard = page
        .locator(".usage-card")
        .filter({ hasText: "Wasserzähler" });
      await expect(waterCard.locator(".usage-amount")).toContainText("0,42");
      await expect(page.getByText("Noch keine Verbrauchsdaten")).toBeVisible();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
      await compareView(page, `overview-${viewport.width}.png`);
      if (viewport.width === 375) {
        await page.evaluate(() =>
          window.scrollTo(0, document.documentElement.scrollHeight),
        );
        await compareView(page, `overview-lower-${viewport.width}.png`);
        await page.evaluate(() => window.scrollTo(0, 0));
      }
      await waterCard.getByRole("button", { name: "Zähler öffnen" }).click();
      await expect(
        page.getByRole("heading", { name: "Wasserzähler", level: 1 }),
      ).toBeVisible();
      const more = page.getByRole("button", { name: "Weitere Zähleraktionen" });
      const settings = page.getByRole("button", {
        name: "Zählereinstellungen",
        exact: true,
      });
      const moreBox = (await more.boundingBox())!;
      const settingsBox = (await settings.boundingBox())!;
      expect(moreBox.height).toBe(settingsBox.height);
      expect(moreBox.width).toBe(moreBox.height);
      expect(moreBox.y).toBe(settingsBox.y);
      for (const property of [
        "color",
        "background-color",
        "border-top-color",
      ]) {
        await expect(more).toHaveCSS(
          property,
          await settings.evaluate(
            (button, p) => getComputedStyle(button).getPropertyValue(p),
            property,
          ),
        );
      }
      const detail = page.locator(".dashboard-grid.usage");
      await expect(detail.locator(".usage-amount")).toContainText("0,42");
      const rows = detail.locator(".reading-history-row");
      await expect(rows).toHaveCount(3);
      await expect(rows.first()).toHaveCSS("border-top-width", "0px");
      await expect(rows.nth(1)).toHaveCSS("border-top-width", "1px");
      await expect(rows.last()).toHaveCSS("border-bottom-width", "0px");
      await expect(
        detail.locator(".reading-history-row").first(),
      ).toContainText("125,6");
      const card = detail.locator(".latest-meter-photo");
      await expect(
        card.getByRole("img", { name: "Neuestes Zählerfoto" }),
      ).toBeVisible();
      await expect(card.locator(".reading-photo-areas rect")).toHaveCount(4);
      await expect(card.locator(".reading-photo-areas ellipse")).toHaveCount(1);
      await expect(card.locator("time")).toHaveAttribute(
        "datetime",
        captureTime,
      );
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
      await page.evaluate(async () => {
        await document.fonts.ready;
        await document
          .querySelector<HTMLImageElement>(".latest-meter-photo img")!
          .decode();
        window.scrollTo({ top: 0, behavior: "instant" });
      });
      await expectMeterLayout(detail, viewport.width > 738);
      await compareView(page, `meter-detail-${viewport.width}.png`);
      if (viewport.width === 375) {
        await card.evaluate((photo) =>
          photo.scrollIntoView({ block: "center", behavior: "instant" }),
        );
        await compareView(page, `meter-detail-photo-${viewport.width}.png`);
        for (const width of [700, 800]) {
          await page.setViewportSize({ width, height: 900 });
          await expectMeterLayout(detail, width > 738);
        }
      }
    });
  });
}
