import { expect, test, type Locator, type Page } from "@playwright/test";
import { answerPhotos } from "./photo-fixture";
import type { components } from "../src/generated-api";

type Region = components["schemas"]["Region"];
type Preview = components["schemas"]["PreviewOut"];
const headers = { Authorization: "Bearer test-only-workspace" };

async function openReadingAreaFixture(page: Page) {
  const meterResponse = await page.request.post("/api/v1/setup", {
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
  expect(meterResponse.ok()).toBe(true);
  const meter = await meterResponse.json();
  const path = `/api/v1/meters/${meter.id}`;
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 180;
    canvas.height = 100;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#d2d2ce";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#1c1c1c";
    ctx.fillRect(21, 28, 138, 44);
    ctx.font = "27px sans-serif";
    ctx.fillStyle = "white";
    ctx.fillText("25,64", 45, 59);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  const uploaded = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: Buffer.from(jpeg, "base64"),
  });
  expect(uploaded.ok()).toBe(true);
  const capture = await uploaded.json();
  await answerPhotos(page, meter.id, Buffer.from(jpeg, "base64"));
  const digits = [2, 5, 6, 4];
  const regions: Region[] = digits.map((digit, index) => ({
    id: `digit-${index}`,
    label: `Stelle ${index + 1}`,
    decimal_place: 1 - index,
    kind: "digit",
    x: 45 + index * 21,
    y: 35,
    width: 18,
    height: 28,
    zero_degrees: 0,
    clockwise: true,
  }));
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: capture.id,
      regions,
    },
  });
  expect(saved.ok()).toBe(true);
  const preview: Preview = {
    capture_id: capture.id,
    profile_revision: 1,
    candidate_value: "25.64",
    status: "needs_review",
    warnings: [],
    dx: 0,
    dy: 0,
    learned_digits: [],
    reason: "",
    regions: regions.map((region, index) => ({
      id: region.id,
      label: region.label,
      width: region.width,
      height: region.height,
      mean_brightness: 50,
      digit: digits[index],
      example: null,
      can_label: true,
      guidance: "",
    })),
  };
  await page.route(`**${path}/preview*`, (route) =>
    route.fulfill({ json: preview }),
  );
  let firstProposal = true;
  await page.route(`**${path}/area-suggestions*`, (route) => {
    const uncertainPlaces = firstProposal ? [regions[0].id, regions[1].id] : [];
    firstProposal = false;
    return route.fulfill({
      json: { regions, uncertain_places: uncertainPlaces },
    });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(page.locator(".image-stage img")).toBeVisible();
  return page.locator(".meter-editor .camera-inspector");
}

async function expectDigitHeaderLayout(inspector: Locator, wraps: boolean) {
  const geometry = await inspector.evaluate((element) => {
    const rect = (selector: string) =>
      element.querySelector(selector)!.getBoundingClientRect();
    const tabs = rect(".camera-tabs");
    const header = rect(".digit-layout-header");
    const heading = rect(".digit-layout-header h2");
    const action = rect(".digit-detection");
    const strip = rect(".digit-strip");
    const center = (box: DOMRect) => box.y + box.height / 2;
    return {
      leftAligned: Math.abs(heading.left - header.left) < 1,
      rightAligned: Math.abs(action.right - header.right) < 1,
      inside: action.left >= header.left && action.right <= header.right + 1,
      separate:
        action.left - heading.right >= 10 &&
        Math.abs(center(action) - center(heading)) < 1,
      wrapped: action.top - heading.bottom >= 7,
      beforeHeader: header.top - tabs.bottom,
      afterHeader: strip.top - header.bottom,
    };
  });
  expect(geometry.leftAligned).toBe(true);
  expect(geometry.rightAligned).toBe(true);
  expect(geometry.inside).toBe(true);
  expect(wraps ? geometry.wrapped : geometry.separate).toBe(true);
  expect(geometry.beforeHeader).toBeGreaterThanOrEqual(18);
  expect(geometry.beforeHeader).toBeLessThanOrEqual(32);
  expect(geometry.afterHeader).toBeGreaterThanOrEqual(10.78);
  expect(geometry.afterHeader).toBeLessThanOrEqual(20);
}

async function expectReviewLayout(inspector: Locator, actions: Locator) {
  const review = await inspector.evaluate((element) => {
    const rect = (selector: string) =>
      element.querySelector(selector)!.getBoundingClientRect();
    const strip = rect(".digit-strip");
    const panel = rect(".area-suggestion-review");
    const advanced = rect(".camera-extras");
    return {
      belowStrip: panel.top - strip.bottom,
      sameWidth: Math.abs(panel.width - strip.width) < 1,
      beforeAdvanced: advanced.top >= panel.bottom,
    };
  });
  expect(review.belowStrip).toBeGreaterThanOrEqual(16);
  expect(review.sameWidth).toBe(true);
  expect(review.beforeAdvanced).toBe(true);
  const actionLayout = await actions.evaluate((element) => {
    const group = element.getBoundingClientRect();
    const [adjust, discard] = [...element.querySelectorAll("button")].map(
      (button) => button.getBoundingClientRect(),
    );
    return {
      inside: [adjust, discard].every(
        (button) =>
          button.left >= group.left && button.right <= group.right + 1,
      ),
      aligned:
        Math.abs(
          adjust.top + adjust.height / 2 - discard.top - discard.height / 2,
        ) < 1,
      separate: discard.left - adjust.right >= 7,
      actionHeights: [adjust.height, discard.height],
    };
  });
  expect(actionLayout.inside).toBe(true);
  expect(actionLayout.aligned && actionLayout.separate).toBe(true);
  expect(actionLayout.actionHeights.every((height) => height >= 44)).toBe(true);
}

async function compareSection(section: Locator, name: string) {
  if (process.platform !== "linux") return;
  // Keep the entire fixture above the fixed mobile navigation during capture.
  await section.evaluate((element) =>
    element.scrollIntoView({ block: "center" }),
  );
  await expect(section).toHaveScreenshot(name, { maxDiffPixelRatio: 0.005 });
}

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 320, height: 900 },
]) {
  test.describe(`Reading area layout at ${viewport.width}px`, () => {
    test.use({
      viewport,
      locale: "de-DE",
      timezoneId: "Europe/Berlin",
      colorScheme: "light",
      deviceScaleFactor: 1,
    });
    test("keeps the detection action beside the digit heading and out of the picture controls", async ({
      page,
    }) => {
      await page.clock.setFixedTime(new Date("2026-01-15T12:00:00Z"));
      const inspector = await openReadingAreaFixture(page);
      const action = inspector.getByRole("button", {
        name: "Bereiche neu erkennen",
      });
      await expect(action).toBeVisible();
      await expect(action).toBeEnabled();
      const section = inspector.locator(".digit-layout");
      await expect(
        section.getByRole("heading", { name: "Zählerstellen" }),
      ).toBeVisible();
      await expect(section.locator(".digit-cell button").first()).toHaveText(
        "2",
      );
      await expectDigitHeaderLayout(inspector, false);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
      await page.mouse.move(0, 0);
      await page.evaluate(() =>
        (document.activeElement as HTMLElement)?.blur(),
      );
      await compareSection(section, `meter-digits-${viewport.width}.png`);
      await action.click();
      const review = section.locator(".area-suggestion-review");
      const confirm = review.getByRole("button", { name: /bestätigen/ });
      const actions = review.locator(".proposal-actions");
      const discard = actions.getByRole("button", {
        name: "Vorschläge verwerfen",
      });
      const footer = page.locator(".next-step");
      const save = footer.getByRole("button", {
        name: "Einstellungen speichern",
      });
      await expect(
        review.getByRole("heading", { name: "Passt das so?" }),
      ).toBeVisible();
      await expect(review.getByRole("status")).toHaveText("25,64 m³");
      await expect(confirm).toHaveCount(0);
      await expect(
        actions.getByRole("button", { name: "Manuell anpassen" }),
      ).toBeVisible();
      await expect(discard).toBeVisible();
      await expect(save).toBeEnabled();
      await expect(footer).toContainText("25,64");
      await expect(section.locator(".digit-cell button").first()).toHaveText(
        "2",
      );
      await expectReviewLayout(inspector, actions);
      await page.mouse.move(0, 0);
      await page.evaluate(() =>
        (document.activeElement as HTMLElement)?.blur(),
      );
      await compareSection(
        section,
        `meter-digits-review-${viewport.width}.png`,
      );
      await compareSection(
        actions,
        `meter-digits-actions-${viewport.width}.png`,
      );
      await section.locator(".digit-cell button").first().click();
      const kinds = section.locator(".digit-kinds");
      await expect(kinds).toBeVisible();
      const reviewBox = (await review.boundingBox())!;
      expect((await kinds.boundingBox())!.y).toBeGreaterThan(
        reviewBox.y + reviewBox.height,
      );
      await discard.click();
      await expect(review).toHaveCount(0);
      await action.click();
      await expect(confirm).toHaveCount(0);
      await expect(discard).toBeVisible();
      await expect(save).toBeEnabled();
      await discard.click();
      await expect(review).toHaveCount(0);
      await inspector
        .getByRole("button", { name: "Licht und Bild", exact: true })
        .click();
      await expect(action).toBeHidden();
    });
  });
}

test("RTL layout keeps the register and its keyboard reordering in physical digit order", async ({
  page,
}) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1280, height: 900 });
  const inspector = await openReadingAreaFixture(page);
  await page.evaluate(() => {
    document.documentElement.dir = "rtl";
  });
  const sidebar = (await page.locator(".sidebar").boundingBox())!;
  const main = (await page.locator(".main").boundingBox())!;
  expect(sidebar.x).toBeGreaterThanOrEqual(main.x + main.width - 1);

  await inspector
    .getByRole("button", { name: "Ablesebereiche", exact: true })
    .click();
  await inspector
    .getByRole("button", { name: "Bereiche neu erkennen" })
    .click();
  await expect(inspector.locator(".area-suggestion-review")).toBeVisible();
  const strip = inspector.locator(".digit-strip");
  await expect(strip).toHaveCSS("direction", "ltr");
  const places = strip.locator(".digit-cell button");
  const positions = await places.evaluateAll((elements) =>
    elements.map((el) => el.getBoundingClientRect().x),
  );
  expect(positions.length).toBeGreaterThan(1);
  expect(positions).toEqual([...positions].sort((a, b) => a - b));
  const first = places.first();
  const next = places.nth(1);
  const title = await first.getAttribute("title");
  await first.press("Alt+ArrowRight");
  await expect(next).toBeFocused();
  await expect(next).toHaveAttribute("title", title!);
});

for (const width of [1120, 320]) {
  test(`shows every digit of a long register at ${width} pixels`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    const inspector = await openReadingAreaFixture(page);
    const cells = inspector.locator(".digit-cell");
    await expect(cells).toHaveCount(4);
    for (let count = 5; count <= 9; count++) {
      await inspector.locator(".digit-add").first().click();
      await expect(cells).toHaveCount(count);
    }
    const hidden = await inspector
      .locator(".digit-track")
      .evaluate((track) => track.scrollWidth - track.clientWidth);
    expect(hidden).toBeLessThanOrEqual(0);
  });
}
