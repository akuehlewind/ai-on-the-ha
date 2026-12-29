import { test, expect } from "@playwright/test";

test("a missing app file shows a message and reloading recovers", async ({
  page,
}) => {
  // An open page from before an update asks for files the server no longer has.
  await page.route("**/assets/Setup-*.js", (route) =>
    route.fulfill({ status: 404 }),
  );
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: /^Connect/ }).click();
  const add = page.getByRole("button", { name: "Add meter", exact: true });
  // The automatic reload was tried just before and did not help.
  await page.evaluate(() =>
    sessionStorage.setItem("interface-reload", String(Date.now())),
  );
  await add.first().click();
  await expect(page.getByRole("alert")).toHaveText(
    "This page could not be displayed. Reload it to continue.",
  );
  await page.unroute("**/assets/Setup-*.js");
  await page.getByRole("button", { name: "Reload page" }).click();
  await add.first().click();
  await expect(page.getByRole("dialog", { name: "Add meter" })).toBeVisible();
});
