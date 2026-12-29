import { expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

export async function takeFixturePhoto(
  page: Page,
  meterId: string,
  jpeg: Buffer,
  action: string | (() => Promise<void>) = "Take new photo",
) {
  const jobId = `fixture-${randomUUID()}`;
  let captureId: string;
  await page.route(
    `**/meters/${meterId}/capture`,
    async (route) => {
      const response = await page.request.post(
        `/api/v1/meters/${meterId}/fixture-image`,
        {
          headers: {
            Authorization: "Bearer test-only-workspace",
            "Content-Type": "image/jpeg",
          },
          data: jpeg,
        },
      );
      expect(response.ok()).toBe(true);
      captureId = (await response.json()).id;
      await route.fulfill({
        json: { id: jobId, meter_id: meterId, state: "queued" },
      });
    },
    { times: 1 },
  );
  await page.route(
    `**/jobs/${jobId}`,
    (route) =>
      route.fulfill({
        json: {
          id: jobId,
          meter_id: meterId,
          state: "succeeded",
          capture_id: captureId,
        },
      }),
    { times: 1 },
  );
  if (typeof action === "string")
    await page.getByRole("button", { name: action, exact: true }).click();
  else await action();
  await expect
    .poll(
      async () =>
        !!captureId &&
        (await page
          .locator(".reference-head")
          .getAttribute("data-capture-id")) === captureId,
    )
    .toBe(true);
}
