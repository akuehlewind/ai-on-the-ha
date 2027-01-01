import { expect, test, type Page } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };
const start = Date.UTC(2026, 0, 15) / 1000;

/** 12 L/min from 06:00 to 06:10, no photos from 12:00 to 15:00, nothing after 20:00. */
const points = Array.from({ length: 240 }, (_, index) => ({
  start: start + index * 300,
  end: start + (index + 1) * 300,
  value: index === 72 || index === 73 ? "12.00" : "0.00",
})).filter((_, index) => index < 144 || index >= 180);

async function openMeter(page: Page, quantity: string, language = "en") {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: `Flow chart ${quantity} ${language}`,
      quantity,
      device: {
        name: `Flow chart camera ${quantity} ${language}`,
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(response.ok()).toBe(true);
  const { id } = await response.json();
  const requests: string[] = [];
  let answer: object = {
    start,
    end: start + 86400,
    unit: "L/min",
    points,
    highest: "12.00",
    highest_at: start + 6 * 3600 + 300,
  };
  await page.route("**/usage?**", (route) =>
    route.fulfill({
      json: {
        amount: "0.1200",
        buckets: Array.from({ length: 24 }, (_, hour) => ({
          start: start + hour * 3600,
          end: start + (hour + 1) * 3600,
          amount: hour === 6 ? "0.1200" : "0.0000",
        })),
      },
    }),
  );
  await page.route("**/flow?**", (route) => {
    requests.push(route.request().url());
    return route.fulfill({ json: answer });
  });
  await page.addInitScript((language) => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", language);
  }, language);
  await page.goto(`/#/meters/${id}`);
  await expect(page.locator(".usage-card .bars")).toBeVisible();
  return { requests, set: (next: object) => (answer = next) };
}

test.use({ timezoneId: "UTC" });

test("the meter page shows the flow of a day below the consumption", async ({
  page,
}) => {
  const { requests } = await openMeter(page, "water");
  const flow = page.getByRole("region", { name: "Flow" });
  await expect(flow).toContainText("Highest value 12.00 L/min at 06:05");
  // The missing photos split the line.
  await expect(flow.locator("polyline")).toHaveCount(2);
  const labels = (chart: string) =>
    page.locator(`${chart} .chart-lines small`).allTextContents();
  expect(await labels(".bars")).toEqual(["50\u00a0L", "100\u00a0L"]);
  expect(await labels(".flow-chart")).toEqual([
    "5\u00a0L/min",
    "10\u00a0L/min",
  ]);

  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 });
    const [bars, lines, card] = await Promise.all(
      [".bars", ".course-lines", ".usage-card"].map((part) =>
        page.locator(part).boundingBox(),
      ),
    );
    // Both charts show the same time at the same place.
    expect(lines!.x).toBeCloseTo(bars!.x, 0);
    expect(lines!.width).toBeCloseTo(bars!.width, 0);
    for (const label of await page.locator(".chart-lines small").all()) {
      const box = (await label.boundingBox())!;
      expect(box.x).toBeGreaterThan(card!.x + 8);
      expect(box.x + box.width).toBeLessThan(bars!.x);
    }
    await page.mouse.move(
      lines!.x + (lines!.width * 6.05) / 24,
      lines!.y + lines!.height / 2,
    );
    await expect(flow.locator(".chart-value")).toHaveText(
      "06:00 – 06:05 · 12.00 L/min",
    );
    const marker = (await flow.locator(".course-lines i").boundingBox())!;
    expect(marker.y).toBeLessThan(lines!.y + 2);
  }
  await flow.getByRole("slider").focus();
  await page.mouse.move(0, 0);
  await page.keyboard.press("ArrowLeft");
  await expect(flow.locator(".chart-value")).toContainText("0.00 L/min");

  const before = requests.length;
  await page.getByRole("button", { name: "Week", exact: true }).click();
  await expect(flow).toHaveCount(0);
  await page.goto("/#/overview");
  await expect(page.locator(".usage-overview .bars").first()).toBeVisible();
  await expect(page.locator(".flow-chart")).toHaveCount(0);
  expect(requests).toHaveLength(before);
});

test("a day without a known flow shows no empty chart", async ({ page }) => {
  const { requests, set } = await openMeter(page, "gas");
  await expect(page.locator(".flow-chart")).toBeVisible();
  set({ start, end: start + 86400, unit: "m³/h", points: [] });
  await page.getByRole("button", { name: "Previous period" }).click();
  await expect.poll(() => requests.length).toBeGreaterThan(1);
  await expect(page.locator(".flow-chart")).toHaveCount(0);
});

test("electricity meters have no flow", async ({ page }) => {
  const { requests } = await openMeter(page, "energy");
  await expect(page.locator(".flow-chart")).toHaveCount(0);
  expect(requests).toEqual([]);
});

test("the flow follows the reading direction like the bars", async ({
  page,
}) => {
  await openMeter(page, "water", "ar");
  const lines = page.locator(".course-lines");
  const box = (await lines.boundingBox())!;
  const bar = (await page.locator(".bars button").nth(6).boundingBox())!;
  await page.mouse.move(
    box.x + box.width * (1 - 6.05 / 24),
    box.y + box.height / 2,
  );
  const marker = lines.locator("i");
  await expect(marker).toBeVisible();
  const center = await marker.evaluate((node) => {
    const { left, width } = node.getBoundingClientRect();
    return left + width / 2;
  });
  expect(center).toBeGreaterThan(bar.x - 1);
  expect(center).toBeLessThan(bar.x + bar.width + 1);
  expect((await marker.boundingBox())!.y).toBeLessThan(box.y + 2);
  const times = page.locator(".flow-chart .axis span");
  const [first, last] = await Promise.all(
    [0, 3].map((index) => times.nth(index).boundingBox()),
  );
  expect(first!.x).toBeGreaterThan(last!.x);
});

test("a long heading stays on one line on phones", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await openMeter(page, "water", "de");
  const heading = page.getByRole("heading", { name: "Durchfluss" });
  await expect(heading).toBeVisible();
  const lines = await heading.evaluate((node) => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return range.getClientRects().length;
  });
  expect(lines).toBe(1);
  await expect(page.locator(".flow-highest")).toBeInViewport({ ratio: 1 });
});
