import { expect, test } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };

test("a camera that moved is named with what to do", async ({ page }) => {
  await page.addInitScript(() =>
    sessionStorage.setItem("meter-token", "test-only-workspace"),
  );
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Moved water",
      quantity: "water",
      device: {
        name: "Moved water",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(created.ok()).toBe(true);
  const { id } = await created.json();
  let state: object = { camera_slipping: true };
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    return route.fulfill({
      response,
      json: {
        ...data,
        items: data.items.map((item: { id: string }) =>
          item.id === id ? { ...item, ...state } : item,
        ),
      },
    });
  });
  await page.goto(`/#/meters/${id}`);
  const notice = page.getByRole("status").filter({ hasText: "has moved" });
  await expect(notice).toContainText("Fasten it before");

  // Once part of the meter is missing, the notice says so, also after the first one was closed.
  await notice.getByRole("button", { name: "Dismiss" }).click();
  await expect(notice).toHaveCount(0);
  state = {
    camera_slipping: true,
    latest_analysis: "unreadable",
    latest_analysis_reason: "A reading area moved outside the photo.",
  };
  await page.getByRole("button", { name: "Refresh data" }).click();
  await expect(notice).toContainText("no longer in the photo");
  await expect(page.getByText("The last photo could not be read.")).toHaveCount(
    0,
  );
  await notice.getByRole("link", { name: "Check the camera photo" }).click();
  await expect(page).toHaveURL(/#\/cameras$/);
});
