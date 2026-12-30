import { expect, test, type Page } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };

async function addCamera(page: Page, name: string, snapshotUrl?: string) {
  const response = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name,
      quantity: "water",
      device: {
        name,
        board: snapshotUrl ? "external-camera" : "esp32cam-ai-thinker",
        snapshot_url: snapshotUrl ?? null,
      },
    },
  });
  expect(response.ok()).toBe(true);
  return (await response.json()) as { id: string; device_id: string };
}

async function signIn(page: Page, path: string) {
  await page.goto(path);
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
}

test("a camera outside the known networks is allowed with one click", async ({
  page,
}) => {
  const meter = await addCamera(page, "Garage camera");
  await page.route("**/discover", (route) =>
    route.fulfill({ json: { host: "192.168.20.4" } }),
  );
  const requests: string[] = [];
  page.on("request", (request) => {
    if (/allowed-address|test-photo/.test(request.url()))
      requests.push(
        `${request.url().split("/").pop()} ${request.postDataJSON().host}`,
      );
  });
  await signIn(page, "/#/cameras");
  await page
    .locator(".device-row")
    .filter({ hasText: "Garage camera" })
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Connect camera" }).click();

  const question = page.getByRole("dialog", { name: "Allow this camera?" });
  await expect(question).toContainText("192.168.20.4");
  await question.getByRole("button", { name: "Cancel" }).click();
  await expect(question).toHaveCount(0);
  expect(requests).toEqual(["test-photo 192.168.20.4"]);

  await page.getByRole("button", { name: "Search again" }).click();
  await question.getByRole("button", { name: "Allow and connect" }).click();
  await expect(question).toHaveCount(0);
  // The server accepts the address now. No firmware was installed in this test.
  await expect(
    page.getByText("Prepare and install firmware for this camera first."),
  ).toBeVisible();
  expect(requests.slice(-2)).toEqual([
    "allowed-address 192.168.20.4",
    "test-photo 192.168.20.4",
  ]);
  await page.request.delete(`/api/v1/devices/${meter.device_id}`, { headers });
});

test("a blocked network camera is allowed from its meter", async ({ page }) => {
  const meter = await addCamera(
    page,
    "Shed meter",
    "http://192.168.20.6/snapshot.jpg",
  );
  let allowed = "";
  await page.route("**/allowed-address", (route) => {
    allowed = route.request().postDataJSON().host;
    return route.fulfill({ status: 204 });
  });
  // The first photo is taken as soon as the settings of a new meter open.
  await signIn(page, `/#/meters/${meter.id}/settings`);
  const question = page.getByRole("dialog", { name: "Allow this camera?" });
  await expect(question).toContainText("192.168.20.6");
  const retry = page.waitForRequest(/\/capture$/);
  await question.getByRole("button", { name: "Allow and connect" }).click();
  await retry;
  expect(allowed).toBe("192.168.20.6");
  await page.request.delete(`/api/v1/devices/${meter.device_id}`, { headers });
});

test("the USB step explains a page opened over http", async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, "isSecureContext", { value: false }),
  );
  const meter = await addCamera(page, "Http camera");
  await signIn(page, "/#/cameras");
  await page
    .locator(".device-row")
    .filter({ hasText: "Http camera" })
    .getByRole("button", { name: "More camera actions" })
    .click();
  await page.getByRole("menuitem", { name: "Prepare USB firmware" }).click();
  await expect(page.getByText(/address of this page starts/)).toContainText(
    "https://",
  );
  await expect(page.getByText(/camera_networks/)).toHaveCount(0);
  const [banner, detail] = await page
    .locator(".alert:has(.alert-detail)")
    .evaluate((alert) =>
      [alert, alert.querySelector(".alert-detail")!].map(
        (element) => getComputedStyle(element).fontSize,
      ),
    );
  expect(detail).toBe(banner);
  await page.request.delete(`/api/v1/devices/${meter.device_id}`, { headers });
});
