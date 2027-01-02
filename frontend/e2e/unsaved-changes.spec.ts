import { expect, test, type Page } from "@playwright/test";
import {
  openPage,
  photo,
  prepareMeter,
  turnCamera,
  virtualCall as call,
} from "./virtual-fixture";

const status = (page: Page) => page.locator(".next-step .digit-status");
const turnPhoto = (page: Page) =>
  page.getByRole("button", { name: "Rotate photo 90° clockwise" }).click();

const addMeter = (page: Page, name: string, instrument: string, more = {}) =>
  call(page, "POST", "/setup", {
    name,
    quantity: "water",
    unit: "m³",
    device: { board: "virtual-camera", snapshot_url: null, instrument },
    ...more,
  });

function watchQuestions(page: Page) {
  const questions: string[] = [];
  page.on("dialog", (dialog) => {
    questions.push(dialog.message());
    void dialog.dismiss();
  });
  return questions;
}

/** Leave the settings for the overview and open another meter there. */
async function openOther(page: Page, name: string) {
  await page.goto("/#/overview");
  await page
    .locator(".usage-card")
    .filter({ has: page.getByRole("heading", { name, exact: true }) })
    .getByRole("button", { name: "View meter details" })
    .click();
}

test("areas that the app realigned are left without a question", async ({
  page,
}) => {
  const other = await addMeter(page, "Other realigned", "water-dials");
  const meter = await prepareMeter(page, "water-wheels", false);
  await turnCamera(page, meter.device_id, 90);
  await photo(page, meter.id);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText("frames were realigned", {
    timeout: 20_000,
  });
  const questions = watchQuestions(page);
  await openOther(page, other.name);
  await expect(page).toHaveURL(new RegExp(`#/meters/${other.id}$`));
  expect(questions).toEqual([]);
});

test("only changes by a person to suggested areas lead to a question", async ({
  page,
}) => {
  test.setTimeout(60_000);
  const other = await addMeter(page, "Other suggested", "water-dials");
  const meter = await addMeter(page, "Suggested", "water-dials");
  await photo(page, meter.id);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  await turnPhoto(page);
  const questions = watchQuestions(page);
  await openOther(page, other.name);
  await expect
    .poll(() => questions)
    .toEqual(["Discard unsaved reading areas?"]);
  await expect(page).toHaveURL(/#\/overview$/);
  // Turned all the way round, nothing is left to lose.
  await page.goto(`/#/meters/${meter.id}/settings`);
  for (let turn = 0; turn < 3; turn++) await turnPhoto(page);
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  questions.length = 0;
  await openOther(page, other.name);
  await expect(page).toHaveURL(new RegExp(`#/meters/${other.id}$`));
  expect(questions).toEqual([]);
});

test("a gauge that the app set up is left without a question", async ({
  page,
}) => {
  test.setTimeout(60_000);
  const other = await addMeter(page, "Other gauge", "water-dials");
  const meter = await addMeter(page, "Pressure", "pressure-10", {
    quantity: "gauge",
    unit: "bar",
  });
  await photo(page, meter.id);
  await openPage(page, `#/meters/${meter.id}/settings`);
  const end = page.getByRole("textbox", { name: "End of the scale" });
  await expect(end).not.toHaveValue("", { timeout: 20_000 });
  const questions = watchQuestions(page);
  await openOther(page, other.name);
  await expect(page).toHaveURL(new RegExp(`#/meters/${other.id}$`));
  expect(questions).toEqual([]);
  await page.goto(`/#/meters/${meter.id}/settings`);
  await expect(end).not.toHaveValue("", { timeout: 20_000 });
  await end.fill("7");
  await openOther(page, other.name);
  await expect
    .poll(() => questions)
    .toContain("Discard unsaved reading areas?");
  await expect(page).toHaveURL(/#\/overview$/);
});
