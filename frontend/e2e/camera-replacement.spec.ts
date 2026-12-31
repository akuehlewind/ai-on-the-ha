import { expect, test } from "@playwright/test";
import {
  declineCameras,
  readEveryArea,
  takeFixturePhoto,
} from "./photo-fixture";

test("registers a spare camera and replaces a meter camera with fresh calibration only", async ({
  page,
}) => {
  await declineCameras(page);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Replacement meter",
      quantity: "water",
      device: {
        name: "Original meter camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}`;
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await readEveryArea(page);
  await page.goto("/#/cameras");
  const jpeg = Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 100;
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
  const photo = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: jpeg,
  });
  expect(photo.ok()).toBe(true);
  const oldCapture = await photo.json();
  const regions = [
    {
      id: "digit",
      label: "Digit",
      kind: "digit",
      decimal_place: 0,
      x: 25,
      y: 30,
      width: 20,
      height: 24,
      zero_degrees: 0,
      clockwise: true,
    },
  ];
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: oldCapture.id,
      regions,
    },
  });
  expect(saved.ok()).toBe(true);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto(`/#/meters/${meter.id}/settings`);
  await button("Replace camera").click();
  const registration = page.getByRole("dialog", { name: "Replace camera" });
  await expect(registration.getByLabel("Camera name")).toBeVisible();
  await expect(registration.getByRole("radio")).toHaveCount(0);
  await registration.getByRole("button", { name: "Cancel" }).click();
  await page.goto("/#/cameras");
  await button("Add camera").click();
  const add = page.getByRole("dialog", { name: "Add camera" });
  await add.getByLabel("Camera name").fill("Spare network camera");
  await add.getByLabel("Camera board").selectOption("external-camera");
  await add
    .getByLabel("JPEG image URL")
    .fill("http://192.168.10.11/snapshot.jpg");
  await add.getByRole("button", { name: "Add camera", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Spare network camera" }),
  ).toBeVisible();
  const readDevices = async () =>
    (await (await page.request.get("/api/v1/devices", { headers })).json())
      .items;
  const spare = (await readDevices()).find(
    (d: { name: string }) => d.name === "Spare network camera",
  );
  expect(spare.assigned_meter_count).toBe(0);
  let suggestionCaptureId = "";
  await page.route(`**${path}/area-suggestions*`, (route) => {
    suggestionCaptureId = route.request().postDataJSON().capture_id;
    return route.fulfill({ json: { regions, uncertain_places: [] } });
  });
  await page.goto(`/#/meters/${meter.id}/settings`);
  await page.reload();
  await button("Replace camera").click();
  const replace = page.getByRole("dialog", { name: "Replace camera" });
  await expect(
    replace.getByRole("option", { name: "Original meter camera" }),
  ).toHaveCount(0);
  await replace.getByLabel("Available cameras").selectOption(spare.id);
  await replace
    .getByRole("button", { name: "Replace camera", exact: true })
    .click();
  await expect(page.locator(".meter-camera-assignment")).toContainText(
    "Spare network camera",
  );
  await expect(page.getByText("No camera photo yet")).toBeVisible();
  await expect(page.locator(".reference-head")).toHaveAttribute(
    "data-capture-id",
    "",
  );
  await expect(page.getByLabel("Capture image")).toHaveCount(0);
  expect(suggestionCaptureId).toBe("");
  expect(
    (await page.request.get(`${path}/profile`, { headers })).status(),
  ).toBe(404);
  const old = (
    await (await page.request.get(`${path}/captures`, { headers })).json()
  ).items.find((capture: { id: string }) => capture.id === oldCapture.id);
  expect(old.current_camera).toBe(false);
  const readMeter = async () =>
    (
      await (await page.request.get("/api/v1/meters", { headers })).json()
    ).items.find((entry: { id: string }) => entry.id === meter.id);
  expect(await readMeter()).toMatchObject({
    device_id: spare.id,
    enabled: false,
    camera_calibration_required: true,
  });
  await takeFixturePhoto(page, meter.id, jpeg);
  await expect(button("Looks right, start reading")).toBeVisible();
  expect(suggestionCaptureId).not.toBe("");
  expect(suggestionCaptureId).not.toBe(oldCapture.id);
  await button("Looks right, start reading").click();
  await expect
    .poll(async () => (await readMeter()).camera_calibration_required)
    .toBe(false);
  await button("Meter settings").click();
  expect(
    (await readDevices()).find((d: { id: string }) => d.id === meter.device_id)
      .assigned_meter_count,
  ).toBe(0);
  await button("Replace camera").click();
  await replace.getByText("Register a new camera", { exact: true }).click();
  await expect(
    replace.getByRole("radio", { name: "Register a new camera" }),
  ).toBeChecked();
  await replace.getByLabel("Camera name").fill("Another network camera");
  await replace.getByLabel("Camera board").selectOption("external-camera");
  await replace
    .getByLabel("JPEG image URL")
    .fill("http://192.168.10.12/snapshot.jpg");
  await replace
    .getByRole("button", { name: "Replace camera", exact: true })
    .click();
  await expect(page.locator(".meter-camera-assignment")).toContainText(
    "Another network camera",
  );
  await expect(page.getByText("No camera photo yet")).toBeVisible();
  const second = (await readDevices()).find(
    (d: { name: string }) => d.name === "Another network camera",
  );
  expect(await readMeter()).toMatchObject({
    device_id: second.id,
    enabled: false,
    camera_calibration_required: true,
  });
  expect(
    (await readDevices()).find((d: { id: string }) => d.id === spare.id)
      .assigned_meter_count,
  ).toBe(0);
});

test("adds a meter using a registered camera without creating another camera", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const response = await page.request.post("/api/v1/devices", {
    headers,
    data: {
      name: "Spare for new meter",
      board: "external-camera",
      snapshot_url: "http://192.168.10.13/image.jpg",
    },
  });
  expect(response.ok()).toBe(true);
  const camera = await response.json();
  const readDevices = async () =>
    (await (await page.request.get("/api/v1/devices", { headers })).json())
      .items;
  const before = (await readDevices()).map((d: { id: string }) => d.id).sort();
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add meter", exact: true }).click();
  const wizard = page.getByRole("dialog", { name: "Add meter" });
  await wizard.getByLabel("Meter name").fill("Meter using existing camera");
  await wizard.getByRole("button", { name: "Continue", exact: true }).click();
  const source = wizard.getByRole("radiogroup", { name: "Image source" });
  const added = source.getByRole("radio", { name: /Camera already added/ });
  await expect(source.locator(".choice-card-label")).toHaveText([
    "Set up a new camera over USB",
    "Camera already added",
    "Network camera",
    "Virtual camera for trying out",
  ]);
  await source.getByText("Camera already added", { exact: true }).click();
  await expect(added).toBeChecked();
  await wizard.getByRole("button", { name: "Continue", exact: true }).click();
  await wizard.getByRole("button", { name: "Back", exact: true }).click();
  await expect(added).toBeChecked();
  await wizard.getByRole("button", { name: "Continue", exact: true }).click();
  await wizard.getByLabel("Available cameras").selectOption(camera.id);
  const created = page.waitForRequest(
    (request) =>
      request.url().endsWith("/api/v1/meters") && request.method() === "POST",
  );
  await wizard
    .getByRole("button", { name: "Create meter", exact: true })
    .click();
  expect((await created).postDataJSON()).toMatchObject({
    device_id: camera.id,
    require_unassigned: true,
  });
  await expect(
    page.getByRole("heading", { name: "Meter using existing camera" }),
  ).toBeVisible();
  await expect(page.locator(".meter-camera-assignment")).toContainText(
    camera.name,
  );
  const devices = await readDevices();
  expect(devices.map((d: { id: string }) => d.id).sort()).toEqual(before);
  expect(
    devices.find((d: { id: string }) => d.id === camera.id)
      .assigned_meter_count,
  ).toBe(1);
});

test("deleting a meter requires confirmation and leaves its camera available", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Removal fixture",
      quantity: "water",
      device: {
        name: "Reusable camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto(`/#/meters/${meter.id}`);
  const actions = page.getByRole("button", { name: "Weitere Zähleraktionen" });
  const remove = page.getByRole("menuitem", { name: "Zähler löschen" });
  await actions.click();
  await remove.click();
  const dialog = page.getByRole("dialog").filter({ hasText: meter.name });
  await dialog.getByRole("button", { name: "Abbrechen" }).click();
  await expect(
    page.getByRole("heading", { name: meter.name, exact: true }),
  ).toBeVisible();
  await actions.click();
  await remove.click();
  await dialog.getByRole("button", { name: "Zähler löschen" }).click();
  await expect(page).toHaveURL(/#\/overview$/);
  await expect(
    page.getByRole("heading", { name: meter.name, exact: true }),
  ).toHaveCount(0);
  const devices = await (
    await page.request.get("/api/v1/devices", { headers })
  ).json();
  expect(
    devices.items.find((item: { id: string }) => item.id === meter.device_id)
      .assigned_meter_count,
  ).toBe(0);
});

test("an older photo list does not remove a photo that was just taken", async ({
  page,
}) => {
  await declineCameras(page);
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Slow list",
      quantity: "water",
      device: {
        name: "Camera with a slow list",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  // Only the photos that this test adds may appear.
  await page.route(`**/meters/${meter.id}/capture`, (route) =>
    route.fulfill({ status: 409, json: { detail: "Busy." } }),
  );
  await page.route(`**/meters/${meter.id}/area-suggestions*`, (route) =>
    route.fulfill({ json: { regions: [], uncertain_places: [] } }),
  );
  await page.goto(`/#/meters/${meter.id}/settings`);
  await expect(page.getByText("No camera photo yet")).toBeVisible();
  const jpeg = Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 100;
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
  let answer = () => {};
  const released = new Promise<void>((resolve) => (answer = resolve));
  let held = false;
  await page.route(`**/meters/${meter.id}/captures?*`, async (route) => {
    if (held) return route.continue();
    held = true;
    const response = await route.fetch();
    const body = await response.body();
    await released;
    await route.fulfill({ response, body });
  });
  await page.getByRole("button", { name: "Refresh data" }).click();
  await expect.poll(() => held).toBe(true);
  await takeFixturePhoto(page, meter.id, jpeg);
  const photo = page.locator(".reference-head");
  const shown = await photo.getAttribute("data-capture-id");
  const late = page.waitForResponse(`**/meters/${meter.id}/captures?*`);
  answer();
  await late;
  await page.waitForTimeout(300);
  await expect(photo).toHaveAttribute("data-capture-id", shown!);
});
