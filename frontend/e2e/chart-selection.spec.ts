import { expect, test, type Page } from "@playwright/test";

const start = Date.UTC(2026, 0, 15) / 1000;
const headers = { Authorization: "Bearer test-only-workspace" };

/** Every second hour is as high as the chart. */
async function openWithData(page: Page, name: string) {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: `Chart selection ${name}`,
      quantity: "water",
      device: {
        name: `Chart selection camera ${name}`,
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(response.ok()).toBe(true);
  await page.route("**/usage?**", (route) =>
    route.fulfill({
      json: {
        amount: "0.2640",
        buckets: Array.from({ length: 24 }, (_, hour) => ({
          start: start + hour * 3600,
          end: start + (hour + 1) * 3600,
          amount: hour % 2 ? "0.0210" : "0.0010",
        })),
      },
    }),
  );
  await page.route("**/flow?**", (route) =>
    route.fulfill({
      json: {
        start,
        end: start + 86400,
        unit: "L/min",
        points: Array.from({ length: 24 }, (_, hour) => ({
          start: start + hour * 3600,
          end: start + (hour + 1) * 3600,
          value: hour === 6 ? "12.00" : "0.00",
        })),
        highest: "12.00",
        highest_at: start + 6.5 * 3600,
      },
    }),
  );
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  return (await response.json()).id as string;
}

test.use({ timezoneId: "UTC" });

test("the value of a bar covers neither the bar nor its neighbours", async ({
  page,
}) => {
  const id = await openWithData(page, "Label");
  for (const width of [1280, 320]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [address, above] of [
      ["/#/overview", "header"],
      [`/#/meters/${id}`, ".overview-toolbar"],
    ]) {
      await page.goto(address);
      const card = page.locator(".usage-water").last();
      const bars = card.locator(".bars");
      const label = bars.locator(".chart-value");
      for (const index of [0, 9, 22, 23]) {
        await bars.getByRole("button").nth(index).hover();
        await expect(label).toBeVisible();
        const text = (await label.boundingBox())!;
        const controls = (await card.locator(above).first().boundingBox())!;
        expect(text.y).toBeGreaterThanOrEqual(controls.y + controls.height - 1);
        // The label lies on top, so nothing hides its text.
        const free = await label.evaluate((element) => {
          element.style.pointerEvents = "auto";
          const box = element.getBoundingClientRect();
          const found = document.elementFromPoint(
            box.left + box.width / 2,
            box.top + box.height / 2,
          );
          element.style.pointerEvents = "";
          return element.contains(found);
        });
        expect(free).toBe(true);
        for (const other of [index - 1, index, index + 1]) {
          if (other < 0 || other > 23) continue;
          const bar = (await bars
            .getByRole("button")
            .nth(other)
            .locator("i")
            .boundingBox())!;
          expect(
            text.x + text.width <= bar.x + 1 ||
              text.x >= bar.x + bar.width - 1 ||
              text.y + text.height <= bar.y + 1,
          ).toBe(true);
        }
      }
      await page.mouse.move(0, 0);
      await expect(label).toHaveCount(0);
    }
  }
});

test("a tap outside a chart clears the selected value", async ({ page }) => {
  await page.goto(`/#/meters/${await openWithData(page, "Taps")}`);
  // Safari keeps the focus where it is, so these events do not move it either.
  const touch = { pointerType: "touch", isPrimary: true };
  const bars = page.locator(".usage-card .bars").first();
  const bar = bars.getByRole("button").nth(6);
  const course = page.getByRole("slider", { name: "Flow" });
  const point = course.locator("i");
  const outside = page.getByRole("heading", { level: 1 });

  await bar.dispatchEvent("pointerup", touch);
  await expect(bar).toHaveAttribute("aria-pressed", "true");
  // Scrolling ends with a cancelled touch and keeps the value.
  await outside.dispatchEvent("pointercancel", touch);
  await expect(bar).toHaveAttribute("aria-pressed", "true");
  await bars.getByRole("button").nth(8).dispatchEvent("pointerup", touch);
  await expect(bars.locator('[aria-pressed="true"]')).toHaveCount(1);
  await outside.dispatchEvent("pointerup", touch);
  await expect(bars.locator('[aria-pressed="true"]')).toHaveCount(0);

  const box = (await course.boundingBox())!;
  const at = { ...touch, clientX: box.x + box.width / 4, clientY: box.y + 20 };
  await bar.dispatchEvent("pointerup", touch);
  await course.dispatchEvent("pointerdown", at);
  await course.dispatchEvent("pointerup", at);
  await expect(point).toHaveCount(1);
  await expect(bar).toHaveAttribute("aria-pressed", "false");
  await outside.dispatchEvent("pointerup", touch);
  await expect(point).toHaveCount(0);
});
