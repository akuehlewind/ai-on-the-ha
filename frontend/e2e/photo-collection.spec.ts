import { expect, test } from "@playwright/test";
import type { components } from "../src/generated-api";

type Collection = components["schemas"]["PhotoCollectionOut"];

test("photos for diagnostics can be collected, downloaded and deleted", async ({
  page,
}) => {
  let fail = false;
  let collection: Collection = {
    active: false,
    until: null,
    deleted_at: null,
    photo_count: 0,
    photo_bytes: 0,
    full: false,
  };
  await page.route("**/api/v1/photo-collection", async (route) => {
    const method = route.request().method();
    if (method !== "GET" && fail) {
      await route.fulfill({ status: 500, json: {} });
      return;
    }
    if (method === "PUT") {
      const { active } = route.request().postDataJSON();
      collection = {
        ...collection,
        active,
        until: active ? "2026-01-22T12:00:00Z" : null,
        deleted_at: active ? null : "2026-01-29T12:00:00Z",
        photo_count: 2,
        photo_bytes: 2097152,
      };
    }
    if (method === "DELETE")
      collection = { ...collection, photo_count: 0, photo_bytes: 0 };
    await route.fulfill({ json: collection });
  });
  await page.route("**/api/v1/photo-collection/download", (route) =>
    route.fulfill({ json: { ticket: "one-time" } }),
  );
  await page.route("**/api/v1/photo-collection/download/one-time", (route) =>
    route.fulfill({
      body: "zip",
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="meter-diagnostics.zip"',
      },
    }),
  );
  await page.addInitScript(() =>
    sessionStorage.setItem("meter-token", "test-only-workspace"),
  );
  await page.goto("/#/settings");
  const card = page.locator(".photo-collection");
  const toggle = card.getByRole("switch", {
    name: "Collect photos for diagnostics",
  });
  const label = card.getByText("Collect photos for diagnostics");
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toBeEnabled();
  await expect(
    card.getByRole("button", { name: "Download photos and diagnostics" }),
  ).toHaveCount(0);

  await label.click();
  await expect(toggle).toBeChecked();
  await expect(card.getByText(/2 photos · 2\.0 MB · Runs until/)).toBeVisible();

  const saved = page.waitForEvent("download");
  await card
    .getByRole("button", { name: "Download photos and diagnostics" })
    .click();
  expect((await saved).suggestedFilename()).toBe("meter-diagnostics.zip");

  fail = true;
  await label.click();
  await expect(card.getByRole("alert")).toContainText(
    "This did not work. Try again.",
  );
  await expect(toggle).toBeChecked();
  fail = false;
  await label.click();
  await expect(toggle).not.toBeChecked();
  await expect(card.getByRole("alert")).toHaveCount(0);
  await expect(card.getByText(/Will be deleted on/)).toBeVisible();

  await card.getByRole("button", { name: "Delete collected photos" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(card.getByText(/2 photos/)).toBeVisible();
  await card.getByRole("button", { name: "Delete collected photos" }).click();
  await dialog.getByRole("button", { name: "Delete collected photos" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(card.getByText(/photos ·/)).toHaveCount(0);
});

test("a full collection and a failed request are explained", async ({
  page,
}) => {
  let broken = false;
  await page.route("**/api/v1/photo-collection", (route) =>
    broken
      ? route.fulfill({ status: 500, json: {} })
      : route.fulfill({
          json: {
            active: true,
            until: "2026-01-22T12:00:00Z",
            deleted_at: null,
            photo_count: 1,
            photo_bytes: 500000000,
            full: true,
          } satisfies Collection,
        }),
  );
  await page.addInitScript(() =>
    sessionStorage.setItem("meter-token", "test-only-workspace"),
  );
  await page.goto("/#/settings");
  const card = page.locator(".photo-collection");
  await expect(card).toContainText("The storage limit is reached.");
  broken = true;
  await page.reload();
  await expect(card.getByRole("alert")).toContainText(
    "Could not load the collected photos.",
  );
  await expect(card.getByRole("switch")).toBeDisabled();
});
