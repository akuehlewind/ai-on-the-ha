import { expect, test } from "@playwright/test";

test("the meter page shows the current flow only while it is known", async ({
  page,
}) => {
  const response = await page.request.post("/api/v1/setup", {
    headers: { Authorization: "Bearer test-only-workspace" },
    data: {
      name: "Flow meter",
      quantity: "water",
      device: {
        name: "Flow camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(response.ok()).toBe(true);
  const { id } = await response.json();
  let flow: object | null = {
    value: "8.40",
    unit: "L/min",
    seconds: 300,
    at: "2026-01-15T10:42:00Z",
  };
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const data = await response.json();
    await route.fulfill({
      response,
      json: {
        ...data,
        items: data.items
          .filter((meter: { id: string }) => meter.id === id)
          .map((meter: object) => ({
            ...meter,
            baseline_value: "853.2420",
            baseline_at: "2026-01-15T10:42:00Z",
            flow,
          })),
      },
    });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/");
  await page.getByRole("button", { name: "View meter details" }).click();
  const current = page.locator(".current-flow");
  await expect(current).toContainText("Current flow");
  await expect(current.locator("strong")).toHaveText("8.40 L/min");
  await expect(current).toContainText("Average over 5 minutes");
  await expect(page.locator(".current-reading > strong")).toHaveText(
    "853.2420 m³",
  );
  flow = null;
  await page.reload();
  await expect(page.locator(".current-reading > strong")).toHaveText(
    "853.2420 m³",
  );
  await expect(current).toHaveCount(0);
});
