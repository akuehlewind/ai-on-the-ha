import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  declineCameras,
  placement,
  readEveryArea,
  readLater,
  takeFixturePhoto,
} from "./photo-fixture";

test.beforeEach(({ page }) =>
  page.route("**/area-suggestions*", (route) =>
    route.fulfill({ json: { regions: [], uncertain_places: [] } }),
  ),
);

test("rotate a reference photo and move a digit without redrawing its frame", async ({
  page,
}) => {
  await declineCameras(page);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Rotated register",
      quantity: "water",
      device: {
        name: "Rotation camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Connect").click();
  await page
    .locator(".usage-card")
    .filter({ hasText: "Rotated register" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await button("Meter settings").click();
  await button("Reading areas").click();
  const base64 = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 160;
    canvas.height = 100;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, 160, 100);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  await takeFixturePhoto(
    page,
    (await created.json()).id,
    Buffer.from(base64, "base64"),
  );
  await readEveryArea(page);
  const image = page.locator(".image-stage img");
  await expect(image).toBeVisible();
  await button("Light and picture").click();
  const horizontal = button("Mirror horizontally");
  const vertical = button("Mirror vertically");
  await expect(horizontal).toBeVisible();
  await expect(vertical).toBeVisible();
  await expect(horizontal).toHaveAttribute("title", "Mirror horizontally");
  await expect(vertical).toHaveAttribute("title", "Mirror vertically");
  await expect(horizontal).toHaveText("");
  await expect(vertical).toHaveText("");
  await expect(page.locator(".camera-inspector .mirror-toggle")).toHaveCount(0);
  await horizontal.click();
  await vertical.click();
  await expect(horizontal).toHaveAttribute("aria-pressed", "true");
  await expect(vertical).toHaveAttribute("aria-pressed", "true");
  await horizontal.click();
  await expect(vertical).toHaveAttribute("aria-pressed", "true");
  await vertical.click();
  const directSave = button("Save settings");
  // Without reading areas there is nothing to save yet.
  await expect(directSave).toBeDisabled();
  await button("Reading areas").click();
  await expect(page.getByLabel("Fine rotation")).toBeVisible();
  await button("Rotate photo 90° clockwise").click();
  await expect
    .poll(() =>
      image.evaluate((img: HTMLImageElement) => [
        img.naturalWidth,
        img.naturalHeight,
      ]),
    )
    .toEqual([100, 160]);
  const ones = button("Position 1");
  const tens = button("Position 10");
  await ones.click();
  await button("Number on a wheel").click();
  await image.scrollIntoViewIfNeeded();
  const box = (await image.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
  await page.mouse.up();
  const frame = page.locator(".roi-box");
  await expect(frame).toHaveCount(1);
  const position = await frame.getAttribute("style");
  await button("Add whole digit").click();
  await slideDigit(page, ones, tens);
  await expect(tens).toHaveClass("assigned");
  await expect(frame).toHaveAttribute("style", position!);
  await expect(button("Save settings")).toBeDisabled();
  await ones.click();
  await button("Number on a wheel").click();
  await image.scrollIntoViewIfNeeded();
  const nextBox = (await image.boundingBox())!;
  await page.mouse.move(
    nextBox.x + nextBox.width * 0.5,
    nextBox.y + nextBox.height * 0.2,
  );
  await page.mouse.down();
  await page.mouse.move(
    nextBox.x + nextBox.width * 0.7,
    nextBox.y + nextBox.height * 0.4,
  );
  await page.mouse.up();
  await button("Save settings").click();
  await expect(
    page.getByText("Reading areas saved.", { exact: true }),
  ).toBeVisible();
  await readLater(page);
  const meter = await created.json();
  const profile = await (
    await page.request.get("/api/v1/meters/" + meter.id + "/profile", {
      headers,
    })
  ).json();
  expect(profile.rotation).toBe(90);
  expect(profile.regions[0].decimal_place).toBe(1);
  await button("Add whole digit").click();
  await expect(button("Save settings")).toBeDisabled();
  await expect(page.getByText(/Mark the missing positions/)).toBeVisible();
  await button("Remove digit").click();
  await ones.click();
  await button("Red pointer dial").click();
  const dial = page.locator(".roi-box.dial-frame").first();
  await expect(dial).toBeVisible();
  await dial.scrollIntoViewIfNeeded();
  const before = (await dial.boundingBox())!;
  await page.mouse.move(
    before.x + before.width / 2,
    before.y + before.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    before.x + before.width / 2 + 8,
    before.y + before.height / 2 + 8,
  );
  await page.mouse.up();
  const after = (await dial.boundingBox())!;
  expect(after.x).toBeGreaterThan(before.x);
  const persisted = page.waitForResponse(
    (r) => r.url().endsWith("/profiles") && r.request().method() === "POST",
  );
  await button("Save settings").click();
  expect((await persisted).ok()).toBe(true);
  await readLater(page);
  await expect(button("Save settings")).toBeDisabled();
  const savedDial = await (
    await page.request.get("/api/v1/meters/" + meter.id + "/profile", {
      headers,
    })
  ).json();
  const region = savedDial.regions.find(
    (r: { kind: string }) => r.kind === "dial",
  );
  expect(region.width).toBe(region.height);
});

test("insert a digit between assignments and show a new reference directly without losing the draft", async ({
  page,
}) => {
  // This scenario waits for several camera jobs and image loads across two viewport sizes.
  test.setTimeout(30000);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Reference register",
      quantity: "water",
      device: {
        name: "Reference camera",
        board: "external-camera",
        snapshot_url: "http://192.168.10.2/image.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}`;
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const photo = async (color: string, width = 160) => {
    const data = await page.evaluate(
      ({ fill, width }) => {
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = 100;
        const ctx = canvas.getContext("2d")!;
        ctx.fillStyle = fill;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        return canvas.toDataURL("image/jpeg").split(",")[1];
      },
      { fill: color, width },
    );
    const response = await page.request.post(`${path}/fixture-image`, {
      headers: { ...headers, "Content-Type": "image/jpeg" },
      data: Buffer.from(data, "base64"),
    });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const original = await photo("white");
  const regions = ["Left", "Center", "Right"].map((label, index) => ({
    id: label.toLowerCase(),
    label,
    kind: "digit",
    decimal_place: 2 - index,
    x: 25 + index * 35,
    y: 30,
    width: 20,
    height: 24,
    zero_degrees: 0,
    clockwise: true,
  }));
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: { expected_revision: 0, reference_capture_id: original.id, regions },
  });
  expect(saved.ok()).toBe(true);
  await readEveryArea(page);
  let fresh!: { id: string };
  let mismatch!: { id: string };
  let job = 0;
  let finishJob = false;
  let releaseCapture!: () => void;
  const captureGate = new Promise<void>((resolve) => {
    releaseCapture = resolve;
  });
  let releaseImage!: () => void;
  const imageGate = new Promise<void>((resolve) => {
    releaseImage = resolve;
  });
  let photoSettingsSaved = 0;
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    await route.fulfill({
      response,
      json: {
        ...data,
        items: data.items.map((device: { id: string }) =>
          device.id === meter.device_id
            ? { ...device, native_host: "reference.local" }
            : device,
        ),
      },
    });
  });
  await page.route("**/photo-settings", async (route) => {
    if (route.request().method() === "PUT") photoSettingsSaved++;
    await route.fulfill({
      json: { flash: 0, brightness: 100, contrast: 100, sharpness: 100 },
    });
  });
  const jobData = {
    meter_id: meter.id,
    created_at: new Date().toISOString(),
  };
  await page.route(`**${path}/capture`, async (route) => {
    expect(photoSettingsSaved).toBe(0);
    if (job === 0) await captureGate;
    if (job === 1) mismatch = await photo("gray", 140);
    if (job === 2) fresh = await photo("beige");
    await route.fulfill({
      json: {
        ...jobData,
        id: `reference-${++job}`,
        state: "queued",
        error_code: null,
        capture_id: null,
      },
    });
  });
  await page.route("**/jobs/reference-*", (route) =>
    route.fulfill({
      json: {
        ...jobData,
        id: `reference-${job}`,
        state: !finishJob ? "queued" : job === 1 ? "failed" : "succeeded",
        error_code: finishJob && job === 1 ? "camera_unreachable" : null,
        capture_id: job === 1 ? null : job === 2 ? mismatch.id : fresh.id,
      },
    }),
  );
  await page.route("**/captures/*/image?*", async (route) => {
    if (fresh && route.request().url().includes(`/captures/${fresh.id}/`))
      await imageGate;
    await route.continue();
  });

  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await button("Connect").click();
  await page
    .locator(".usage-card")
    .filter({ hasText: "Reference register" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await button("Meter settings").click();
  await button("Reading areas").click();
  await page.setViewportSize({ width: 390, height: 900 });
  expect(
    await page.evaluate(() => {
      const root = document.documentElement;
      return root.scrollWidth - root.clientWidth;
    }),
  ).toBeLessThanOrEqual(0);
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(button("Position 100")).toHaveAttribute("title", "Left");
  await slideDigit(page, button("Position 100"), button("Position 1"));
  await expect(button("Position 100")).toHaveAttribute("title", "Center");
  await expect(button("Position 10")).toHaveAttribute("title", "Right");
  await expect(button("Position 1")).toHaveAttribute("title", "Left");
  await button("Position 10").click();
  await button("Remove digit").click();
  await expect(button("Position 10")).toHaveAttribute("title", "Center");
  await button("Undo removal").click();
  await expect(button("Position 10")).toHaveAttribute("title", "Right");

  await button("Light and picture").click();
  const take = button("Take new photo");
  const picker = page.locator(".reference-head");
  const progress = page.locator(".photo-progress");
  const greenNotice = page.locator(".alert.success");
  const stage = page.locator(".image-stage");
  await expect(picker).toHaveAttribute("data-capture-id", original.id);
  await expect(stage.locator("img")).toBeVisible();
  await expect(progress).toBeHidden();
  const stagePosition = () =>
    stage.evaluate((element) => {
      const box = element.getBoundingClientRect();
      return [
        box.x + window.scrollX,
        box.y + window.scrollY,
        box.width,
        box.height,
      ];
    });
  const initialPosition = await stagePosition();
  await take.click();
  await expect(progress).toBeVisible();
  await expect(progress).toContainText("Taking photo");
  await expect(take).toBeDisabled();
  await take.evaluate((element: HTMLButtonElement) => element.click());
  await expect(greenNotice).toHaveCount(0);
  expect(await stagePosition()).toEqual(initialPosition);
  const queued = page.waitForResponse("**/jobs/reference-1");
  releaseCapture();
  expect((await (await queued).json()).state).toBe("queued");
  await expect(progress).toBeVisible();
  await expect(progress).toContainText("Taking photo");
  await expect(take).toBeDisabled();
  await expect(greenNotice).toHaveCount(0);
  expect(await stagePosition()).toEqual(initialPosition);
  finishJob = true;
  await expect(page.locator(".alert.danger")).toHaveCount(1);
  await expect(progress).toBeHidden();
  await expect(take).toBeEnabled();
  await expect(picker).toHaveAttribute("data-capture-id", original.id);
  expect(job).toBe(1);
  await take.click();
  await expect(
    page.getByText("The new photo has different dimensions.", { exact: false }),
  ).toBeVisible();
  await expect(progress).toBeHidden();
  await expect(picker).toHaveAttribute("data-capture-id", original.id);
  const newImageRequest = page.waitForRequest(
    (request) =>
      !!fresh && request.url().includes(`/captures/${fresh.id}/image?`),
  );
  await take.click();
  await newImageRequest;
  await expect(progress).toBeVisible();
  await expect(progress).toContainText("Loading new photo");
  await expect(take).toBeDisabled();
  await expect(greenNotice).toHaveCount(0);
  releaseImage();
  await expect
    .poll(
      async () => (await picker.getAttribute("data-capture-id")) === fresh?.id,
    )
    .toBe(true);
  await expect(
    page.getByRole("img", { name: /Meter photo taken/ }),
  ).toBeVisible();
  await expect(progress).toBeHidden();
  await expect(take).toBeEnabled();
  await expect(greenNotice).toHaveCount(0);
  expect(job).toBe(3);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const profile = async () =>
    (await page.request.get(`${path}/profile`, { headers })).json();
  expect((await profile()).reference_capture_id).toBe(original.id);

  await button("Reading areas").click();
  await expect(button("Position 1")).toHaveAttribute("title", "Left");
  await button("Save settings").click();
  await expect
    .poll(async () => (await profile()).reference_capture_id)
    .toBe(fresh.id);
  const after = await profile();
  expect(after.regions).toEqual(
    regions.map((region, index) => ({
      ...region,
      decimal_place: [0, 2, 1][index],
    })),
  );
  await readLater(page);
  await expect(page.getByLabel("Capture image")).toHaveCount(0);
  await expect(picker).toHaveAttribute("data-capture-id", fresh.id);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect((await profile()).reference_capture_id).toBe(fresh.id);
  await page.locator(".breadcrumbs button").last().click();
  await button("Meter settings").click();
  await expect(picker).toHaveAttribute("data-capture-id", fresh.id);
});

async function slideDigit(page: Page, source: Locator, destination: Locator) {
  // Digits are locked until the first photo was read.
  await expect(source).toBeEnabled();
  await source.scrollIntoViewIfNeeded();
  await destination.scrollIntoViewIfNeeded();
  const from = (await source.boundingBox())!;
  const to = (await destination.boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, {
    steps: 12,
  });
  await expect(destination.locator("..")).toHaveClass(/insertion/);
  await page.mouse.up();
}

test("camera setup keeps a 4:3 reference and its frames aligned on desktop and mobile", async ({
  page,
}) => {
  await declineCameras(page);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Camera workspace",
      quantity: "water",
      device: {
        name: "Camera for workspace",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  const meter = await created.json();
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto("/#/meters/" + meter.id + "/settings/reading-setup");
  const base64 = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 800;
    canvas.height = 600;
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  await takeFixturePhoto(
    page,
    meter.id,
    Buffer.from(base64, "base64"),
    "Neues Kamerafoto aufnehmen",
  );
  const image = page.locator(".image-stage img");
  await expect(image).toBeVisible();
  await expect(page.locator(".alert.success")).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Camera workspace" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Ablesebereiche", exact: true })
    .click();
  const stage = page.locator(".image-stage");
  const inspector = page.locator(".camera-inspector");
  await page.locator('[data-position="0"]').click();
  await page.locator(".digit-kinds button").first().click();
  const initial = (await image.boundingBox())!;
  await page.mouse.move(
    initial.x + 0.25 * initial.width,
    initial.y + 0.25 * initial.height,
  );
  await page.mouse.down();
  await page.mouse.move(
    initial.x + 0.5 * initial.width,
    initial.y + 0.5 * initial.height,
  );
  await page.mouse.up();
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(() => {
        const root = document.documentElement;
        return root.scrollWidth - root.clientWidth;
      }),
    ).toBeLessThanOrEqual(0);
    const bounds = (await stage.boundingBox())!;
    const photo = (await image.boundingBox())!;
    const tools = (await inspector.boundingBox())!;
    const frame = (await page.locator(".roi-box").boundingBox())!;
    const mirrors = (await page.locator(".mirror-toggles").boundingBox())!;
    const rotation = (await page
      .locator(".photo-orientation")
      .first()
      .boundingBox())!;
    expect(mirrors.x).toBeCloseTo(bounds.x, 0);
    expect(mirrors.y).toBeGreaterThan(bounds.y + bounds.height);
    expect(rotation.x).toBeGreaterThan(mirrors.x + mirrors.width);
    expect(rotation.x + rotation.width).toBeLessThanOrEqual(
      bounds.x + bounds.width + 1,
    );
    expect(mirrors.y + mirrors.height / 2).toBeCloseTo(
      rotation.y + rotation.height / 2,
      0,
    );
    expect(bounds.width / bounds.height).toBeCloseTo(1.55, 2);
    expect(photo.width / photo.height).toBeCloseTo(4 / 3, 2);
    expect((frame.x - photo.x) / photo.width).toBeCloseTo(0.25, 2);
    expect((frame.y - photo.y) / photo.height).toBeCloseTo(0.25, 2);
    expect(frame.width / photo.width).toBeCloseTo(0.25, 2);
    if (width === 1280) {
      expect(bounds.width).toBeGreaterThan(300);
      expect(tools.x).toBeGreaterThan(bounds.x + bounds.width);
    } else {
      expect(tools.y).toBeGreaterThan(bounds.y + bounds.height);
    }
  }
  await page.locator(".camera-tabs button").last().click();
  await expect(page.locator(".roi-box.overview-region")).toHaveCount(1);
  await page.locator(".camera-tabs button").first().click();
  await expect(page.locator(".automatic-reading")).toBeVisible();
  await expect(page.locator(".sidebar")).toHaveCount(1);
  await expect(page.locator(".roi-box")).toBeVisible();
});

test("uses a registered dial photo and hides reading areas when alignment fails", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Registered dial",
      quantity: "water",
      device: {
        name: "Dial camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.2/image.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}`;
  await page.goto("/");
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 120;
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  const image = Buffer.from(jpeg, "base64");
  const upload = async () => {
    const response = await page.request.post(`${path}/fixture-image`, {
      headers: { ...headers, "Content-Type": "image/jpeg" },
      data: image,
    });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const reference = await upload();
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: reference.id,
      regions: [
        {
          id: "dial",
          label: "Dial",
          kind: "dial",
          decimal_place: 0,
          x: 20,
          y: 20,
          width: 60,
          height: 60,
          zero_degrees: 0,
          clockwise: true,
        },
      ],
    },
  });
  expect(saved.ok()).toBe(true);
  const newer = await upload();
  let fail = false;
  let captureId = newer.id;
  await page.route("**/alignment-transform?*", (route) => {
    const url = new URL(route.request().url());
    expect(url.pathname).toContain(captureId);
    expect(url.searchParams.get("meter_id")).toBe(meter.id);
    expect(url.searchParams.get("revision")).toBe("1");
    return fail
      ? route.fulfill({ status: 422, json: {} })
      : route.fulfill({
          json: placement(
            [
              [1, 0, 0],
              [0, 1, 0],
            ],
            120,
            120,
          ),
        });
  });

  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page
    .locator(".usage-card")
    .filter({ hasText: "Registered dial" })
    .getByRole("button", { name: "View meter details" })
    .click();
  const transform = page.waitForRequest("**/alignment-transform?*");
  await page
    .getByRole("button", { name: "Meter settings", exact: true })
    .click();
  expect((await transform).url()).toContain(newer.id);
  await page
    .getByRole("button", { name: "Reading areas", exact: true })
    .click();
  await expect(page.locator(".roi-box.dial-frame")).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: "Save settings", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "View saved setup photo", exact: true }),
  ).toHaveCount(0);
  fail = true;
  await page.reload();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    newer.id,
  );
  await expect(
    page.getByText("This photo could not be aligned.", { exact: false }),
  ).toBeVisible();
  await expect(page.locator(".image-stage img")).toBeVisible();
  await expect(page.locator(".roi-box")).toHaveCount(0);
  await page.route(`**${path}/capture`, async (route) => {
    const fresh = await upload();
    captureId = fresh.id;
    await route.fulfill({
      json: { id: "fresh-dial", meter_id: meter.id, state: "queued" },
    });
  });
  await page.route("**/jobs/fresh-dial", (route) =>
    route.fulfill({
      json: {
        id: "fresh-dial",
        meter_id: meter.id,
        state: "succeeded",
        capture_id: captureId,
      },
    }),
  );
  fail = false;
  await page
    .getByRole("button", { name: "Light and picture", exact: true })
    .click();
  const nextRegistered = page.waitForRequest("**/alignment-transform?*");
  await page
    .getByRole("button", { name: "Take new photo", exact: true })
    .click();
  await nextRegistered;
  await page
    .getByRole("button", { name: "Reading areas", exact: true })
    .click();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    captureId,
  );
  await expect(page.locator(".roi-box.dial-frame")).toHaveCount(1);
});
