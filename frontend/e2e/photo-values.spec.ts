import { expect, test, type Page } from "@playwright/test";
import {
  openPage,
  photo,
  prepareMeter,
  turnCamera,
  virtualCall as call,
} from "./virtual-fixture";

const card = ".latest-meter-photo .reading-photo:not([data-state])";
const dialog = ".camera-photo-lightbox";

/** All values together are the reading that the app took from the newest photo. */
async function expectValues(page: Page, within: string, meter: Prepared) {
  const { items } = await call(page, "GET", `/meters/${meter.id}/captures`);
  const digitsOfReading = items[0].candidate_value.replace(".", "");
  expect(digitsOfReading).toMatch(/^1234\d{4}$/);
  const areas = meter.regions.filter(({ kind }) => kind !== "anchor");
  const values = page.locator(`${within} .roi-value`);
  await expect(values).toHaveCount(areas.length);
  const digits = (await values.allTextContents()).map((digit, index) => ({
    digit,
    place: areas[index].decimal_place,
  }));
  digits.sort((a, b) => b.place - a.place);
  expect(digits.map(({ digit }) => digit).join("")).toBe(
    digitsOfReading.padStart(areas.length, "0"),
  );
}
type Prepared = {
  id: string;
  device_id: string;
  regions: { id: string; kind: string; decimal_place: number }[];
};

/** Every value stands right above the frame it belongs to. */
async function expectAbove(page: Page, within: string) {
  const gaps = await page.locator(within).evaluate((photo) => {
    const frames = [
      ...photo.querySelectorAll(".reading-photo-areas :is(rect, ellipse)"),
    ].map((frame) => frame.getBoundingClientRect());
    return [...photo.querySelectorAll(".roi-value")].map((value, index) => {
      const box = value.getBoundingClientRect();
      const frame = frames[index];
      return {
        side: box.x + box.width / 2 - (frame.x + frame.width / 2),
        gap: frame.top - box.bottom,
      };
    });
  });
  for (const { side, gap } of gaps) {
    expect(Math.abs(side)).toBeLessThan(2);
    expect(Math.abs(gap)).toBeLessThan(4);
  }
}

for (const { width, height, turn } of [
  { width: 1280, height: 900, turn: 0 },
  { width: 390, height: 844, turn: 180 },
])
  test(`values stand in the photo and in its large view, ${width} wide`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height });
    const meter: Prepared = await prepareMeter(page, "water-dials", true);
    await turnCamera(page, meter.device_id, turn);
    await photo(page, meter.id);
    await openPage(page, `#/meters/${meter.id}`);
    await expectValues(page, card, meter);
    await expectAbove(page, card);
    const open = page.getByRole("button", { name: "Enlarge photo of Turned" });
    const faces = (within: string) =>
      page
        .locator(`${within} .reading-photo-areas ellipse`)
        .first()
        .evaluate((dial) => dial.getBoundingClientRect().width);
    const small = await faces(card);
    await open.click();
    await expect(
      page.getByRole("dialog", { name: "Latest photo of Turned" }),
    ).toBeVisible();
    await expectValues(page, dialog, meter);
    await expectAbove(page, dialog);
    expect(await faces(dialog)).toBeGreaterThan(small * 1.3);
    // No area and no value is cut off.
    const cut = await page.locator(".lightbox-stage").evaluate((stage) => {
      const room = stage.getBoundingClientRect();
      return [...stage.querySelectorAll("rect, ellipse, .roi-value")].filter(
        (part) => {
          const box = part.getBoundingClientRect();
          return (
            box.left < room.left ||
            box.right > room.right ||
            box.top < room.top ||
            box.bottom > room.bottom
          );
        },
      ).length;
    });
    expect(cut).toBe(0);
    await expect(page.locator(`${dialog} time`)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator(dialog)).toHaveCount(0);
    await expect(open).toBeFocused();
  });

test("the large photo stays while a newer one arrives", async ({ page }) => {
  const meter: Prepared = await prepareMeter(page, "water-dials", true);
  await photo(page, meter.id);
  await call(page, "PATCH", `/meters/${meter.id}`, {
    enabled: true,
    interval_seconds: 3600,
  });
  await openPage(page, `#/meters/${meter.id}`);
  await expectValues(page, card, meter);
  await page.getByRole("button", { name: "Enlarge photo of Turned" }).click();
  const large = page.locator(`${dialog} img`);
  const source = await large.getAttribute("src");
  const next = await photo(page, meter.id);
  await page.waitForResponse(
    async (response) =>
      /\/meters(\?|$)/.test(response.url()) &&
      (await response.text()).includes(next),
  );
  await page.waitForTimeout(700);
  await expect(large).toHaveAttribute("src", source!);
  await expect(large).toHaveJSProperty("complete", true);
  await page.keyboard.press("Escape");
  await expect(page.locator(`${card} img`)).not.toHaveAttribute("src", source!);
  await expectValues(page, card, meter);
});

test("unclear areas have a question mark, and no answer means no value", async ({
  page,
}) => {
  const meter: Prepared = await prepareMeter(page, "water-dials", true);
  const capture = await photo(page, meter.id);
  const { digits } = await call(
    page,
    "GET",
    `/captures/${capture}/digits?meter_id=${meter.id}&revision=1`,
  );
  const [unclear] = meter.regions.filter(({ kind }) => kind === "dial");
  await page.route("**/digits?*", (route) =>
    route.fulfill({ json: { digits: { ...digits, [unclear.id]: null } } }),
  );
  await openPage(page, `#/meters/${meter.id}`);
  await expect(page.locator(`${card} .area-value.unclear`)).toHaveText("?");
  await expect(page.locator(`${card} ellipse.unclear`)).toHaveCount(1);
  await page.route("**/digits?*", (route) => route.fulfill({ status: 500 }));
  await page.reload();
  await expect(page.locator(`${card} .reading-photo-areas`)).toBeVisible();
  await expect(page.locator(`${card} .roi-value`)).toHaveCount(0);
});
