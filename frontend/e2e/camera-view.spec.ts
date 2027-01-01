import { expect, test } from "@playwright/test";
import {
  openPage,
  photo,
  prepareMeter,
  turnCamera,
  virtualCall as call,
} from "./virtual-fixture";

for (const { width, height } of [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
])
  test(`a new photo helps to align the camera, ${width} wide`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height });
    const meter = await prepareMeter(page, "water-dials", true);
    await turnCamera(page, meter.device_id, 180);
    await photo(page, meter.id);
    const stored = await call(page, "GET", `/meters/${meter.id}/captures`);
    await openPage(page, "#/cameras");
    const open = page
      .locator(`#camera-${meter.device_id}`)
      .getByRole("button", { name: /^Enlarge photo of/ });
    const first = page.waitForResponse(/\/image\?/);
    await open.click();
    // Not turned upright, unlike everywhere else.
    expect((await first).url()).toContain("rotation=0");
    const dialog = page.getByRole("dialog");
    const image = dialog.locator("img");
    await expect(image).toBeVisible();
    const before = await image.getAttribute("src");
    const take = dialog.getByRole("button", { name: "Take another photo" });

    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/current-photo*", async (route) => {
      await held;
      await route.continue();
    });
    const answer = page.waitForResponse(/\/current-photo/);
    await take.click();
    await expect(dialog.locator(".busy-status")).toHaveText("Taking photo…");
    await expect(take).toBeDisabled();
    await expect(image).toHaveAttribute("src", before!);
    release();
    await answer;
    await expect(image).not.toHaveAttribute("src", before!);
    await expect(dialog.locator(".busy-status")).toHaveCount(0);
    await expect(take).toBeEnabled();

    // The whole photo is visible and nothing covers it.
    await expect(image).toHaveCSS("object-fit", "contain");
    await expect(image).toBeInViewport({ ratio: 1 });
    await expect(take).toBeInViewport({ ratio: 1 });
    const box = (await image.boundingBox())!;
    expect((await take.boundingBox())!.y).toBeGreaterThanOrEqual(
      box.y + box.height,
    );
    // It is no reading.
    const after = await call(page, "GET", `/meters/${meter.id}/captures`);
    expect(after.items.length).toBe(stored.items.length);

    // A failed photo keeps the last one and can be repeated.
    const shown = await image.getAttribute("src");
    await page.unroute("**/current-photo*");
    await page.route(
      "**/current-photo*",
      (route) =>
        route.fulfill({
          status: 502,
          json: { error: { code: "photo_timeout", message: "No photo" } },
        }),
      { times: 1 },
    );
    await take.click();
    await expect(dialog.getByRole("alert")).toContainText(
      "did not send a complete photo",
    );
    await expect(image).toHaveAttribute("src", shown!);
    await expect(take).toBeInViewport({ ratio: 1 });
    await take.click();
    await expect(dialog.getByRole("alert")).toHaveCount(0);
    await expect(image).not.toHaveAttribute("src", shown!);

    // The light starts with the saved one and is only tried here.
    const settings = `/devices/${meter.device_id}/photo-settings`;
    const saved = await call(page, "GET", settings);
    const light = dialog.getByRole("slider", { name: "Flash intensity" });
    await expect(light).toHaveValue(String(saved.flash));
    const lit = page.waitForRequest(/\/current-photo/);
    const previous = await image.getAttribute("src");
    await light.fill("35");
    expect((await lit).url()).toContain("flash=35");
    await expect(image).not.toHaveAttribute("src", previous!);
    await expect(light).toBeEnabled();
    await expect(take).toBeInViewport({ ratio: 1 });
    expect(await call(page, "GET", settings)).toEqual(saved);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(open).toBeFocused();
  });

test("the camera view asks before it contacts an unknown address", async ({
  page,
}) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    for (const device of json.items)
      if (device.id === meter.device_id) device.native_host = "192.168.10.2";
    await route.fulfill({ response, json });
  });
  await page.route(
    "**/current-photo*",
    (route) =>
      route.fulfill({
        status: 502,
        json: { error: { code: "camera_network_denied", message: "Denied" } },
      }),
    { times: 1 },
  );
  let allowed: unknown;
  await page.route("**/allowed-address", (route) => {
    allowed = route.request().postDataJSON();
    return route.fulfill({ status: 204 });
  });
  await openPage(page, "#/cameras");
  await page
    .locator(`#camera-${meter.device_id}`)
    .getByRole("button", { name: /^Enlarge photo of/ })
    .click();
  const image = page.locator(".camera-view img");
  const before = await image.getAttribute("src");
  await page.getByRole("button", { name: "Take another photo" }).click();
  await page.getByRole("button", { name: "Allow and connect" }).click();
  await expect(image).not.toHaveAttribute("src", before!);
  expect(allowed).toEqual({ host: "192.168.10.2" });
});

test("a camera without a photo takes one when its view opens", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const meter = await call(page, "POST", "/setup", {
    name: "New",
    quantity: "water",
    unit: "m³",
    device: {
      board: "virtual-camera",
      snapshot_url: null,
      instrument: "water-dials",
    },
  });
  await page.route(
    "**/current-photo*",
    (route) =>
      route.fulfill({
        status: 502,
        json: { error: { code: "photo_timeout", message: "No photo" } },
      }),
    { times: 1 },
  );
  await openPage(page, "#/cameras");
  const placeholder = page
    .locator(`#camera-${meter.device_id}`)
    .getByRole("button", { name: "Take test photo" });
  const around = (await placeholder.boundingBox())!;
  const icon = (await placeholder.locator("svg").boundingBox())!;
  expect(icon.y + icon.height / 2).toBeCloseTo(around.y + around.height / 2, 0);
  await placeholder.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(
    dialog.getByRole("img", { name: "No camera photo yet" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  // Opening it again takes the photo without another click.
  await page
    .locator(`#camera-${meter.device_id}`)
    .getByRole("button", { name: "Take test photo" })
    .click();
  await expect(dialog.locator("img")).toBeVisible();
  await expect(dialog.locator("time")).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Take another photo" }),
  ).toBeInViewport({ ratio: 1 });
  const { items } = await call(page, "GET", `/meters/${meter.id}/captures`);
  expect(items).toEqual([]);
});

test("the camera menu takes a test photo", async ({ page }) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await openPage(page, "#/cameras");
  const card = page.locator(`#camera-${meter.device_id}`);
  const menu = card.getByRole("button", { name: "More camera actions" });
  await menu.click();
  const taken = page.waitForResponse(/\/current-photo/);
  await page.getByRole("menuitem").first().click();
  expect((await taken).ok()).toBe(true);
  const dialog = page.getByRole("dialog");
  const image = dialog.locator("img");
  await expect(image).toBeVisible();
  await expect(dialog.locator(".busy-status")).toHaveCount(0);
  const source = await image.getAttribute("src");
  await dialog.getByRole("button", { name: "Take another photo" }).click();
  await expect(image).not.toHaveAttribute("src", source!);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(menu).toBeFocused();
});
