import { test, expect } from "@playwright/test";
import { bootAddress } from "../src/usb";

test("boot reader waits for the entire Wi-Fi address across packets", async () => {
  const encoder = new TextEncoder();
  const port = {
    async *rawRead() {
      for (const part of [
        "Gateway: 10.1.1.1\nIP Add",
        "ress: 192.168.10.1",
        "52\r\n",
      ])
        yield encoder.encode(part);
    },
  };
  expect(await bootAddress(port)).toBe("192.168.10.152");
});

test("connection modes show the active target and can stop waiting for a test photo", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  await page.clock.install({ time: new Date("2026-01-15T12:00:00Z") });
  const m = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Automatic meter",
        quantity: "water",
        draft: true,
        device: {
          name: "Automatic camera",
          board: "esp32cam-ai-thinker",
          snapshot_url: null,
        },
      },
    })
  ).json();
  await page.route("**/api/v1/system", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    return route.fulfill({
      response,
      json: { ...(await response.json()), camera_networks_configured: true },
    });
  });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "serial", {
      configurable: true,
      value: {
        async requestPort() {
          return {
            async open() {},
            async setSignals() {},
            async close() {},
            readable: new ReadableStream({
              start(controller) {
                controller.enqueue(
                  new TextEncoder().encode("IP Address: 192.168.10.9\r\n"),
                );
              },
            }),
          };
        },
      },
    });
  });
  const targets: string[] = [];
  const discoveryPending = Promise.withResolvers<void>();
  const photoPending = Promise.withResolvers<void>();
  await page.route("**/discover", async (route) => {
    await discoveryPending.promise;
    await route.fulfill({ json: { host: "192.168.10.2" } });
  });
  await page.route("**/test-photo", async (route) => {
    expect(route.request().url()).toContain(m.id);
    targets.push(route.request().postDataJSON().host);
    if (targets.length === 1) await photoPending.promise;
    return route.fulfill({
      status: 504,
      json: { error: { message: "Photo timed out" } },
    });
  });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  const row = page
    .locator(".device-row")
    .filter({ hasText: "Automatic camera" });
  await row.getByRole("button", { name: "More camera actions" }).click();
  await page.getByRole("menuitem", { name: "Connect camera" }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByText(
      `Device name · meter-${m.device_id.replaceAll("-", "").slice(0, 12)}.local`,
    ),
  ).toBeVisible();
  const progress = dialog.locator(".task-progress");
  await page.clock.fastForward(10_000);
  await expect(progress).toContainText(/Elapsed 0:1\d/);
  discoveryPending.resolve();
  await expect(dialog.getByText("IP address · 192.168.10.2")).toBeVisible();
  await expect(progress).toContainText("Elapsed 0:00");
  await expect(dialog.getByRole("progressbar")).toHaveCSS("height", "10px");
  await expect(dialog.getByRole("radiogroup")).toHaveCount(0);
  await expect(
    dialog.getByRole("button", { name: "Keep setup for later" }),
  ).toHaveCount(0);
  await dialog.getByRole("button", { name: "Stop checking" }).click();
  await expect(
    dialog.getByText(/A requested photo may still appear/),
  ).toBeVisible();
  const search = dialog.getByRole("button", { name: "Search again" });
  await expect(search).toBeDisabled();
  photoPending.resolve();
  await expect(search).toBeEnabled();
  await expect(dialog.getByText("Photo timed out")).toHaveCount(0);
  await expect(dialog.getByLabel("Camera IP address")).toHaveCount(0);

  const modes = dialog
    .getByRole("radiogroup", { name: "Connection method" })
    .locator(".connection-mode");
  await expect(modes).toHaveCount(3);
  await expect(modes.first()).toHaveCSS("display", "grid");
  await expect(modes.first()).toHaveCSS("min-height", "44px");
  const viewport = page.viewportSize()!;
  await page.setViewportSize({ width: 375, height: 812 });
  await expect
    .poll(() =>
      modes.evaluateAll((segments) => {
        const boxes = segments.map((segment) =>
          segment.getBoundingClientRect(),
        );
        return boxes.every(
          (box) => box.y === boxes[0].y && box.right <= innerWidth,
        );
      }),
    )
    .toBe(true);
  await page.setViewportSize(viewport);
  const manual = dialog.getByRole("radio", { name: "IP address" });
  await dialog.getByText("IP address", { exact: true }).click();
  const ip = dialog.getByLabel("Camera IP address");
  await expect(ip).toHaveValue("192.168.10.2");
  await ip.fill("192.168.10.4");
  await dialog.getByRole("button", { name: "Check address" }).click();
  await expect(dialog.getByText("Photo timed out")).toBeVisible();
  await expect(dialog.getByText("Last checked · 192.168.10.4")).toBeVisible();

  await manual.focus();
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByRole("radio", { name: "USB" })).toBeChecked();
  await expect(ip).toHaveCount(0);
  await dialog.getByRole("button", { name: "Find via USB" }).click();
  await expect(dialog.getByText("Last checked · 192.168.10.9")).toBeVisible();
  expect(targets).toEqual(["192.168.10.2", "192.168.10.4", "192.168.10.9"]);

  let transferRequests = 0;
  await page.route("**/test-photo", (route) => {
    const body = route.request().postDataJSON();
    if (body.replace_device_id) {
      expect(body).toEqual({
        host: "192.168.10.9",
        replace_device_id: "old-camera",
      });
      transferRequests++;
      return route.fulfill({
        status: 504,
        json: { error: { message: "Photo timed out" } },
      });
    }
    return route.fulfill({
      status: 409,
      json: {
        error: {
          code: "camera_already_assigned",
          message: "The camera is already assigned to another meter setup.",
          device_id: "old-camera",
          device_name: "Old meter",
        },
      },
    });
  });
  const usb = dialog.getByRole("button", { name: "Find via USB" });
  const move = page.getByRole("dialog", { name: "Move camera connection?" });
  await usb.click();
  await expect(move.getByText(/Old meter/)).toBeVisible();
  await move.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(transferRequests).toBe(0);
  await usb.click();
  await move.getByRole("button", { name: "Move camera connection" }).click();
  await expect(dialog.getByText("Photo timed out")).toBeVisible();
  expect(transferRequests).toBe(1);
});

test("shows current IP status and a verified USB connection on each camera card", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const names = ["Status camera", "Offline camera"];
  const [camera, offline] = await Promise.all(
    names.map(async (name) =>
      (
        await page.request.post("/api/v1/devices", {
          headers,
          data: { name, board: "esp32cam-ai-thinker", snapshot_url: null },
        })
      ).json(),
    ),
  );
  let status = "online";
  await page.route("**/api/v1/devices/reachability", (route) =>
    route.fulfill({ json: { [camera.id]: status, [offline.id]: "offline" } }),
  );
  const system = await page.request.get("/api/v1/system", { headers });
  expect(system.ok()).toBe(true);
  const capabilities = {
    ...(await system.json()),
    camera_networks_configured: true,
  };
  await page.route("**/api/v1/system", (route) =>
    route.fulfill({ json: capabilities }),
  );
  await page.route(`**/devices/${camera.id}/connection`, (route) =>
    route.fulfill({ json: {} }),
  );
  await page.addInitScript(() => {
    const serial = new EventTarget();
    const port = {
      async open() {},
      async setSignals() {},
      async close() {},
      readable: new ReadableStream({
        start(controller) {
          controller.enqueue(
            new TextEncoder().encode("IP Address: 192.168.10.11\r\n"),
          );
        },
      }),
    };
    let attached = true;
    const mock = Object.assign(serial, {
      async requestPort() {
        return port;
      },
      async getPorts() {
        return attached ? [port] : [];
      },
    });
    Object.defineProperty(navigator, "serial", { value: mock });
    window.addEventListener("test-usb-disconnect", () => {
      attached = false;
      mock.dispatchEvent(new Event("disconnect"));
    });
  });
  await page.goto("/#/cameras");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const card = page.locator(".device-row").filter({ hasText: names[0] });
  const other = page.locator(".device-row").filter({ hasText: names[1] });
  await expect(card.getByText("Online", { exact: true })).toBeVisible();
  await expect(other.getByText("Offline", { exact: true })).toBeVisible();
  await expect(card.getByText("USB connected", { exact: true })).toHaveCount(0);

  await card.getByRole("button", { name: "More camera actions" }).click();
  await page.getByRole("menuitem", { name: "Connect camera" }).click();
  await page.getByRole("dialog").getByText("USB", { exact: true }).click();
  await page.getByRole("button", { name: "Find via USB" }).click();
  await expect(card.getByText("USB connected", { exact: true })).toBeVisible();
  await expect(other.getByText("USB connected", { exact: true })).toHaveCount(
    0,
  );
  await page.evaluate(() =>
    window.dispatchEvent(new Event("test-usb-disconnect")),
  );
  await expect(
    card.getByText("USB disconnected", { exact: true }),
  ).toBeVisible();

  status = "offline";
  await page.getByTitle("Refresh data").click();
  await expect(card.getByText("Offline", { exact: true })).toBeVisible();
});
