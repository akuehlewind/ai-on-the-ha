import { expect, test, type Page } from "@playwright/test";
import { readEveryArea } from "./photo-fixture";

const headers = { Authorization: "Bearer test-only-workspace" };
type Region = { x: number; y: number };
const region = {
  id: "ones",
  label: "Ones",
  kind: "digit",
  decimal_place: 0,
  x: 300,
  y: 220,
  width: 24,
  height: 32,
  zero_degrees: 0,
  clockwise: true,
};

/** Open a saved meter whose round rim fills only a part of the photo. */
async function openMeter(page: Page, name: string) {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name,
        quantity: "water",
        device: {
          name: name + " camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: "http://192.168.10.1/fixture.jpg",
        },
      },
    })
  ).json();
  const path = `/api/v1/meters/${meter.id}`;
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 640;
    canvas.height = 480;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "gray";
    context.fillRect(0, 0, 640, 480);
    context.fillStyle = "white";
    context.arc(320, 240, 110, 0, 7);
    context.fill();
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  const photo = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: Buffer.from(jpeg, "base64"),
  });
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: (await photo.json()).id,
      regions: [region],
    },
  });
  expect(saved.ok()).toBe(true);
  await page.request.post(`${path}/baseline-events`, {
    headers,
    data: { value: "1", reason: "Fixture" },
  });
  await readEveryArea(page);
  await page.route(`**${path}/outline`, (route) =>
    route.fulfill({
      json: { outline: { x: 210, y: 130, width: 220, height: 220 } },
    }),
  );
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(page.locator(".photo-zoom output")).toHaveText("2.1×");
  return path;
}

for (const width of [1280, 390]) {
  test(`zooms to the whole meter without changing any setting · ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    const path = await openMeter(page, `Zoomed register ${width}`);
    const stage = page.locator(".image-stage");
    const photo = stage.locator("img");
    const frame = page.locator(".roi-box");
    const zoom = page.getByRole("slider", { name: "Zoom" });
    const reset = page.getByRole("button", { name: "Reset", exact: true });
    const save = page.getByRole("button", { name: "Save settings" });
    const box = async (part: typeof stage) => (await part.boundingBox())!;
    await expect(frame).toHaveCount(1);
    await expect(page.locator(".digit-status")).toContainText("Preview · 1 m³");
    const readings: Region[] = [];
    const photos: string[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/preview-draft"))
        readings.push(request.postDataJSON().regions[0]);
      if (/capture$|trial-photo|area-suggestions/.test(request.url()))
        photos.push(request.url());
    });

    // The whole meter fills the height, and it stays inside the frame.
    await stage.scrollIntoViewIfNeeded();
    await zoom.focus();
    const frameBox = await box(stage);
    let scale = (await box(photo)).width / 640;
    expect(220 * scale).toBeGreaterThan(frameBox.height * 0.85);
    expect(220 * scale).toBeLessThan(frameBox.height);
    const middle = (await box(photo)).x + 320 * scale;
    expect(Math.abs(middle - frameBox.x - frameBox.width / 2)).toBeLessThan(2);

    // The slider and dragging the photo move only the view.
    await zoom.fill("4");
    await expect(page.locator(".photo-zoom output")).toHaveText("4.0×");
    expect(await box(stage)).toEqual(frameBox);
    await stage.scrollIntoViewIfNeeded();
    const start = await box(photo);
    const { x, y } = await box(stage);
    await page.mouse.move(x + 30, y + 30);
    await page.mouse.down();
    await page.mouse.move(x + 60, y + 50, { steps: 4 });
    await page.mouse.up();
    const moved = await box(photo);
    expect(moved.x - start.x).toBeCloseTo(30, 0);
    expect(moved.y - start.y).toBeCloseTo(20, 0);
    await expect(frame).toHaveAttribute("aria-label", /x 300, y 220/);
    // The chosen part can be saved, but nothing is read again.
    await expect(save).toBeEnabled();
    expect(readings).toEqual([]);

    // A frame follows the pointer exactly in the enlarged photo.
    scale = moved.width / 640;
    const digit = await box(frame);
    expect(digit.x - moved.x).toBeCloseTo(300 * scale, 0);
    await frame.click();
    await frame.scrollIntoViewIfNeeded();
    const from = await box(frame);
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(
      from.x + from.width / 2 + 6 * scale,
      from.y + from.height / 2 - 5 * scale,
      { steps: 4 },
    );
    await page.mouse.up();
    await expect(frame).toHaveAttribute("aria-label", /x 306, y 215/);
    await expect.poll(() => readings.length).toBe(1);
    expect(readings[0]).toMatchObject({ x: 306, y: 215 });

    // Reset shows the whole photo again.
    await reset.click();
    await expect(page.locator(".photo-zoom output")).toHaveText("1.0×");
    expect((await box(photo)).height).toBeCloseTo((await box(stage)).height, 0);
    expect(photos).toEqual([]);
    const profile = await page.request.get(`${path}/profile`, { headers });
    expect((await profile.json()).regions).toEqual([region]);
  });
}

for (const width of [1280, 390]) {
  test(`shows the same part of the photo on the meter page · ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    const path = await openMeter(page, `Matching register ${width}`);
    const settings = page.url();
    /** The visible part, measured in widths of the frame around the photo. */
    const part = (frame: string) =>
      page.locator(frame).evaluate((element) => {
        const outer = element.getBoundingClientRect();
        const photo = element.querySelector("img")!.getBoundingClientRect();
        return [
          outer.width / outer.height,
          photo.width / outer.width,
          (photo.x - outer.x) / outer.width,
          (photo.y - outer.y) / outer.width,
        ].map((value) => Math.round(value * 100) / 100);
      });
    const openDetail = async () => {
      await page.locator(".breadcrumbs button").last().click();
      await expect(page.locator(".reading-photo img")).toBeVisible();
      await expect(page.locator(".reading-photo-areas rect")).toHaveCount(1);
    };
    await expect(page.locator(".digit-status")).toContainText("Preview · 1 m³");
    const automatic = await part(".image-stage");
    await openDetail();
    expect(await part(".reading-photo")).toEqual(automatic);

    // A part that a person chose is used everywhere after saving.
    await page.goto(settings);
    await expect(page.locator(".photo-zoom output")).toHaveText("2.1×");
    await page.getByRole("slider", { name: "Zoom" }).fill("3.5");
    await page.locator(".image-stage").focus();
    await page.keyboard.press("ArrowRight");
    const chosen = await part(".image-stage");
    expect(chosen).not.toEqual(automatic);
    const save = page.getByRole("button", { name: "Save settings" });
    await save.click();
    await expect(page.locator(".alert.success")).toHaveText(/Settings saved/);
    await expect(save).toBeDisabled();
    const profile = await page.request.get(`${path}/profile`, { headers });
    expect((await profile.json()).revision).toBe(1);
    await openDetail();
    expect(await part(".reading-photo")).toEqual(chosen);
    await page.goto(settings);
    await expect(page.locator(".photo-zoom output")).toHaveText("3.5×");
    await expect(save).toBeDisabled();
  });
}
