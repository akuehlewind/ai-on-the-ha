import { expect, test, type Page } from "@playwright/test";
import {
  answerPhotos,
  declineCameras,
  placement,
  readEveryArea,
  takeFixturePhoto,
} from "./photo-fixture";

const headers = { Authorization: "Bearer test-only-workspace" };
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const progress = (page: Page) => page.locator(".photo-progress");
/** Everything that could change the photo or its areas. */
const controls = (page: Page) => [
  button(page, "Take new photo"),
  button(page, "Rotate photo 90° clockwise"),
  button(page, "Mirror horizontally"),
  button(page, "Mirror vertically"),
  page.getByRole("slider", { name: "Fine rotation" }),
  page.getByRole("slider", { name: "Zoom" }),
  button(page, "Replace camera"),
  button(page, "Reset"),
  button(page, "Detect reading areas again"),
  button(page, "Add whole digit"),
  button(page, "Add decimal digit"),
  button(page, "Position 10"),
  page.locator(".roi-box").first(),
];

/** Opens the settings of a meter with two saved areas and a readable photo. */
async function openSettings(page: Page) {
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Locked while reading",
      quantity: "water",
      device: {
        name: "Locked camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await declineCameras(page);
  await page.goto("/");
  const jpeg = Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 320;
      canvas.height = 200;
      const context = canvas.getContext("2d")!;
      context.fillStyle = "white";
      context.fillRect(0, 0, canvas.width, canvas.height);
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
  const path = `/api/v1/meters/${meter.id}`;
  const uploaded = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: jpeg,
  });
  expect(uploaded.ok()).toBe(true);
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: (await uploaded.json()).id,
      regions: [1, 0].map((place, index) => ({
        id: `place-${place}`,
        label: `Place ${place}`,
        kind: "digit",
        decimal_place: place,
        x: 60 + index * 80,
        y: 60,
        width: 40,
        height: 60,
      })),
    },
  });
  expect(saved.ok()).toBe(true);
  await readEveryArea(page);
  await answerPhotos(page, meter.id, jpeg);
  await page.route("**/alignment-transform**", (route) =>
    route.fulfill({
      json: placement(
        [
          [1, 0, 0],
          [0, 1, 0],
        ],
        320,
        200,
      ),
    }),
  );
  return { id: meter.id as string, jpeg };
}

/** Holds every recognition until it is released or fails. */
async function holdRecognition(page: Page) {
  let open = () => {};
  let fails = false;
  const gate = new Promise<void>((resolve) => (open = resolve));
  let started = 0;
  await page.route(/\/preview(-draft)?$/, async (route) => {
    started++;
    await gate;
    if (fails)
      await route.fulfill({
        status: 503,
        json: { error: { message: "Recognition unavailable" } },
      });
    else await route.fallback();
  });
  return {
    started: () => started,
    finish: (failure = false) => {
      fails = failure;
      open();
    },
  };
}

for (const failure of [false, true])
  test(`the settings are locked until the photo was read${failure ? ", also after an error" : ""}`, async ({
    page,
  }) => {
    const meter = await openSettings(page);
    const recognition = await holdRecognition(page);
    await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
    await expect(progress(page)).toHaveText("Recognizing…");
    for (const control of controls(page)) await expect(control).toBeDisabled();
    // Looking at the other page of controls changes nothing.
    await expect(button(page, "Light and picture")).toBeEnabled();
    recognition.finish(failure);
    await expect(progress(page)).toHaveCount(0);
    for (const control of controls(page)) await expect(control).toBeEnabled();
  });

test("a new photo stays locked until it was read", async ({ page }) => {
  const meter = await openSettings(page);
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await page.waitForResponse(/\/preview(-draft)?$/);
  await expect(button(page, "Take new photo")).toBeEnabled();
  await expect(progress(page)).toHaveCount(0);
  const recognition = await holdRecognition(page);
  await takeFixturePhoto(page, meter.id, meter.jpeg);
  await expect(progress(page)).toHaveText("Recognizing…");
  for (const control of controls(page)) await expect(control).toBeDisabled();
  recognition.finish();
  await expect(progress(page)).toHaveCount(0);
  for (const control of controls(page)) await expect(control).toBeEnabled();
});

test("recognition without an answer does not lock the settings forever", async ({
  page,
}) => {
  const meter = await openSettings(page);
  const recognition = await holdRecognition(page);
  await page.clock.install();
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(progress(page)).toHaveText("Recognizing…");
  await expect.poll(recognition.started).toBeGreaterThan(0);
  await page.clock.fastForward(91_000);
  await expect(progress(page)).toHaveCount(0);
  await expect(page.locator(".digit-status")).toContainText(
    "Recognition unavailable",
  );
  for (const control of controls(page)) await expect(control).toBeEnabled();
});

test("adjusting a frame is never interrupted by its own recognition", async ({
  page,
}) => {
  const meter = await openSettings(page);
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await button(page, "Position 1").click();
  const frame = page.locator(".roi-box.current");
  const recognition = await holdRecognition(page);
  await frame.scrollIntoViewIfNeeded();
  for (let step = 1; step <= 2; step++) {
    const before = (await frame.boundingBox())!;
    const x = before.x + before.width / 2;
    const y = before.y + before.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 15, y);
    // The result of the previous step is still missing.
    await expect.poll(recognition.started).toBeGreaterThanOrEqual(step - 1);
    await page.mouse.move(x + 30, y);
    await page.mouse.up();
    await expect
      .poll(async () => (await frame.boundingBox())!.x)
      .toBeGreaterThan(before.x + 20);
    await expect.poll(recognition.started).toBeGreaterThanOrEqual(step);
    await expect(page.locator(".next-step .busy-status")).toHaveText(
      "Recognizing…",
    );
    await expect(progress(page)).toHaveCount(0);
    await expect(frame).toBeEnabled();
  }
  recognition.finish();
});

test("a slider that is held stays usable until it is released", async ({
  page,
}) => {
  const meter = await openSettings(page);
  let finish = () => {};
  const gate = new Promise<void>((resolve) => (finish = resolve));
  let detections = 0;
  await page.route("**/area-suggestions**", async (route) => {
    const turned = ++detections > 1;
    if (turned) await gate;
    await route.fulfill({
      json: {
        regions: [1, 0].map((place, index) => ({
          id: `found-${place}`,
          label: `Found ${place}`,
          kind: "digit",
          decimal_place: place,
          x: 60 + index * 60,
          y: 60,
          width: 40,
          height: 60,
          zero_degrees: 0,
          clockwise: true,
        })),
        orientation: null,
        readable: true,
      },
    });
  });
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await button(page, "Detect reading areas again").click();
  await expect.poll(() => detections).toBe(1);
  await expect(progress(page)).toHaveCount(0);
  const zoom = page.getByRole("slider", { name: "Zoom" });
  await zoom.scrollIntoViewIfNeeded();
  // The areas are detected again a moment after the photo was mirrored.
  const photo = page.locator(".image-surface img");
  const earlier = (await photo.getAttribute("src"))!;
  await button(page, "Mirror horizontally").click();
  await expect(photo).not.toHaveAttribute("src", earlier);
  const box = (await zoom.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await expect(progress(page)).toHaveText("Detecting reading areas…");
  await expect(zoom).toBeEnabled();
  const before = await zoom.inputValue();
  await page.mouse.move(box.x + box.width * 0.9, box.y + box.height / 2);
  await expect.poll(() => zoom.inputValue()).not.toBe(before);
  await page.mouse.up();
  await expect(zoom).toBeDisabled();
  finish();
  await expect(zoom).toBeEnabled();
});
