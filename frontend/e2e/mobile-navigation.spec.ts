import { expect, test } from "@playwright/test";

const token = "test-only-workspace";
const safeArea = 34;

test.describe("on a phone", () => {
  test.use({
    viewport: { width: 393, height: 852 },
    hasTouch: true,
    isMobile: true,
  });

  // The host either stops its frame above the safe area with padding, ends the
  // frame early, or lets the frame reach the bottom edge of the screen.
  for (const [layout, style, gap] of [
    ["padded frame", `height:100%;padding-bottom:${safeArea}px`, safeArea],
    ["shorter frame", `height:calc(100% - ${safeArea}px)`, safeArea],
    ["full-height frame", "height:100%", 0],
  ] as const) {
    test(`tabs keep one safe area below them in a ${layout}`, async ({
      page,
      context,
    }) => {
      const session = await context.newCDPSession(page);
      await session.send("Emulation.setSafeAreaInsetsOverride", {
        insets: { bottom: safeArea },
      });
      await page.route("**/host", (route) =>
        route.fulfill({
          contentType: "text/html",
          body: `<!doctype html><meta name="viewport" content="width=device-width,viewport-fit=cover">
            <style>html,body{height:100%;margin:0}iframe{display:block;box-sizing:border-box;width:100%;border:0;${style}}</style>
            <iframe src="/"></iframe>`,
        }),
      );
      await page.goto("/host");
      const app = page.frameLocator("iframe");
      await app.locator('input[type="password"]').first().fill(token);
      await app.getByRole("button", { name: "Connect", exact: true }).click();
      const bar = app.locator(".sidebar");
      await expect(bar).toBeVisible();
      // Playwright reports boxes relative to the outer page.
      const box = (await bar.boundingBox())!;
      const tab = (await bar.locator(".nav-item").first().boundingBox())!;
      expect(box.y + box.height).toBeCloseTo(852 - gap, 0);
      expect(852 - tab.y - tab.height).toBeCloseTo(safeArea + 4.5, 0);
    });
  }

  test("page actions keep the same corner beside the title", async ({
    page,
  }) => {
    const headers = { Authorization: `Bearer ${token}` };
    const created = await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Corner test meter behind the house",
        quantity: "water",
        device: {
          name: "Corner test camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.8/image.jpg",
        },
      },
    });
    expect(created.ok()).toBe(true);
    await page.goto("/");
    await page.locator('input[type="password"]').first().fill(token);
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    const main = page.getByRole("main");
    const title = main.getByRole("heading", { level: 1 });
    const place = async (name: string) => {
      const button = main.getByRole("button", { name, exact: true });
      await expect(button).toBeVisible();
      const box = (await button.boundingBox())!;
      const heading = (await title.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(heading.x + heading.width);
      return { ...box, end: box.x + box.width };
    };

    const meter = await place("Add meter");
    expect(meter.width).toBeLessThan(200);
    await page.getByRole("button", { name: "Cameras", exact: true }).click();
    const camera = await place("Add camera");
    expect(camera.width).toBeLessThan(200);
    const description = main.locator(".page-description");
    await expect(description).toBeHidden();
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await page
      .locator(".usage-card")
      .filter({ hasText: "Corner test meter" })
      .locator(".card-action")
      .tap();
    // The gear keeps its name for screen readers.
    const settings = await place("Meter settings");
    const more = await place("More meter actions");
    expect(settings.width).toBeCloseTo(settings.height, 0);
    expect(more.end).toBeLessThan(settings.x);
    for (const box of [camera, settings]) {
      expect(box.y).toBeCloseTo(meter.y, 0);
      expect(box.end).toBeCloseTo(meter.end, 0);
    }
    expect(more.y).toBeCloseTo(meter.y, 0);
    await expect(description).toBeHidden();

    await page.getByRole("button", { name: "Edit meter name" }).tap();
    await expect(
      main.getByRole("button", { name: "Meter settings", exact: true }),
    ).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.setViewportSize({ width: 1024, height: 852 });
    await expect(
      main.getByText("Meter settings", { exact: true }),
    ).toBeVisible();
    expect((await place("Meter settings")).width).toBeGreaterThan(100);
    await expect(description).toBeVisible();
  });

  test("period and date share a row that stays put between periods", async ({
    page,
  }) => {
    await page.clock.setFixedTime("2026-07-15T12:00:00");
    const created = await page.request.post("/api/v1/setup", {
      headers: { Authorization: `Bearer ${token}` },
      data: {
        name: "Period test meter",
        quantity: "water",
        device: {
          name: "Period test camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.8/image.jpg",
        },
      },
    });
    expect(created.ok()).toBe(true);
    await page.goto("/");
    await page.locator('input[type="password"]').first().fill(token);
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    const periods = page.getByRole("group", { name: "Period", exact: true });
    const dates = page.getByRole("group", {
      name: "Browse consumption periods",
    });
    const label = page.locator(".overview-date-label");
    const rows = async () => {
      const a = (await periods.boundingBox())!;
      const b = (await dates.boundingBox())!;
      return b.y >= a.y + a.height ? 2 : 1;
    };
    for (const [width, expected] of [
      [393, 1],
      [320, 2],
    ]) {
      await page.setViewportSize({ width, height: 852 });
      for (const period of ["Day", "Week", "Month", "Year"]) {
        await periods.getByRole("button", { name: period }).tap();
        expect(await rows(), `${period} at ${width}px`).toBe(expected);
      }
    }
    // The short week keeps its full dates for screen readers.
    await periods.getByRole("button", { name: "Week" }).tap();
    await expect(label).toHaveText("13/07 – 19/07");
    await expect(label).toHaveAccessibleName(/2026/);
    await page.setViewportSize({ width: 1024, height: 852 });
    await expect(label).toContainText("2026");
  });

  test("renaming is offered on the meter page, not in the overview", async ({
    page,
  }) => {
    const name = "Phone meter";
    const response = await page.request.post("/api/v1/setup", {
      headers: { Authorization: `Bearer ${token}` },
      data: {
        name,
        quantity: "water",
        device: {
          name: "Phone camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.8/image.jpg",
        },
      },
    });
    expect(response.ok()).toBe(true);
    await page.goto("/");
    await page.locator('input[type="password"]').first().fill(token);
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    const card = page.locator(".usage-card").filter({ hasText: name });
    const rename = page.getByRole("button", { name: "Edit meter name" });
    await expect(card).toBeVisible();
    await expect(rename).toHaveCount(0);
    if (process.env.METER_PREVIEW_DIR)
      await page.screenshot({
        path: `${process.env.METER_PREVIEW_DIR}/overview-phone.png`,
      });
    await page.setViewportSize({ width: 1024, height: 852 });
    await expect(
      card.getByRole("button", { name: "Edit meter name" }),
    ).toBeVisible();
    await page.setViewportSize({ width: 393, height: 852 });
    await card.getByRole("button", { name: "View meter details" }).click();
    await expect(rename).toBeVisible();
  });

  test("a camera is renamed from its menu instead of a pencil", async ({
    page,
  }) => {
    const response = await page.request.post("/api/v1/devices", {
      headers: { Authorization: `Bearer ${token}` },
      data: {
        name: "Hallway camera",
        board: "external-camera",
        snapshot_url: "http://192.168.10.14/image.jpg",
      },
    });
    expect(response.ok()).toBe(true);
    const { id } = await response.json();
    await page.goto("/#/cameras");
    await page.locator('input[type="password"]').first().fill(token);
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    const card = page.locator(`#camera-${id}`);
    const pencil = card.getByRole("button", { name: "Edit camera name" });
    const more = card.getByRole("button", { name: "More camera actions" });
    const rename = page.getByRole("menuitem", { name: "Rename", exact: true });
    const field = card.getByRole("textbox", { name: "Camera name" });
    const title = card.getByRole("heading", { level: 2 });
    await expect(more).toBeVisible();
    await expect(pencil).toHaveCount(0);
    await more.tap();
    if (process.env.METER_PREVIEW_DIR)
      await page.screenshot({
        path: `${process.env.METER_PREVIEW_DIR}/camera-menu-phone.png`,
      });
    await rename.tap();
    await expect(rename).toHaveCount(0);
    // The closing menu must not take the focus back and end the edit.
    await expect(field).toBeFocused();
    await field.press("Escape");
    await expect(title).toBeFocused();
    await more.tap();
    await rename.tap();
    await expect(field).toBeFocused();
    await expect(field).toHaveValue("Hallway camera");
    expect(
      await field.evaluate((input) => input.scrollWidth - input.clientWidth),
    ).toBeLessThanOrEqual(0);
    if (process.env.METER_PREVIEW_DIR)
      await page.screenshot({
        path: `${process.env.METER_PREVIEW_DIR}/camera-rename-phone.png`,
      });
    await field.fill("Cellar camera");
    await field.press("Enter");
    await expect(title).toHaveText("Cellar camera");
    // Leaving the page and returning does not start another edit.
    await page.getByRole("button", { name: "Overview", exact: true }).tap();
    await page.getByRole("button", { name: "Cameras", exact: true }).tap();
    await expect(title).toHaveText("Cellar camera");
    await expect(field).toHaveCount(0);

    await page.setViewportSize({ width: 1024, height: 852 });
    await expect(pencil).toBeVisible();
    await more.click();
    await expect(page.getByRole("menuitem").first()).toBeVisible();
    await expect(rename).toHaveCount(0);
  });
});
