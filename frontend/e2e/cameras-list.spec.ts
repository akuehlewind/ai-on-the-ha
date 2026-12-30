import { expect, test } from "@playwright/test";

test("camera cards use at most two columns and contain their controls", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const deviceIds: string[] = [];
  for (const index of [1, 2, 3, 4]) {
    const response = await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Assigned grid meter " + index,
        quantity: "water",
        device: {
          name:
            index === 4
              ? "Grid camera with a longer name and meter assignment"
              : "Grid camera " + index,
          board: "esp32cam-ai-thinker",
          snapshot_url: null,
        },
      },
    });
    expect(response.ok()).toBe(true);
    deviceIds.push((await response.json()).device_id);
  }
  await page.route("**/api/v1/devices", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.items = json.items
      .filter((device: { id: string }) => deviceIds.includes(device.id))
      .map((device: { id: string }) => ({
        ...device,
        native_host: device.id === deviceIds[0] ? null : "192.168.10.2",
        firmware_version:
          device.id === deviceIds[0]
            ? null
            : device.id === deviceIds[1]
              ? "0.1.0-alpha.1"
              : "0.1.0-alpha.2",
        update_available: device.id === deviceIds[1],
      }));
    await route.fulfill({ response, json });
  });
  await page.route("**/devices/*/updates", (route) =>
    route.fulfill({
      json: {
        available: true,
        target: "0.1.0-alpha.2",
        time: "03:00",
        zone: "Europe/Berlin",
        enabled: false,
        saved: true,
        result: route.request().url().includes(deviceIds[2])
          ? "Update completed"
          : null,
      },
    }),
  );
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto("/#/cameras");
  const cards = page.locator(".camera-list .device-row");
  await expect(cards).toHaveCount(4);
  await expect(cards.locator(".firmware-update-button")).toHaveCount(1);
  await expect(cards.getByRole("switch")).toHaveCount(3);
  for (const [width, columns] of [
    [1700, 2],
    [1280, 2],
    [375, 1],
  ]) {
    await page.setViewportSize({ width, height: 900 });
    const measureBoxes = () =>
      cards.evaluateAll((elements) =>
        elements.map((element) => {
          const { x, y, width, height } = element.getBoundingClientRect();
          const footer = element
            .querySelector(".camera-firmware-footer")!
            .getBoundingClientRect();
          const header = element
            .querySelector(".camera-identity")!
            .getBoundingClientRect();
          const footerContent = element
            .querySelector(".firmware-footer-content")!
            .getBoundingClientRect();
          return {
            x,
            y,
            width,
            height,
            footerOffset: footer.y - y,
            footerHeight: footer.height,
            headerHeight: header.height,
            footerContentHeight: footerContent.height,
          };
        }),
      );
    await expect
      .poll(async () => {
        const measured = await measureBoxes();
        return Math.max(
          Math.abs(
            measured[0].footerOffset -
              Math.max(...measured.map((box) => box.headerHeight)) -
              1,
          ),
          Math.abs(
            measured[0].footerHeight -
              Math.max(
                ...measured
                  .slice(0, columns > 1 ? undefined : 1)
                  .map((box) => box.footerContentHeight),
              ) -
              1,
          ),
        );
      })
      .toBeLessThan(0.5);
    const boxes = await measureBoxes();
    expect(new Set(boxes.map((box) => box.x)).size).toBe(columns);
    expect(new Set(boxes.map((box) => box.y)).size).toBe(
      Math.ceil(boxes.length / columns),
    );
    if (columns > 1)
      expect(new Set(boxes.map((box) => box.height)).size).toBe(1);
    expect(new Set(boxes.map((box) => box.footerOffset)).size).toBe(1);
    expect(boxes[0].footerOffset).toBeCloseTo(
      Math.max(...boxes.map((box) => box.headerHeight)) + 1,
      0,
    );
    // Cards below each other keep their own footer height.
    const tallest = Math.max(...boxes.map((box) => box.footerContentHeight));
    for (const box of boxes)
      expect(box.footerHeight).toBeCloseTo(
        (columns > 1 ? tallest : box.footerContentHeight) + 1,
        0,
      );
    const gridBounds = (await page.locator(".camera-cards").boundingBox())!;
    const diagnosticsBounds = (await page
      .locator(".camera-resources")
      .boundingBox())!;
    expect(diagnosticsBounds.x).toBeCloseTo(gridBounds.x, 0);
    expect(diagnosticsBounds.width).toBeCloseTo(gridBounds.width, 0);
    expect(diagnosticsBounds.y).toBeGreaterThan(
      gridBounds.y + gridBounds.height,
    );
    for (const card of await cards.all()) {
      const bounds = (await card.boundingBox())!;
      const identity = (await card.locator(".camera-identity").boundingBox())!;
      const photo = (await card.locator(".camera-list-preview").boundingBox())!;
      const title = (await card
        .locator(".camera-identity-copy")
        .boundingBox())!;
      const actions = (await card
        .locator(".camera-card-actions")
        .boundingBox())!;
      expect(photo.x + photo.width).toBeLessThan(title.x);
      expect(title.x + title.width).toBeLessThan(actions.x);
      expect(actions.y).toBeCloseTo(photo.y, 0);
      expect(actions.x + actions.width).toBeLessThan(
        identity.x + identity.width,
      );
      const footer = card.locator(".camera-firmware-footer");
      const footerBounds = (await footer.boundingBox())!;
      // On a phone, the switch moves below an offered update.
      const offered = await footer.locator(".firmware-update-button").count();
      expect(footerBounds.height).toBeLessThanOrEqual(
        offered && columns === 1 ? 90 : 50,
      );
      expect(footerBounds.width).toBeCloseTo(bounds.width - 2, 0);
      expect(footerBounds.y + footerBounds.height).toBeCloseTo(
        bounds.y + bounds.height - 1,
        0,
      );
      for (const control of [
        card.locator(".overflow-trigger"),
        card.locator(".camera-ip-badge"),
        ...(await footer.getByRole("switch").all()),
        ...(await footer.locator(".firmware-update-button").all()),
      ]) {
        await expect(control).toBeVisible();
        const box = (await control.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(bounds.x);
        expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width);
      }
    }
    expect(
      await page.evaluate(() => {
        const root = document.documentElement;
        return root.scrollWidth - root.clientWidth;
      }),
    ).toBeLessThanOrEqual(0);
  }
});

test("shows the camera's latest oriented photo and cached connection badge", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Camera list meter",
      quantity: "water",
      device: {
        name: "Camera list preview",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const otherMeter = await page.request.post("/api/v1/meters", {
    headers,
    data: {
      name: "Second camera list meter",
      device_id: meter.device_id,
      quantity: "water",
      unit: "m³",
      interval_seconds: 900,
    },
  });
  expect(otherMeter.ok()).toBe(true);
  const other = await otherMeter.json();
  let cacheReads = 0;
  let state = "online";
  await page.route("**/api/v1/devices/reachability", (route) => {
    cacheReads++;
    return route.fulfill({ json: { [meter.device_id]: state } });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/");
  const jpeg = Buffer.from(
    await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 160;
      canvas.height = 100;
      return canvas.toDataURL("image/jpeg").split(",")[1];
    }),
    "base64",
  );
  const upload = async (id: string) => {
    const response = await page.request.post(
      `/api/v1/meters/${id}/fixture-image`,
      {
        headers: { ...headers, "Content-Type": "image/jpeg" },
        data: jpeg,
      },
    );
    expect(response.ok()).toBe(true);
    return response.json();
  };
  await upload(meter.id);
  const latest = await upload(other.id);
  const saved = await page.request.post(`/api/v1/meters/${other.id}/profiles`, {
    headers,
    data: {
      expected_revision: 0,
      reference_capture_id: latest.id,
      rotation: 90,
      regions: [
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
      ],
    },
  });
  expect(saved.ok()).toBe(true);
  await expect.poll(() => cacheReads).toBeGreaterThan(0);
  await page.getByTitle("Refresh data").click();
  await page.getByRole("button", { name: "Cameras", exact: true }).click();
  const card = page
    .locator(".device-row")
    .filter({ hasText: "Camera list preview" });
  const badge = card.locator(".camera-ip-badge");
  await expect(badge).toHaveText("Online");
  await expect(badge).toHaveAttribute("data-state", "online");
  const photo = card.getByRole("img", {
    name: "Latest photo of Camera list preview",
  });
  await expect(photo).toBeVisible();
  await expect
    .poll(() =>
      photo.evaluate((img: HTMLImageElement) => [
        img.naturalWidth,
        img.naturalHeight,
      ]),
    )
    .toEqual([100, 160]);
  await expect(photo).toHaveCSS("object-fit", "cover");
  const menu = card.getByRole("button", { name: "More camera actions" });
  const preview = card.locator(".camera-list-preview");
  await expect(preview.locator("time")).toHaveCount(0);
  await expect(
    card.locator(".camera-assigned-meters + .camera-capture-date time"),
  ).toHaveAttribute("datetime", latest.created_at);
  expect((await preview.boundingBox())!.width).toBeCloseTo(65.7, 0);
  expect((await preview.boundingBox())!.height).toBeCloseTo(65.7, 0);
  const enlarge = card.getByRole("button", {
    name: "Enlarge photo of Camera list preview",
  });
  const imageRequest = page.waitForResponse((response) =>
    response.url().includes(`/captures/${latest.id}/image?`),
  );
  await enlarge.click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("img", { name: "Latest photo of Camera list preview" }),
  ).toBeVisible();
  await expect(
    dialog.getByRole("img", { name: "Latest photo of Camera list preview" }),
  ).toHaveCSS("object-fit", "contain");
  expect((await imageRequest).ok()).toBe(true);
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 800 });
    const dimensions = await dialog
      .getByRole("img", { name: "Latest photo of Camera list preview" })
      .evaluate((image: HTMLImageElement) => {
        const fit = Math.min(
          image.clientWidth / image.naturalWidth,
          image.clientHeight / image.naturalHeight,
        );
        return {
          width: fit * image.naturalWidth,
          height: fit * image.naturalHeight,
        };
      });
    expect(dimensions.width).toBeGreaterThan(width === 375 ? 260 : 380);
    expect(dimensions.height).toBeGreaterThan(400);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(enlarge).toBeFocused();
  await expect(
    page.getByRole("menuitem", { name: "Delete camera" }),
  ).toHaveCount(0);
  await menu.click();
  await expect(
    page.getByRole("menuitem", { name: "Delete camera" }),
  ).toBeVisible();
  await expect(
    page.getByRole("menuitem", { name: "Device details" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("menuitem", { name: "Delete camera" }),
  ).toHaveCount(0);
  state = "offline";
  await expect(badge).toHaveText("Offline", { timeout: 8000 });
  await expect(badge).toHaveAttribute("data-state", "offline");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(photo).toBeVisible();
  await expect(preview.locator("time")).toHaveCount(0);
  await expect(
    card.locator(".camera-assigned-meters + .camera-capture-date time"),
  ).toHaveAttribute("datetime", latest.created_at);
  expect((await preview.boundingBox())!.width).toBeCloseTo(46.8, 0);
  expect((await preview.boundingBox())!.height).toBeCloseTo(46.8, 0);
  expect(
    await page.evaluate(() => {
      const root = document.documentElement;
      return root.scrollWidth - root.clientWidth;
    }),
  ).toBeLessThanOrEqual(0);
  await card.getByRole("link", { name: "Second camera list meter" }).click();
  await expect(
    page.getByRole("heading", {
      name: "Second camera list meter",
      exact: true,
    }),
  ).toBeVisible();
});
