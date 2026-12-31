import { expect, test } from "@playwright/test";
import { placement, readEveryArea } from "./photo-fixture";

test("opens the selected area from the light photo without changing it", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Light overlay register",
      quantity: "water",
      device: {
        name: "Overlay camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}`;
  await page.goto("/");
  const jpeg = Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 100;
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
  const upload = async () => {
    const response = await page.request.post(`${path}/fixture-image`, {
      headers: { ...headers, "Content-Type": "image/jpeg" },
      data: jpeg,
    });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const reference = await upload();
  const regions = [
    {
      id: "tens",
      label: "Tens",
      kind: "digit",
      decimal_place: 1,
      x: 25,
      y: 30,
      width: 20,
      height: 24,
      zero_degrees: 0,
      clockwise: true,
    },
    {
      id: "ones",
      label: "Ones",
      kind: "dial",
      decimal_place: 0,
      x: 90,
      y: 30,
      width: 45,
      height: 45,
      zero_degrees: 0,
      clockwise: true,
    },
  ];
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: { expected_revision: 0, reference_capture_id: reference.id, regions },
  });
  expect(saved.ok()).toBe(true);
  const newer = await upload();
  await readEveryArea(page);
  let aligned = true;
  await page.route("**/alignment-transform?*", (route) =>
    aligned
      ? route.fulfill({
          json: placement(
            [
              [1, 0, 4],
              [0, 1, 2],
            ],
            160,
            100,
          ),
        })
      : route.fulfill({ status: 422, json: {} }),
  );
  await page.evaluate(() =>
    sessionStorage.setItem("meter-token", "test-only-workspace"),
  );
  await page.goto(`/#/meters/${meter.id}/settings`);
  await page.reload();
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const light = button("Light and picture");
  const reading = button("Reading areas");
  const picker = page.locator(".reference-head");
  const frames = page.locator(".roi-box");
  const digit = page.getByRole("button", { name: /^Tens, x/ });
  const dial = page.getByRole("button", { name: /^Ones, x/ });
  await expect(picker).toHaveAttribute("data-capture-id", newer.id);
  await expect(reading).toHaveAttribute("aria-pressed", "true");
  await light.click();
  await expect(light).toHaveAttribute("aria-pressed", "true");
  const toolbar = page.locator(".reference-head");
  await expect(
    toolbar.getByRole("button", { name: "View saved setup photo" }),
  ).toHaveCount(0);
  await expect(page.getByLabel("Capture image")).toHaveCount(0);
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(button("Rotate photo 90° clockwise")).toBeEnabled();
    await expect(page.getByLabel("Fine rotation")).toBeVisible();
    await reading.click();
    await expect(
      toolbar.getByRole("button", { name: "Take new photo" }),
    ).toBeEnabled();
    await expect(
      page
        .getByRole("group", { name: "Orientation" })
        .getByRole("button", { name: "Rotate photo 90° clockwise" }),
    ).toBeVisible();
    const inspector = page.locator(".camera-inspector");
    const header = inspector.locator(".digit-layout-header");
    await expect(
      header.getByRole("button", { name: "Detect reading areas again" }),
    ).toBeVisible();
    const tabs = (await inspector.locator(".camera-tabs").boundingBox())!;
    expect(
      (await header.boundingBox())!.y - tabs.y - tabs.height,
    ).toBeLessThanOrEqual(32);
    await expect(inspector.locator(".calibration-advanced")).toHaveCount(0);
    await expect(button("Add fixed landmark")).toHaveCount(0);
    await expect(button("Add whole digit")).toBeEnabled();
    await expect(button("Save settings")).toBeDisabled();
    await light.click();
    const bar = (await toolbar.boundingBox())!;
    const stage = (await page.locator(".image-stage").boundingBox())!;
    expect(stage.y - (bar.y + bar.height)).toBeCloseTo(14.4, 1);
    expect(Math.abs(stage.x - bar.x)).toBeLessThan(1);
    expect(bar.x + bar.width).toBeLessThanOrEqual(width);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(frames).toHaveCount(2);
  await expect(page.locator(".roi-resize, .roi-zero")).toHaveCount(0);
  await expect(digit).toHaveAccessibleName(/^Tens, x 29, y 32,/);
  const coords = await dial.getAttribute("style");
  await dial.scrollIntoViewIfNeeded();
  const box = (await dial.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    box.x + box.width / 2 + 20,
    box.y + box.height / 2 + 10,
  );
  await page.mouse.up();
  await expect(light).toHaveAttribute("aria-pressed", "true");
  await expect(dial).toHaveAttribute("style", coords!);
  await page.locator(".image-stage img").click({ position: { x: 5, y: 5 } });
  await expect(light).toHaveAttribute("aria-pressed", "true");
  await digit.click();
  await expect(reading).toHaveAttribute("aria-pressed", "true");
  await expect(picker).toHaveAttribute("data-capture-id", newer.id);
  await expect(button("Position 10")).toHaveAttribute("aria-pressed", "true");
  await expect(digit).toHaveClass(/current/);
  await expect(digit.locator(".roi-resize")).toBeVisible();
  await expect(button("Save settings")).toBeDisabled();
  await light.click();
  await dial.focus();
  await dial.press("Enter");
  await expect(button("Position 1")).toHaveAttribute("aria-pressed", "true");
  await expect(dial.locator(".roi-zero")).toBeVisible();
  await expect(button("Save settings")).toBeDisabled();
  await button("Position 1").click();
  await expect(picker).toHaveAttribute("data-capture-id", newer.id);
  await expect(dial.locator(".roi-zero")).toBeVisible();
  await button("Rotate photo 90° clockwise").click();
  await expect(page.locator(".photo-orientation output").first()).toHaveText(
    "90°",
  );
  await expect(button("Save settings")).toBeEnabled();
  const background = await upload();
  const refreshed = page.waitForResponse(`**${path}/captures?limit=50`);
  await button("Refresh data").click();
  await refreshed;
  await expect(picker).toHaveAttribute("data-capture-id", newer.id);
  await expect(button("Save settings")).toBeEnabled();
  aligned = false;
  await page.reload();
  await expect(picker).toHaveAttribute("data-capture-id", background.id);
  await expect(
    page.getByText("This photo could not be aligned.", { exact: false }),
  ).toBeVisible();
  await expect(frames).toHaveCount(0);
  await expect(reading).toHaveAttribute("aria-pressed", "true");
  await button("Add fixed landmark").click();
  await expect(
    page.getByText(/Draw a frame around a fixed mark/),
  ).toBeVisible();
  await button("Cancel").click();
  await button("Add fixed landmark").click();
  const photoBox = (await page.locator(".image-stage img").boundingBox())!;
  await page.mouse.move(
    photoBox.x + photoBox.width * 0.1,
    photoBox.y + photoBox.height * 0.1,
  );
  await page.mouse.down();
  await page.mouse.move(
    photoBox.x + photoBox.width * 0.25,
    photoBox.y + photoBox.height * 0.3,
  );
  await page.mouse.up();
  await button("Use frame").click();
  await expect(page.locator(".roi-box.landmark")).toHaveCount(1);
  await expect(page.locator(".photo-alignment-hint")).toContainText(
    "Add a second fixed landmark",
  );
  await expect(button("Save settings")).toBeDisabled();
  const profile = await (
    await page.request.get(`${path}/profile`, { headers })
  ).json();
  expect(profile.regions).toEqual(regions);
  expect(profile.revision).toBe(1);
});
