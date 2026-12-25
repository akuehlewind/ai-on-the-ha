import { expect, test } from "@playwright/test";

test("photo storage loads, saves and reports failures", async ({ page }) => {
  let keep = 3;
  let fail = false;
  await page.route("**/api/v1/storage", async (route) => {
    if (route.request().method() === "PUT") {
      if (fail) {
        await route.fulfill({ status: 500, json: {} });
        return;
      }
      keep = route.request().postDataJSON().keep_per_meter;
    }
    await route.fulfill({
      json: {
        editable: true,
        keep_per_meter: keep,
        capture_count: keep,
        artifact_bytes: 1048576,
      },
    });
  });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const select = page.getByRole("button", { name: /Photos per meter/ });
  await expect(select).toContainText("3");
  const card = page.locator(".photo-storage");
  const box = (await card.boundingBox())!;
  const field = (await select.boundingBox())!;
  const heading = (await card.getByRole("heading").boundingBox())!;
  const usage = (await card.locator(".icon-heading-subtitle").boundingBox())!;
  expect(Math.abs(field.x + field.width - box.x - box.width)).toBeLessThan(2);
  expect(usage.y).toBeGreaterThanOrEqual(heading.y + heading.height - 1);
  expect(Math.abs(usage.x - heading.x)).toBeLessThan(2);
  await select.click();
  await page.getByRole("option", { name: "10", exact: true }).click();
  await expect(select).toContainText("10");
  await expect(page.getByText("10 photos · 1.0 MB")).toBeVisible();
  fail = true;
  await select.click();
  await page.getByRole("option", { name: "1", exact: true }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Could not save photo storage" }),
  ).toContainText("Could not save photo storage");
  await page.getByRole("button", { name: "Reload storage settings" }).click();
  await expect(select).toContainText("10");
  await expect(select).toBeEnabled();
  fail = false;
  await select.click();
  await page.getByRole("option", { name: "1", exact: true }).click();
  await expect(select).toContainText("1");
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  await expect(card).toHaveCount(0);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await expect(select).toContainText("1");
  await expect(
    page.getByRole("alert").filter({ hasText: "Could not save photo storage" }),
  ).toHaveCount(0);
});
