import { expect, test } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };

test("an unusual reading is shown as a check, not as a failure", async ({
  page,
}) => {
  await page.addInitScript(() =>
    sessionStorage.setItem("meter-token", "test-only-workspace"),
  );
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Checked water",
      quantity: "water",
      device: {
        name: "Checked water",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    return route.fulfill({
      response,
      json: {
        ...data,
        items: data.items.map((item: { id: string }) =>
          item.id === id
            ? {
                ...item,
                latest_analysis: "invalid",
                latest_analysis_reason:
                  "The reading is unusual. The app checks it with the next photos.",
              }
            : item,
        ),
      },
    });
  });
  await page.goto(`/#/meters/${id}`);
  const notice = page.getByRole("status").filter({ hasText: "Checking" });
  await expect(notice).toContainText("Checking the reading");
  await expect(notice).toContainText("checks it with the next photos");
  await expect(page.getByText("Plausibility check failed.")).toHaveCount(0);
});
