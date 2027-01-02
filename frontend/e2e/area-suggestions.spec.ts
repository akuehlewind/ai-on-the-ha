import { expect, test, type Page } from "@playwright/test";
import {
  answerPhotos,
  declineCameras,
  placement,
  readEveryArea,
  saveWithoutCheck,
  takeFixturePhoto,
} from "./photo-fixture";
import type { components } from "../src/generated-api";

type Region = components["schemas"]["Region"];
const headers = { Authorization: "Bearer test-only-workspace" };
const suggested: Region[] = [
  {
    id: "digit-two",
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
    id: "digit-one",
    label: "Ones",
    kind: "digit",
    decimal_place: 0,
    x: 60,
    y: 30,
    width: 20,
    height: 24,
    zero_degrees: 0,
    clockwise: true,
  },
];

async function createMeter(page: Page, name: string) {
  const response = await page.request.post("/api/v1/setup", {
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
  });
  expect(response.ok()).toBe(true);
  return response.json();
}

async function jpeg(page: Page, digits: boolean) {
  const base64 = await page.evaluate((digits) => {
    const canvas = document.createElement("canvas");
    canvas.width = 160;
    canvas.height = 100;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, 160, 100);
    if (digits) {
      context.fillStyle = "black";
      context.font = "24px sans-serif";
      context.fillText("25", 25, 50);
    }
    return canvas.toDataURL("image/jpeg").split(",")[1];
  }, digits);
  return Buffer.from(base64, "base64");
}

async function openSettings(page: Page, meterId: string) {
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto(`/#/meters/${meterId}/settings/reading-setup`);
}

/** A new meter takes its first photo when its settings are opened. */
const openWithPhoto = (page: Page, meterId: string, photo: Buffer) =>
  takeFixturePhoto(page, meterId, photo, () => openSettings(page, meterId));

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

/** The photo zooms to the areas once they are known. */
const zoomSettled = async (page: Page) => {
  await expect(page.locator(".photo-zoom output")).not.toHaveText("1.0×");
  await page
    .locator(".image-surface")
    .evaluate((surface) =>
      Promise.all(surface.getAnimations().map((item) => item.finished)),
    );
};

function mockSuggestions(
  page: Page,
  path: string,
  results: Region[][],
  uncertain: string[] = [],
) {
  const requests: {
    capture_id: string;
    rotation: number;
    flip_horizontal: boolean;
    flip_vertical: boolean;
  }[] = [];
  return page
    .route(`**${path}/area-suggestions*`, (route) => {
      expect(route.request().method()).toBe("POST");
      requests.push(route.request().postDataJSON());
      const regions =
        results[Math.min(requests.length - 1, results.length - 1)];
      return route.fulfill({
        json: {
          regions,
          uncertain_places: regions.length ? uncertain : [],
        },
      });
    })
    .then(() => requests);
}

test("suggests reading areas only when an image is available and retries on a new image", async ({
  page,
}) => {
  await declineCameras(page);
  const meter = await createMeter(page, "Suggested register");
  const path = `/api/v1/meters/${meter.id}`;
  const requests = await mockSuggestions(
    page,
    path,
    [[], suggested],
    [suggested[0].id],
  );
  await readEveryArea(page, [suggested[0].id]);
  await openSettings(page, meter.id);
  await button(page, "Reading areas").click();
  await expect(page.getByText("No camera photo yet")).toBeVisible();
  expect(requests).toHaveLength(0);
  await takeFixturePhoto(page, meter.id, await jpeg(page, false));
  await expect.poll(() => requests.length).toBe(1);
  await expect(
    page.getByText(
      "No reading areas found. Try a new photo or mark areas manually.",
    ),
  ).toBeVisible();
  await expect(page.locator(".roi-box")).toHaveCount(0);
  const picker = page.locator(".reference-head");
  await expect(picker).toHaveAttribute(
    "data-capture-id",
    requests[0].capture_id,
  );
  await button(page, "Light and picture").click();
  await takeFixturePhoto(page, meter.id, await jpeg(page, true));
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1].capture_id).not.toBe(requests[0].capture_id);
  expect(requests[1]).toEqual({
    capture_id: requests[1].capture_id,
    rotation: 0,
    flip_horizontal: false,
    flip_vertical: false,
  });
  await expect(page.locator(".roi-box")).toHaveCount(2);
  // One unclear digit can be confirmed by a person.
  await expect(button(page, "Save settings")).toBeDisabled();
  await button(page, "Confirm position").click();
  await expect(button(page, "Save settings")).toBeEnabled();
  expect(
    (await page.request.get(`${path}/profile`, { headers })).status(),
  ).toBe(404);
  await button(page, "Position 1").click();
  const frame = page.locator(".roi-box.current");
  await expect(frame).toBeVisible();
  await frame.scrollIntoViewIfNeeded();
  const before = (await frame.boundingBox())!;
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
  await expect
    .poll(async () => (await frame.boundingBox())!.x)
    .toBeGreaterThan(before.x);
  // The moved frame was read again, so the digit needs another look.
  await button(page, "Confirm position").click();
  await button(page, "Save settings").click();
  await expect(
    page.getByText("Reading areas saved.", { exact: true }),
  ).toBeVisible();
  const saved = await (
    await page.request.get(`${path}/profile`, { headers })
  ).json();
  expect(saved.reference_capture_id).toBe(requests[1].capture_id);
  expect(
    saved.regions.find((region: Region) => region.decimal_place === 0).x,
  ).toBeGreaterThan(suggested[1].x);
  await page.reload();
  await button(page, "Reading areas").click();
  await expect(page.locator(".roi-box")).toHaveCount(2);
  expect(requests).toHaveLength(2);
});

test("keeps saved reading areas until a replacement is explicitly accepted", async ({
  page,
}) => {
  const meter = await createMeter(page, "Saved register");
  const path = `/api/v1/meters/${meter.id}`;
  await openSettings(page, meter.id);
  const response = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: await jpeg(page, true),
  });
  expect(response.ok()).toBe(true);
  const capture = await response.json();
  const original = [
    { ...suggested[1], id: "original", label: "Original", x: 90 },
  ];
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: capture.id,
      regions: original,
    },
  });
  expect(saved.ok()).toBe(true);
  // The open page has no saved areas yet and may look for some. Only count what the next one does.
  await page.goto("about:blank");
  const requests = await mockSuggestions(
    page,
    path,
    [suggested],
    [suggested[0].id],
  );
  await openSettings(page, meter.id);
  await button(page, "Reading areas").click();
  const frame = page.locator(".roi-box");
  await expect(frame).toHaveCount(1);
  await expect(button(page, "Position 1")).toHaveAttribute("title", "Original");
  expect(requests).toHaveLength(0);
  await answerPhotos(page, meter.id, await jpeg(page, true));
  await button(page, "Detect reading areas again").click();
  await expect(frame).toHaveCount(2);
  const profile = async () =>
    (await page.request.get(`${path}/profile`, { headers })).json();
  expect((await profile()).regions).toEqual(original);
  await button(page, "Discard suggestions").click();
  await expect(frame).toHaveCount(1);
  await expect(button(page, "Position 1")).toHaveAttribute("title", "Original");
  expect((await profile()).regions).toEqual(original);

  await button(page, "Detect reading areas again").click();
  await expect(frame).toHaveCount(2);
  expect(requests).toHaveLength(2);
  await button(page, "Position 10").click();
  const selected = page.locator(".roi-box.current");
  await selected.scrollIntoViewIfNeeded();
  const before = (await selected.boundingBox())!;
  const image = (await page.locator(".roi-box").first().boundingBox())!;
  const scale = image.width / suggested[0].width;
  const previewResponse = page.waitForResponse((response) => {
    if (!response.url().endsWith(`${path}/preview-draft`) || !response.ok())
      return false;
    return response
      .request()
      .postDataJSON()
      .regions.some(
        (region: Region) => region.id === suggested[0].id && region.x >= 90,
      );
  });
  await page.mouse.move(
    before.x + before.width / 2,
    before.y + before.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    before.x + before.width / 2 + 70 * scale,
    before.y + before.height / 2,
  );
  await page.mouse.up();
  const preview = await previewResponse;
  let updated = preview.request().postDataJSON().regions as Region[];
  expect((await preview.json()).candidate_value).toBeNull();
  await expect(
    page.getByText("Unclear · adjust the frame", { exact: true }),
  ).toBeVisible();
  // Keep the unreadable frame selected throughout consecutive corrections.
  for (let attempt = 0; attempt < 2; attempt++) {
    await selected.scrollIntoViewIfNeeded();
    const start = (await selected.boundingBox())!;
    const previous = updated.find((region) => region.id === suggested[0].id)!;
    const nextPreview = page.waitForResponse((response) => {
      if (!response.url().endsWith(`${path}/preview-draft`) || !response.ok())
        return false;
      return response
        .request()
        .postDataJSON()
        .regions.some(
          (region: Region) =>
            region.id === previous.id && region.x > previous.x,
        );
    });
    await page.mouse.move(
      start.x + start.width / 2,
      start.y + start.height / 2,
    );
    await page.mouse.down();
    await page.mouse.move(
      start.x + start.width / 2 + 5 * scale,
      start.y + start.height / 2,
      { steps: 4 },
    );
    await expect
      .poll(async () => (await selected.boundingBox())!.x)
      .toBeGreaterThan(start.x);
    await page.mouse.up();
    const response = await nextPreview;
    updated = response.request().postDataJSON().regions as Region[];
    await expect(
      page.getByText("Unclear · adjust the frame", { exact: true }),
    ).toBeVisible();
    await expect(selected).toHaveCount(1);
    await expect
      .poll(async () => (await selected.boundingBox())!.x)
      .toBeGreaterThan(start.x);
  }
  // Two unclear digits cannot be confirmed, only one.
  await expect(button(page, "Save settings")).toBeDisabled();
  await expect(button(page, "Confirm position")).toHaveCount(0);
  await expect(page.locator(".next-step")).toContainText(
    "The meter is not readable.",
  );
  await readEveryArea(page, [suggested[0].id]);
  await selected.scrollIntoViewIfNeeded();
  const last = (await selected.boundingBox())!;
  const final = page.waitForRequest(`**${path}/preview-draft`);
  await page.mouse.move(last.x + last.width / 2, last.y + last.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    last.x + last.width / 2 + 3 * scale,
    last.y + last.height / 2,
  );
  await page.mouse.up();
  updated = (await final).postDataJSON().regions;
  await button(page, "Confirm position").click();
  await expect(button(page, "Save settings")).toBeEnabled();
  await button(page, "Save settings").click();
  await expect(frame).toHaveCount(2);
  await expect.poll(async () => (await profile()).revision).toBe(2);
  expect((await profile()).regions).toEqual(updated);
  await page.reload();
  await button(page, "Reading areas").click();
  await expect(frame).toHaveCount(2);
  expect((await profile()).regions).toEqual(updated);
  const events = await page.request.get(`${path}/baseline-events`, { headers });
  expect(events.ok()).toBe(true);
  expect((await events.json()).total).toBe(0);
  const meters = await page.request.get("/api/v1/meters", { headers });
  const current = (await meters.json()).items.find(
    (item: { id: string }) => item.id === meter.id,
  );
  expect(current.baseline_value).toBeNull();
  expect(current.last_delivery).toBeNull();
});

test("moves a small selected unreadable proposal without grabbing its resize handle", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 900 });
  const meter = await createMeter(page, "Small reading area");
  const path = `/api/v1/meters/${meter.id}`;
  const initial = { ...suggested[1], width: 4, height: 5 };
  await mockSuggestions(page, path, [[initial]]);
  await openWithPhoto(page, meter.id, await jpeg(page, false));
  await expect(page.locator(".roi-box")).toHaveCount(1);
  await button(page, "Position 1").click();
  const frame = page.locator(".roi-box.current");
  await expect(
    page.getByText("Unclear · adjust the frame", { exact: true }),
  ).toBeVisible();
  await zoomSettled(page);
  const scale = (await frame.boundingBox())!.width / initial.width;
  for (let attempt = 1; attempt <= 2; attempt++) {
    await frame.scrollIntoViewIfNeeded();
    const start = (await frame.boundingBox())!;
    await page.mouse.move(
      start.x + start.width / 2,
      start.y + start.height / 2,
    );
    await page.mouse.down();
    await page.mouse.move(
      start.x + start.width / 2 + 4 * scale,
      start.y + start.height / 2 + 2 * scale,
      { steps: 4 },
    );
    await expect
      .poll(async () => (await frame.boundingBox())!.x)
      .toBeGreaterThan(start.x);
    await page.mouse.up();
    await expect(frame).toHaveAttribute(
      "aria-label",
      `Ones, x ${initial.x + 4 * attempt}, y ${initial.y + 2 * attempt}, width ${initial.width}, height ${initial.height}`,
    );
    await expect(
      page.getByText("Unclear · adjust the frame", { exact: true }),
    ).toBeVisible();
  }
  const handle = (await frame.locator(".roi-resize").boundingBox())!;
  await page.mouse.move(
    handle.x + handle.width / 2,
    handle.y + handle.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    handle.x + handle.width / 2 + 6 * scale,
    handle.y + handle.height / 2 + 5 * scale,
  );
  await page.mouse.up();
  await expect(frame).toHaveAttribute(
    "aria-label",
    `Ones, x ${initial.x + 8}, y ${initial.y + 4}, width ${initial.width + 6}, height ${initial.height + 5}`,
  );
});

test("previews the detected orientation and restores the original on discard", async ({
  page,
}) => {
  const meter = await createMeter(page, "Sideways register");
  const path = `/api/v1/meters/${meter.id}`;
  await page.route(`**${path}/area-suggestions*`, (route) => {
    expect(new URL(route.request().url()).searchParams.get("auto_orient")).toBe(
      "true",
    );
    return route.fulfill({
      json: {
        regions: suggested,
        uncertain_places: [suggested[0].id],
        orientation: {
          rotation: 90,
          flip_horizontal: true,
          flip_vertical: false,
        },
      },
    });
  });
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  const image = page.locator(".image-stage img");
  await expect(image).toHaveJSProperty("naturalWidth", 100);
  await expect(button(page, "Mirror horizontally")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await button(page, "Rotate photo 90° clockwise").click();
  await expect(image).toHaveJSProperty("naturalWidth", 160);
  await takeFixturePhoto(page, meter.id, await jpeg(page, true));
  await expect(image).toHaveJSProperty("naturalWidth", 160);
  await expect(button(page, "Mirror vertically")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await button(page, "Discard suggestions").click();
  await expect(image).toHaveJSProperty("naturalWidth", 160);
  await expect(button(page, "Mirror horizontally")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
});

for (const activate of [false, true]) {
  test(
    "offers an interval after recognizing all positions · " +
      (activate ? "enable" : "later"),
    async ({ page }) => {
      await saveWithoutCheck(page);
      const meter = await createMeter(
        page,
        "Interval " + (activate ? "enabled" : "deferred"),
      );
      const path = "/api/v1/meters/" + meter.id;
      await mockSuggestions(page, path, [suggested], [suggested[0].id]);
      await page.route("**" + path + "/preview-draft", (route) => {
        const draft = route.request().postDataJSON();
        return route.fulfill({
          json: {
            capture_id: draft.capture_id,
            profile_revision: 0,
            candidate_value: "25",
            regions: draft.regions.map((r: Region) => ({
              ...r,
              digit: r.decimal_place ? 2 : 5,
            })),
            warnings: [],
            dx: 0,
            dy: 0,
          },
        });
      });
      await openWithPhoto(page, meter.id, await jpeg(page, true));
      await expect(page.locator(".area-suggestion-value")).toHaveText("25 m³");
      const captures = await (
        await page.request.get(path + "/captures", { headers })
      ).json();
      // Only the first setup starts automatic reading by itself.
      const earlier = await page.request.post(path + "/profiles", {
        headers,
        data: {
          expected_revision: 0,
          reference_capture_id: captures.items[0].id,
          regions: [],
        },
      });
      expect(earlier.ok()).toBe(true);
      await page.reload();
      // A complete reading needs no separate confirmation of its positions.
      await expect(page.locator(".area-suggestion-value")).toHaveText("25 m³");
      await expect(button(page, "Confirm position")).toHaveCount(0);
      await button(page, "Save settings").click();
      const dialog = page.getByRole("dialog", {
        name: "Enable automatic reading?",
      });
      await expect(dialog).toBeVisible();
      if (activate) {
        await dialog.getByRole("button", { name: "Capture interval" }).click();
        await page
          .getByRole("option", { name: "15 minutes", exact: true })
          .click();
        await dialog
          .getByRole("button", {
            name: "Enable automatic reading",
            exact: true,
          })
          .click();
      } else await dialog.getByRole("button", { name: "Later" }).click();
      await expect(dialog).toHaveCount(0);
      await page.locator(".breadcrumbs button").last().click();
      await expect(
        page.getByText("Reading areas saved.", { exact: true }),
      ).toHaveCount(0);
      const link = page.getByRole("link", { name: "Set capture interval" });
      if (activate) await expect(link).toHaveCount(0);
      else {
        await link.click();
        await expect(page.locator(".capture-interval-trigger")).toBeFocused();
        await expect(page.locator(".capture-interval-trigger")).toHaveText(
          "Off",
        );
      }
      const items = (
        await (await page.request.get("/api/v1/meters", { headers })).json()
      ).items;
      const updated = items.find(
        (item: { id: string }) => item.id === meter.id,
      );
      expect(updated.enabled).toBe(activate);
      expect(updated.baseline_value).toBe("25");
      const history = await (
        await page.request.get(path + "/baseline-events", { headers })
      ).json();
      expect(history.total).toBe(1);
      expect(history.items[0].capture_id).toBeTruthy();
      if (activate) expect(updated.interval_seconds).toBe(900);
    },
  );
}

test("keeps a late save confirmation out of the cameras view", async ({
  page,
}) => {
  const meter = await createMeter(page, "Delayed confirmation");
  await readEveryArea(page, [suggested[0].id]);
  const path = "/api/v1/meters/" + meter.id;
  await mockSuggestions(page, path, [suggested], [suggested[0].id]);
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  await button(page, "Confirm position").click();
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**" + path + "/profiles", async (route) => {
    await gate;
    await route.fallback();
  });
  const pending = page.waitForRequest(
    (req) => req.method() === "POST" && req.url().endsWith(path + "/profiles"),
  );
  await button(page, "Save settings").click();
  await pending;
  await button(page, "Cameras").click();
  const saved = page.waitForResponse((resp) =>
    resp.url().endsWith(path + "/profiles"),
  );
  release();
  expect((await saved).ok()).toBe(true);
  await expect(
    page.getByRole("heading", { level: 1, name: "Cameras" }),
  ).toBeVisible();
  await expect(page.locator(".alert.success")).toHaveCount(0);
  await page.goBack();
  await expect(
    page.getByRole("heading", { level: 1, name: "Delayed confirmation" }),
  ).toBeVisible();
  await expect(page.locator(".alert.success")).toHaveCount(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("coalesces orientation edits and detects on the final manually oriented photo", async ({
  page,
}) => {
  const meter = await createMeter(page, "Mirrored register");
  const requests = await mockSuggestions(page, "/api/v1/meters/" + meter.id, [
    suggested,
  ]);
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  await expect(page.locator(".roi-box")).toHaveCount(2);
  await button(page, "Rotate photo 90° clockwise").click();
  await button(page, "Mirror horizontally").click();
  await button(page, "Mirror vertically").click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1]).toMatchObject({
    rotation: 90,
    flip_horizontal: true,
    flip_vertical: true,
  });
  await expect(button(page, "Mirror vertically")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("the photo cannot be mirrored again until its suggestions are there", async ({
  page,
}) => {
  const meter = await createMeter(page, "Delayed suggestions");
  const path = "/api/v1/meters/" + meter.id;
  let release!: () => void;
  const delayed = new Promise<void>((resolve) => {
    release = resolve;
  });
  let calls = 0;
  await page.route("**" + path + "/area-suggestions*", async (route) => {
    const call = ++calls;
    if (call === 2) await delayed;
    await route.fulfill({
      json: {
        regions: [
          {
            ...suggested[1],
            label: "Result " + call,
          },
        ],
        uncertain_places: [],
      },
    });
  });
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  await expect(page.locator(".roi-box")).toHaveCount(1);
  try {
    await button(page, "Mirror horizontally").click();
    await expect.poll(() => calls).toBe(2);
    await expect(button(page, "Mirror vertically")).toBeDisabled();
  } finally {
    release();
  }
  await button(page, "Mirror vertically").click();
  await expect.poll(() => calls).toBe(3);
  await expect(button(page, "Position 1")).toHaveAttribute("title", "Result 3");
});

test("suggests areas for a new photo that saved areas no longer fit", async ({
  page,
}) => {
  const meter = await createMeter(page, "Moved register");
  const path = "/api/v1/meters/" + meter.id;
  await openSettings(page, meter.id);
  const reference = await page.request.post(path + "/fixture-image", {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: await jpeg(page, true),
  });
  const original = [
    { ...suggested[1], id: "original", label: "Original", x: 90 },
  ];
  const saved = await page.request.post(path + "/profiles", {
    headers,
    data: {
      expected_revision: 0,
      auto_register: true,
      reference_capture_id: (await reference.json()).id,
      regions: original,
    },
  });
  expect(saved.ok()).toBe(true);
  let aligned = true;
  await page.route("**/alignment-transform?*", (route) =>
    aligned
      ? route.fulfill({
          json: placement(
            [
              [1, 0, 0],
              [0, 1, 0],
            ],
            160,
            100,
          ),
        })
      : route.fulfill({
          status: 422,
          json: {
            error: { code: "alignment_failed", message: "Alignment failed." },
          },
        }),
  );
  const requests = await mockSuggestions(page, path, [suggested]);
  await page.reload();
  const frames = page.locator(".roi-box");
  await expect(frames).toHaveCount(1);
  await takeFixturePhoto(page, meter.id, await jpeg(page, true));
  await expect(frames).toHaveCount(1);
  expect(requests).toHaveLength(0);

  aligned = false;
  await takeFixturePhoto(page, meter.id, await jpeg(page, true));
  await expect(frames).toHaveCount(2);
  expect(requests).toHaveLength(1);
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    requests[0].capture_id,
  );
  await button(page, "Discard suggestions").click();
  await expect(
    page.getByText("This photo could not be aligned.", { exact: false }),
  ).toBeVisible();
  const profile = await page.request.get(path + "/profile", { headers });
  expect((await profile.json()).regions).toEqual(original);
  expect(requests).toHaveLength(1);
});

test("suggests areas on a new photo after the empty draft was rotated", async ({
  page,
}) => {
  const meter = await createMeter(page, "Rotated empty register");
  const requests = await mockSuggestions(page, "/api/v1/meters/" + meter.id, [
    [],
    [],
    suggested,
  ]);
  await openWithPhoto(page, meter.id, await jpeg(page, false));
  await expect.poll(() => requests.length).toBe(1);
  await button(page, "Rotate photo 90° clockwise").click();
  await expect.poll(() => requests.length).toBe(2);
  await takeFixturePhoto(page, meter.id, await jpeg(page, true));
  await expect(page.locator(".roi-box")).toHaveCount(2);
  expect(requests).toHaveLength(3);
  expect(requests[2].rotation).toBe(90);
});

test("detecting areas again also corrects the orientation of a saved meter", async ({
  page,
}) => {
  const meter = await createMeter(page, "Turned register");
  await readEveryArea(page);
  const path = `/api/v1/meters/${meter.id}`;
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  const captures = await (
    await page.request.get(`${path}/captures`, { headers })
  ).json();
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: captures.items[0].id,
      rotation: 90,
      regions: [{ ...suggested[1], id: "original", label: "Original" }],
    },
  });
  expect(saved.ok()).toBe(true);
  const orientation = {
    rotation: 0,
    flip_horizontal: false,
    flip_vertical: false,
  };
  const requests: URL[] = [];
  await page.route(`**${path}/area-suggestions*`, (route) => {
    requests.push(new URL(route.request().url()));
    return route.fulfill({
      json: { regions: suggested, uncertain_places: [], orientation },
    });
  });
  const profile = async () =>
    (await page.request.get(`${path}/profile`, { headers })).json();
  await page.reload();
  await button(page, "Reading areas").click();
  await expect(page.locator(".roi-box")).toHaveCount(1);
  // The page before the reload may still have looked for areas in its first photo.
  requests.length = 0;
  await answerPhotos(page, meter.id, await jpeg(page, true));
  await button(page, "Detect reading areas again").click();
  await expect(page.locator(".roi-box")).toHaveCount(2);
  expect(requests).toHaveLength(1);
  expect(requests[0].searchParams.get("auto_orient")).toBe("true");
  expect((await profile()).rotation).toBe(90);
  await button(page, "Save settings").click();
  await expect.poll(async () => (await profile()).revision).toBe(2);
  expect((await profile()).rotation).toBe(0);
  expect((await profile()).regions).toEqual(suggested);
});

test("detects areas when the settings of a new meter are opened from the overview", async ({
  page,
}) => {
  const meter = await createMeter(page, "Untouched register");
  const path = `/api/v1/meters/${meter.id}`;
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  let requests = 0;
  await page.route(`**${path}/area-suggestions*`, async (route) => {
    requests++;
    // Detection takes longer than loading the meter again.
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route
      .fulfill({ json: { regions: suggested, uncertain_places: [] } })
      .catch(() => {});
  });
  await page.goto("/#/overview");
  await page.reload();
  await page
    .getByRole("article")
    .filter({ hasText: "Untouched register" })
    .getByRole("button", { name: "View meter details" })
    .click();
  await button(page, "Meter settings").click();
  await expect(page.locator(".roi-box")).toHaveCount(2);
  expect(requests).toBe(1);
});

test("shows detected values in the photo until manual editing starts", async ({
  page,
}) => {
  const meter = await createMeter(page, "Result register");
  const path = `/api/v1/meters/${meter.id}`;
  const dial: Region = {
    ...suggested[1],
    id: "dial-tenth",
    label: "Tenths",
    kind: "dial",
    decimal_place: -1,
    x: 100,
    y: 30,
    width: 24,
  };
  await mockSuggestions(page, path, [[...suggested, dial]]);
  const digits: Record<string, number | null> = {
    "digit-two": 2,
    "digit-one": null,
    "dial-tenth": 7,
  };
  await page.route(`**${path}/preview-draft`, (route) => {
    const body = route.request().postDataJSON();
    return route.fulfill({
      json: {
        capture_id: body.capture_id,
        profile_revision: 0,
        candidate_value: null,
        status: "needs_review",
        warnings: [],
        dx: 0,
        dy: 0,
        learned_digits: [],
        reason: "",
        regions: body.regions.map((region: Region) => ({
          id: region.id,
          label: region.label,
          width: region.width,
          height: region.height,
          mean_brightness: 50,
          digit: digits[region.id],
          example: null,
          can_label: true,
          guidance: "",
        })),
      },
    });
  });
  await openWithPhoto(page, meter.id, await jpeg(page, true));

  const results = page.locator(".result-region");
  const zeroMarks = page.locator(".roi-zero");
  await expect(page.locator(".roi-value")).toHaveText(["2", "?", "7"]);
  await expect(results.nth(0)).toHaveAccessibleName(/Detected · 2$/);
  await expect(results.nth(1)).toHaveAccessibleName(/Unclear/);
  await expect(results.nth(1)).toHaveCSS("border-style", "dashed");
  await expect(zeroMarks).toHaveCount(0);
  await expect(page.locator(".roi-resize")).toHaveCount(0);

  // The explicit switch opens the unchanged editing view and leads back.
  await button(page, "Adjust manually").click();
  await expect(results).toHaveCount(0);
  await expect(zeroMarks).toHaveCount(1);
  await button(page, "Show detected values").click();
  await expect(results).toHaveCount(3);

  // Selecting a frame edits it, and clearing the selection stays in that view.
  await results.nth(2).click();
  await expect(page.locator(".roi-box.current")).toHaveCount(1);
  await expect(results).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.locator(".roi-box.current")).toHaveCount(0);
  await expect(results).toHaveCount(0);

  await button(page, "Discard suggestions").click();
  await expect(button(page, "Show detected values")).toHaveCount(0);
});

test("blocks accepting suggestions with a missing position", async ({
  page,
}) => {
  const meter = await createMeter(page, "Incomplete register");
  const path = `/api/v1/meters/${meter.id}`;
  await mockSuggestions(page, path, [
    [suggested[1], { ...suggested[0], decimal_place: 2 }],
  ]);
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  const review = page.locator(".area-suggestion-review");
  await expect(page.locator(".digit-status")).toHaveText(
    "Mark the missing positions: 10 m³.",
  );
  await expect(button(page, "Save settings")).toBeDisabled();
  await expect(review.locator(".area-suggestion-value")).toHaveCount(0);
});

test("shows that detection is running and how it ended", async ({ page }) => {
  const meter = await createMeter(page, "Feedback register");
  await readEveryArea(page);
  const path = `/api/v1/meters/${meter.id}`;
  let answer = (_: Region[]) => {};
  await page.route(`**${path}/area-suggestions*`, async (route) => {
    const regions = await new Promise<Region[]>((resolve) => {
      answer = resolve;
    });
    await route.fulfill({ json: { regions, uncertain_places: [] } });
  });
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  const progress = page.locator(".photo-progress");
  const outcome = page.locator(".area-detection-status");
  await expect(progress).toHaveText("Detecting reading areas…");
  await expect(
    page.getByRole("heading", { name: "Setting up your meter…" }),
  ).toBeVisible();
  await expect(button(page, "Take new photo")).toBeDisabled();
  await expect(button(page, "Save settings")).toBeDisabled();
  await expect(outcome).toHaveCount(0);
  answer([]);
  await expect(progress).toHaveCount(0);
  await expect(outcome).toHaveText(/^No reading areas found/);

  // A retry replaces the previous outcome while it is running.
  await answerPhotos(page, meter.id, await jpeg(page, true));
  const detected = page.waitForRequest("**/area-suggestions*");
  await button(page, "Detect reading areas automatically").click();
  await expect(progress).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Setting up your meter…" }),
  ).toBeVisible();
  await expect(progress).toHaveText("Detecting reading areas…");
  await expect(outcome).toHaveCount(0);
  await detected;
  answer(suggested);
  await expect(progress).toHaveCount(0);
  await expect(outcome).toHaveText(/^Reading areas detected/);
  await expect(outcome).toHaveClass(/ready/);

  // Rotating the photo starts another detection with the same feedback.
  await button(page, "Rotate photo 90° clockwise").click();
  await expect(progress).toBeVisible();
  answer(suggested);
  await expect(progress).toHaveCount(0);
  await expect(outcome).toHaveText(/^Reading areas detected/);
});

test("sets up a new meter with a single confirmation", async ({ page }) => {
  const meter = await createMeter(page, "Hands-free register");
  await saveWithoutCheck(page);
  const path = `/api/v1/meters/${meter.id}`;
  await page.route(`**${path}/area-suggestions*`, (route) =>
    route.fulfill({
      json: {
        regions: suggested,
        uncertain_places: [suggested[0].id],
        orientation: {
          rotation: 90,
          flip_horizontal: false,
          flip_vertical: false,
        },
      },
    }),
  );
  await page.route(`**${path}/preview-draft`, (route) => {
    const draft = route.request().postDataJSON();
    return route.fulfill({
      json: {
        capture_id: draft.capture_id,
        profile_revision: 0,
        candidate_value: "25",
        regions: draft.regions.map((region: Region) => ({
          ...region,
          digit: region.decimal_place ? 2 : 5,
        })),
        warnings: [],
        dx: 0,
        dy: 0,
      },
    });
  });
  // The photo, the turn and the detection need no action.
  await openWithPhoto(page, meter.id, await jpeg(page, true));
  await expect(page.locator(".photo-turning")).toHaveCount(1);
  await expect(page.locator(".photo-turning")).toHaveCount(0);
  await expect(page.locator(".image-stage img")).toHaveJSProperty(
    "naturalWidth",
    100,
  );
  await expect(page.locator(".area-suggestion-value")).toHaveText("25 m³");
  await button(page, "Looks right, start reading").click();
  await expect(page.locator(".alert.success")).toHaveText(
    /^Setup complete\. .* Interval: 5 minutes\./,
  );
  await expect(button(page, "Meter settings")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const { items } = await (
    await page.request.get("/api/v1/meters", { headers })
  ).json();
  expect(items.find((item: { id: string }) => item.id === meter.id)).toEqual(
    expect.objectContaining({
      enabled: true,
      interval_seconds: 300,
      baseline_value: "25",
    }),
  );
});

test("lets a person continue when the first photo fails", async ({ page }) => {
  const meter = await createMeter(page, "Unreachable register");
  await page.route(`**/meters/${meter.id}/capture`, (route) =>
    route.fulfill({
      status: 503,
      json: {
        error: { code: "queue_full", message: "Capture queue is full." },
      },
    }),
  );
  await openSettings(page, meter.id);
  await expect(page.locator(".alert.danger")).toContainText(
    "Capture queue is full.",
  );
  await expect(page.getByText("No camera photo yet")).toBeVisible();
  await expect(page.locator(".photo-progress")).toHaveCount(0);
  await expect(button(page, "Take new photo")).toBeEnabled();
});
