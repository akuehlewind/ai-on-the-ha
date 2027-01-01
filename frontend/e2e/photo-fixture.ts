import { expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

/** The answer for areas that a camera only shifted. */
export const placement = (
  matrix: number[][],
  width: number,
  height: number,
) => ({
  matrix,
  width,
  height,
  rotation: 0,
  turn: 0,
  saved_width: width,
  saved_height: height,
  review: false,
});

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

/** Answers every request for a camera photo with the same picture. */
export async function answerPhotos(page: Page, meterId: string, jpeg: Buffer) {
  const captures = new Map<string, string>();
  await page.route(`**/meters/${meterId}/capture`, async (route) => {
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
    const id = `answer-${randomUUID()}`;
    captures.set(id, (await response.json()).id);
    await route.fulfill({
      json: { id, meter_id: meterId, state: "queued" },
    });
  });
  await page.route("**/jobs/answer-*", (route) => {
    const id = route.request().url().split("/").pop()!;
    return route.fulfill({
      json: {
        id,
        meter_id: meterId,
        state: "succeeded",
        capture_id: captures.get(id),
      },
    });
  });
}

type Area = { id: string; kind: string; decimal_place: number };

/** Plain fixture photos show no meter. This gives every marked area a digit. */
export async function readEveryArea(page: Page, unclear: string[] = []) {
  await saveWithoutCheck(page);
  await page.route("**/preview-draft", (route) => {
    const { capture_id, regions } = route.request().postDataJSON() as {
      capture_id: string;
      regions: Area[];
    };
    const digit = (area: Area) =>
      unclear.includes(area.id) ? null : Math.abs(area.decimal_place) + 1;
    const digits = [...regions]
      .filter((area) => area.kind !== "anchor")
      .sort((a, b) => b.decimal_place - a.decimal_place)
      .map((area) => (area.decimal_place === -1 ? "." : "") + digit(area));
    return route.fulfill({
      json: {
        capture_id,
        profile_revision: 0,
        candidate_value: digits.join("").includes("null")
          ? null
          : digits.join(""),
        status: "needs_review",
        reason: "",
        regions: regions.map((area) => ({
          ...area,
          digit: digit(area),
          mean_brightness: 200,
          example: null,
          can_label: true,
          guidance: "",
        })),
        dx: 0,
        dy: 0,
        learned_digits: [],
        warnings: [],
      },
    });
  });
}

/** Leaves out the server's own check, which the backend tests cover. */
export const saveWithoutCheck = (page: Page) =>
  page.route("**/meters/*/profiles", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    const draft = route.request().postDataJSON();
    delete draft.accepted_unclear;
    return route.continue({ postData: draft });
  });

/** Saving a complete reading offers automatic reading. */
export const readLater = (page: Page) =>
  page
    .getByRole("dialog", { name: "Enable automatic reading?" })
    .getByRole("button", { name: "Later" })
    .click();

/** Fixture cameras do not exist, so the question to allow them is declined. */
export async function declineCameras(page: Page) {
  const question = page.getByRole("dialog", {
    name: /Allow this camera|Diese Kamera erlauben/,
  });
  await page.addLocatorHandler(question, () =>
    question.getByRole("button", { name: /^(Cancel|Abbrechen)$/ }).click(),
  );
}
