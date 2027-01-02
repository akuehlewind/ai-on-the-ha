import { expect, test, type Page } from "@playwright/test";
import { takeFixturePhoto } from "./photo-fixture";

const headers = { Authorization: "Bearer test-only-workspace" };
const center = { x: 400, y: 300 };
const at = (angle: number, radius: number) => ({
  x: center.x + radius * Math.sin((angle * Math.PI) / 180),
  y: center.y - radius * Math.cos((angle * Math.PI) / 180),
});
const suggestion = {
  rotation: 0,
  width: 800,
  height: 600,
  circle: { ...center, radius: 230 },
  scales: [
    {
      ...center,
      marks: [
        { ...at(225, 172), value: 0 },
        { ...at(135, 172), value: 10 },
      ],
    },
  ],
  readings: [],
  unit: "bar",
};

/** A pressure gauge from 0 to 10. */
async function gaugePhoto(page: Page, value: number) {
  const base64 = await page.evaluate((value) => {
    const canvas = document.createElement("canvas");
    canvas.width = 800;
    canvas.height = 600;
    const pen = canvas.getContext("2d")!;
    pen.fillStyle = "#778";
    pen.fillRect(0, 0, 800, 600);
    pen.translate(400, 300);
    pen.fillStyle = "#eee";
    pen.beginPath();
    pen.arc(0, 0, 230, 0, 7);
    pen.fill();
    pen.strokeStyle = pen.fillStyle = "#111";
    const turned = (angle: number, draw: () => void) => {
      pen.save();
      pen.rotate((angle * Math.PI) / 180);
      draw();
      pen.restore();
    };
    for (let number = 0; number <= 10; number++)
      turned(225 + number * 27, () => pen.fillRect(-2, -210, 4, 24));
    pen.font = "26px sans-serif";
    pen.fillText("bar", -18, 90);
    turned(225 + value * 27, () => {
      pen.beginPath();
      pen.moveTo(-6, 45);
      pen.lineTo(6, 45);
      pen.lineTo(1.5, -195);
      pen.lineTo(-1.5, -195);
      pen.fill();
    });
    pen.beginPath();
    pen.arc(0, 0, 15, 0, 7);
    pen.fill();
    return canvas.toDataURL("image/jpeg", 0.95).split(",")[1];
  }, value);
  return Buffer.from(base64, "base64");
}

const suggest = (page: Page, answer: object) =>
  page.route("**/gauge-suggestion", (route) => route.fulfill({ json: answer }));

async function openGauge(
  page: Page,
  name: string,
  value: number,
  unit = "psi",
  board = "external-camera",
) {
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/");
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name,
      quantity: "gauge",
      unit,
      device: {
        board,
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(response.ok()).toBe(true);
  const meter = await response.json();
  const photo = await gaugePhoto(page, value);
  await takeFixturePhoto(page, meter.id, photo, async () => {
    await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  });
  return meter;
}

const status = (page: Page) => page.locator(".next-step [role=status]");
const save = (page: Page) =>
  page.getByRole("button", {
    name: /^(Save settings|Looks right, start reading)$/,
  });

test("a gauge is one of the choices for a new meter", async ({ page }) => {
  await openGauge(page, "Choices", 4);
  await page.goto("/#/overview");
  await page.getByRole("button", { name: "Add meter" }).first().click();
  const types = page.getByRole("radiogroup", { name: "Meter type" });
  await expect(types.locator("label")).toHaveText([
    "Water",
    "Gas",
    "Energy",
    "Gauge with a needle",
    "Generic meter",
  ]);
  await types.getByText("Gauge with a needle").click();
  await expect(page.getByRole("textbox", { name: "Meter name" })).toHaveValue(
    /^Gauge with a needle/,
  );
  await expect(page.getByRole("button", { name: /Unit/ })).toContainText("bar");
  await expect(page.getByText(/Not for medical or safety/)).toBeVisible();
});

test("a gauge is set up by itself and shows the course of its values", async ({
  page,
}) => {
  await suggest(page, suggestion);
  const wrong: string[] = [];
  page.on("request", (request) => {
    if (
      /area-suggestions|preview-draft|outline|\/usage\?|aligned-image|alignment-transform/.test(
        request.url(),
      )
    )
      wrong.push(request.url());
  });
  const meter = await openGauge(page, "Air tank", 4);
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await expect(page.locator(".gauge-needle")).toHaveCount(1);
  // More numbers are offered only to someone who corrects the value.
  const more = page.getByRole("button", { name: "Add number" });
  const seen = page.getByRole("textbox", { name: "Value shown in the photo" });
  await seen.fill("4");
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await expect(more).toHaveCount(0);
  await seen.fill("4.4");
  await expect(more).toBeVisible();
  await seen.fill("");
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await save(page).click();
  await expect(page.getByText(/^Setup complete/)).toBeVisible();
  await expect(page.locator(".usage-amount")).toHaveText("4.0 bar");
  const course = page.getByRole("slider", { name: "Course of the values" });
  await expect(course).toHaveAttribute(
    "aria-valuetext",
    "Lowest 4.0 bar · highest 4.0 bar",
  );
  await course.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(course).toHaveAttribute("aria-valuetext", /· 4 bar$/);

  // Below zero is possible, but only on the scale.
  await page.getByRole("button", { name: "Correct current reading" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/Confirmed meter value/).fill("-1");
  await dialog.getByRole("button", { name: "Save reading" }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "The value is not on the scale.",
  );
  await dialog.getByLabel(/Confirmed meter value/).fill("5.5");
  await dialog.getByRole("button", { name: "Save reading" }).click();
  await expect(page.locator(".usage-amount")).toHaveText("5.5 bar");

  // The saved scale and its photo are shown again, and nothing has to be saved.
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await expect(save(page)).toBeDisabled();
  await expect(
    page.getByRole("textbox", { name: "End of the scale" }),
  ).toHaveValue("10");
  await expect(page.getByText(/^Maximum consumption/)).toHaveCount(0);
  const photo = await gaugePhoto(page, 7);
  await takeFixturePhoto(page, meter.id, photo);
  await expect(status(page)).toHaveText("Preview · 7.0 bar");
  await save(page).click();
  await expect(page.getByText("Settings saved.")).toBeVisible();
  expect(wrong.filter((url) => url.includes(meter.id))).toEqual([]);
});

test("a scale without readable numbers is set by hand", async ({ page }) => {
  await suggest(page, { ...suggestion, scales: [], unit: null });
  await openGauge(page, "By hand", 4);
  await expect(page.getByText(/^The numbers could not be read/)).toBeVisible();
  const end = page.getByRole("textbox", { name: "End of the scale" });
  await end.fill("twenty");
  await expect(status(page)).toHaveText(/^Enter numbers only/);
  await expect(save(page)).toBeDisabled();
  await end.fill("20");
  await expect(status(page)).toHaveText("Preview · 8.0 psi");

  // The typed value has to match the needle.
  const seen = page.getByRole("textbox", { name: "Value shown in the photo" });
  await seen.fill("15");
  await expect(status(page)).toHaveText("The needle is not clearly visible.");
  await seen.fill("8");
  await expect(status(page)).toHaveText("Preview · 8.0 psi");

  // Moving the end of the scale changes the value.
  const point = page.getByRole("button", { name: "End of the scale" });
  await point.focus();
  for (let i = 0; i < 6; i++) await page.keyboard.press("Shift+ArrowUp");
  await expect(status(page)).toHaveText(/Preview · 8\.[2-9] psi|Preview · 9/);
  await page.getByRole("button", { name: "Add number" }).click();
  await expect(status(page)).toHaveText(/^Enter numbers only/);
  await page.getByRole("textbox", { name: "Position 2" }).fill("30");
  await expect(status(page)).toHaveText(
    "The numbers must rise or fall along the scale.",
  );
  await page.getByRole("button", { name: "Remove 30" }).click();
  await save(page).click();
  await expect(page.getByText(/^Setup complete/)).toBeVisible();
});

test("turning the photo keeps the points on the scale", async ({ page }) => {
  await suggest(page, suggestion);
  await openGauge(page, "Turned", 6);
  await expect(status(page)).toHaveText("Preview · 6.0 bar");
  await page
    .getByRole("button", { name: "Rotate photo 90° clockwise" })
    .click();
  await expect(status(page)).toHaveText("Preview · 6.0 bar");
  await expect(page.locator(".gauge-lines")).toHaveAttribute(
    "viewBox",
    "0 0 600 800",
  );
});

test("a failed search and a failed check are explained", async ({ page }) => {
  await page.route("**/gauge-suggestion", (route) => route.abort());
  await openGauge(page, "Failed", 4);
  await expect(page.getByText(/^The numbers could not be read/)).toBeVisible();
  await expect(status(page)).toHaveText(/^Preview · /);
  await page.route("**/gauge", (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "camera_shared",
          message: "Another meter uses this camera. Its light was not changed.",
        },
      },
    }),
  );
  await save(page).click();
  await expect(page.getByText(/^Another meter uses this camera/)).toBeVisible();
  await expect(save(page)).toBeEnabled();
});

const twoScales = {
  ...suggestion,
  scales: [
    suggestion.scales[0],
    {
      ...center,
      marks: [
        { ...at(225, 120), value: 0 },
        { ...at(135, 120), value: 145 },
      ],
    },
  ],
};

test("the chosen scale stays with a new photo, another page and a turn", async ({
  page,
}) => {
  await suggest(page, twoScales);
  const meter = await openGauge(page, "Two scales", 4);
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await page
    .getByRole("button", { name: "Rotate photo 90° clockwise" })
    .click();
  await page.getByRole("button", { name: /Which scale/ }).click();
  await page.getByRole("option", { name: /145/ }).click();
  // The other scale has another unit, which cannot be changed later.
  await expect(status(page)).toHaveText("Choose the unit of this scale.");
  await expect(save(page)).toBeDisabled();
  await page.getByRole("button", { name: /Unit$/ }).click();
  await page.getByRole("option", { name: "psi" }).click();
  await expect(status(page)).toHaveText("Preview · 58 psi");

  const end = page.getByRole("textbox", { name: "End of the scale" });
  await page.goto(`/#/meters/${meter.id}`);
  await expect(
    page.getByRole("heading", { name: "Course of the values" }),
  ).toBeVisible();
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(end).toHaveValue("145");
  await expect(status(page)).toHaveText("Preview · 58 psi");
  await save(page).click();
  await expect(page.getByText(/^Setup complete/)).toBeVisible();

  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(status(page)).toHaveText("Preview · 58 psi");
  await takeFixturePhoto(page, meter.id, await gaugePhoto(page, 6));
  await expect(status(page)).toHaveText("Preview · 87 psi");
  await expect(end).toHaveValue("145");
});

test("a scale is saved only in a light that was checked", async ({ page }) => {
  let photo: Buffer | undefined;
  let searches = 0;
  await page.route("**/gauge-suggestion", (route) => {
    searches++;
    return route.fulfill({ json: suggestion });
  });
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const json = await response.json();
    for (const device of json.items)
      if (device.board === "esp32cam-ai-thinker")
        Object.assign(device, { native_host: "192.168.10.2", dimmable: true });
    await route.fulfill({ response, json });
  });
  await page.route("**/devices/reachability", async (route) => {
    const response = await page.request.get("/api/v1/devices", { headers });
    const { items } = await response.json();
    await route.fulfill({
      json: Object.fromEntries(
        items.map((device: { id: string }) => [device.id, "online"]),
      ),
    });
  });
  await page.route("**/photo-settings", (route) =>
    route.fulfill({
      json: {
        flash: 50,
        brightness: 100,
        contrast: 100,
        sharpness: 100,
        exposure_mode: "auto",
        exposure_value: 300,
        exposure_compensation: 0,
        sensor_gain: -1,
        light_settle_ms: 750,
      },
    }),
  );
  await page.route("**/trial-photo*", (route) =>
    photo
      ? route.fulfill({ contentType: "image/jpeg", body: photo })
      : route.fulfill({
          status: 502,
          json: { error: { code: "photo_timeout" } },
        }),
  );
  await openGauge(page, "Light", 4, "bar", "esp32cam-ai-thinker");
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  await page.getByRole("button", { name: "Light and picture" }).click();
  const brightness = page.getByRole("slider", { name: "Brightness" });
  await brightness.fill("150");
  await expect(page.getByText(/trial photo failed/)).toBeVisible();
  await expect(status(page)).toHaveText(/^There is no photo in this light yet/);
  await expect(save(page)).toBeDisabled();

  photo = await gaugePhoto(page, 4);
  await page.route("**/gauge-preview", (route) =>
    route.fulfill({ json: { value: "4.0", needle: 333, problem: null } }),
  );
  let trial: string | undefined;
  await page.route("**/gauge", async (route) => {
    trial = route.request().postDataJSON().trial_id;
    await route.fulfill({
      status: 409,
      json: { error: { code: "camera_shared", message: "Not now." } },
    });
  });
  await brightness.fill("140");
  await expect(status(page)).toHaveText("Preview · 4.0 bar");
  const before = searches;
  await save(page).click();
  await expect(page.getByText("Not now.")).toBeVisible();
  expect(trial).toBeTruthy();
  expect(searches).toBe(before);
});

test("light and photos wait while the scale is detected", async ({ page }) => {
  await page.route("**/gauge-suggestion", () => undefined);
  await openGauge(page, "Searching", 4);
  await expect(
    page.getByText("Detecting the scale…").filter({ visible: true }).first(),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Take new photo" }),
  ).toBeDisabled();
});

for (const [interval, lines] of [
  [3600, 1],
  [300, 24],
])
  test(`values every ${interval} seconds are connected only without a gap`, async ({
    page,
  }) => {
    await suggest(page, suggestion);
    const meter = await openGauge(page, `Every ${interval}`, 4);
    const start = Date.UTC(2026, 0, 15) / 1000;
    await page.route("**/measurements?*", (route) =>
      route.fulfill({
        json: {
          start,
          end: start + 86400,
          step: 900,
          low: "2",
          high: "5",
          points: Array.from({ length: 24 }, (_, hour) => ({
            start: start + hour * 3600,
            low: 2 + (hour % 4),
            high: 2 + (hour % 4),
            last: 2 + (hour % 4),
          })),
        },
      }),
    );
    await page.request.patch(`/api/v1/meters/${meter.id}`, {
      headers,
      data: { interval_seconds: interval },
    });
    await page.goto(`/#/meters/${meter.id}`);
    await page.reload();
    await expect(page.locator(".course-lines polyline")).toHaveCount(lines);
    // In one column the list of values comes after the course and the photo.
    await page.setViewportSize({ width: 375, height: 900 });
    const tops = await page
      .locator(".dashboard-grid.usage")
      .evaluate((grid) =>
        [
          ".consumption",
          ".current-reading",
          ".latest-meter-photo",
          ".logbook",
        ].map((part) => grid.querySelector(part)!.getBoundingClientRect().top),
      );
    expect(tops).toEqual([...tops].sort((a, b) => a - b));
    expect(new Set(tops).size).toBe(4);
    // The times stay in the order of the course in languages written from the right.
    await page.evaluate(() => (document.documentElement.dir = "rtl"));
    const [earliest, newest] = await Promise.all(
      [0, 3].map((index) =>
        page.locator(".course .axis span").nth(index).boundingBox(),
      ),
    );
    expect(earliest!.x).toBeLessThan(newest!.x);
    await page.evaluate(() => (document.documentElement.dir = "ltr"));
    // The value appears beside the point and never covers it.
    await page.goto("/#/overview");
    const card = page.locator(".usage-gauge").first();
    const chart = card.locator(".course-lines");
    const label = card.locator(".chart-value");
    await expect(label).toHaveCount(0);
    for (const x of [1, 160]) {
      await chart.hover({ position: { x, y: 60 } });
      await expect(label).toBeVisible();
      const [point, text, area] = (
        await Promise.all(
          [chart.locator("i"), label, chart].map((part) => part.boundingBox()),
        )
      ).map((box) => box!);
      expect(
        text.x + text.width <= point.x + 1 ||
          text.x >= point.x + point.width - 1 ||
          text.y + text.height <= point.y + 1 ||
          text.y >= point.y + point.height - 1,
      ).toBe(true);
      expect(text.x).toBeGreaterThanOrEqual(area.x - 1);
      expect(text.x + text.width).toBeLessThanOrEqual(area.x + area.width + 1);
    }
  });

test("a camera that cannot be reached is named, and its photo follows by itself", async ({
  page,
}) => {
  let state = "offline";
  await page.route("**/devices/reachability", async (route) => {
    const response = await page.request.get("/api/v1/devices", { headers });
    const { items } = await response.json();
    await route.fulfill({
      json: Object.fromEntries(
        items.map((device: { id: string }) => [device.id, state]),
      ),
    });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Unreachable",
      quantity: "gauge",
      unit: "bar",
      device: {
        board: "external-camera",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  const meter = await response.json();
  let photos = 0;
  await page.route(`**/meters/${meter.id}/capture`, (route) => {
    photos++;
    return route.fulfill({
      status: 503,
      json: { error: { code: "camera_unreachable" } },
    });
  });
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  await expect(page.getByText(/cannot be reached right now/)).toBeVisible();
  await expect(page.getByText("Connect a camera first")).toHaveCount(0);
  await expect(page.getByText(/This takes a moment/)).toHaveCount(0);
  const before = photos;
  state = "address_reachable";
  await expect(page.getByText(/cannot be reached right now/)).toHaveCount(0, {
    timeout: 45_000,
  });
  await expect.poll(() => photos).toBe(before + 1);
});

test("a photo that could not be read names the reason", async ({ page }) => {
  const meter = await openGauge(page, "Reflection", 4, "bar");
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const json = await response.json();
    for (const item of json.items)
      if (item.id === meter.id)
        Object.assign(item, {
          latest_analysis: "unreadable",
          latest_analysis_reason: "The needle is not clearly visible.",
        });
    await route.fulfill({ response, json });
  });
  await page.goto(`/#/meters/${meter.id}`);
  await page.reload();
  await expect(
    page.getByText("The last photo could not be read."),
  ).toBeVisible();
  await expect(
    page.getByText("The needle is not clearly visible."),
  ).toBeVisible();
});

test("a gauge is locked until its first value, but not while it is adjusted", async ({
  page,
}) => {
  await suggest(page, suggestion);
  let read = () => {};
  let gate = new Promise<void>((resolve) => (read = resolve));
  await page.route("**/gauge-preview", async (route) => {
    await gate;
    await route.fallback();
  });
  await openGauge(page, "Locked gauge", 4);
  const progress = page.locator(".photo-progress");
  const turn = page.getByRole("button", { name: "Rotate photo 90° clockwise" });
  const locked = [
    turn,
    page.getByRole("slider", { name: "Zoom" }),
    page.getByRole("button", { name: "Take new photo" }),
    page.getByRole("button", { name: "Replace camera" }),
    page.getByRole("button", { name: "Detect the scale again" }),
    page.getByRole("textbox", { name: "End of the scale" }),
  ];
  await expect(progress).toHaveText("Recognizing…");
  for (const control of locked) await expect(control).toBeDisabled();
  read();
  await expect(progress).toHaveCount(0);
  for (const control of locked) await expect(control).toBeEnabled();
  gate = new Promise<void>((resolve) => (read = resolve));
  await page.getByRole("textbox", { name: "End of the scale" }).fill("20");
  await expect(status(page).first()).toHaveText("Recognizing…");
  await expect(progress).toHaveCount(0);
  for (const control of locked) await expect(control).toBeEnabled();
  read();
});
