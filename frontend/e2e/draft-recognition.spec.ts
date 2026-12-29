import { expect, test } from "@playwright/test";
import type { components } from "../src/generated-api";

type Region = components["schemas"]["Region"];
type Preview = components["schemas"]["PreviewOut"];
const headers = { Authorization: "Bearer test-only-workspace" };

test("keeps independent digits when a changed frame is pending or unavailable", async ({
  page,
}) => {
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Draft recognition",
      quantity: "water",
      device: {
        name: "Draft recognition camera",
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
  await page.goto(`/#/meters/${meter.id}/settings/reading-setup`);
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 160;
    canvas.height = 100;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  const uploaded = await page.request.post(`${path}/fixture-image`, {
    headers: { ...headers, "Content-Type": "image/jpeg" },
    data: Buffer.from(jpeg, "base64"),
  });
  expect(uploaded.ok()).toBe(true);
  const capture = await uploaded.json();
  const regions: Region[] = [2, 1, 0].map((place, index) => ({
    id: `place-${place}`,
    label: `Place ${place}`,
    kind: index === 0 ? "digit" : "dial",
    decimal_place: place,
    x: 20 + index * 36,
    y: 38,
    width: 24,
    height: 24,
    zero_degrees: 0,
    clockwise: true,
  }));
  const saved = await page.request.post(`${path}/profiles`, {
    headers,
    data: { expected_revision: 0, reference_capture_id: capture.id, regions },
  });
  expect(saved.ok()).toBe(true);
  let phase: "initial" | "failure" | "success" | "orientation" = "initial";
  let releaseFailure: () => void;
  const pendingFailure = new Promise<void>((resolve) => {
    releaseFailure = resolve;
  });
  let releaseOrientation: () => void;
  const pendingOrientation = new Promise<void>((resolve) => {
    releaseOrientation = resolve;
  });
  await page.route(`**${path}/preview-draft`, async (route) => {
    const request = route.request().postDataJSON();
    const currentPhase = phase;
    if (currentPhase === "failure") {
      await pendingFailure;
      return route.fulfill({
        status: 503,
        json: { error: { message: "Recognition unavailable" } },
      });
    }
    if (currentPhase === "orientation") await pendingOrientation;
    const digits = currentPhase === "initial" ? [1, 2, 3] : [7, 4, 5];
    const preview: Preview = {
      capture_id: capture.id,
      profile_revision: 1,
      candidate_value: digits.join(""),
      status: "needs_review",
      reason: "Check the digits against the photo.",
      regions: request.regions.map((area: Region) => ({
        id: area.id,
        label: area.label,
        width: area.width,
        height: area.height,
        digit: digits[2 - area.decimal_place],
        mean_brightness: 200,
        example: null,
        can_label: area.kind === "digit",
        guidance: "",
      })),
      dx: 0,
      dy: 0,
      learned_digits: [],
      warnings: [],
    };
    await route.fulfill({ json: preview });
  });
  await page.reload();
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Reading areas").click();
  const status = page.locator(".digit-status");
  const cells = [
    button("Position 100"),
    button("Position 10"),
    button("Position 1"),
  ];
  await expect(status).toContainText("Preview · 123");
  await expect(cells[0]).toHaveText("1");
  await expect(cells[1]).toHaveText("2");
  await expect(cells[2]).toHaveText("3");
  await cells[2].click();
  const frame = page.locator(".roi-box.current");
  await frame.scrollIntoViewIfNeeded();
  async function moveFrame() {
    const before = (await frame.boundingBox())!;
    await page.mouse.move(
      before.x + before.width / 2,
      before.y + before.height / 2,
    );
    await page.mouse.down();
    await page.mouse.move(
      before.x + before.width / 2 + 10,
      before.y + before.height / 2 + 5,
    );
    await page.mouse.up();
    await expect
      .poll(async () => (await frame.boundingBox())!.x)
      .toBeGreaterThan(before.x);
  }
  phase = "failure";
  await moveFrame();
  await expect(page.locator(".calibration-footer .busy-status")).toHaveText(
    "Recognizing…",
  );
  await expect(cells[0]).toHaveText("1");
  await expect(cells[1]).toHaveText("–");
  await expect(cells[2]).toHaveText("–");
  releaseFailure!();
  await expect(status).toHaveText("Recognition unavailable");
  await expect(page.locator(".digit-result strong")).toHaveText(
    "Recognition unavailable",
  );
  await expect(cells[0]).toHaveText("1");
  await expect(cells[1]).toHaveText("–");
  await expect(cells[2]).toHaveText("–");
  phase = "success";
  await moveFrame();
  await expect(status).toContainText("Preview · 745");
  await expect(cells[0]).toHaveText("7");
  await expect(cells[1]).toHaveText("4");
  await expect(cells[2]).toHaveText("5");
  await expect(page.locator(".digit-result strong")).toHaveText("Detected · 5");
  // The centered mechanical frame retains identical geometry when mirrored,
  // but its pixels have changed and the earlier digit cannot be reused.
  phase = "orientation";
  await button("Mirror vertically").click();
  await expect(page.locator(".calibration-footer .busy-status")).toHaveText(
    "Recognizing…",
  );
  for (const cell of cells) await expect(cell).toHaveText("–");
  releaseOrientation!();
  await expect(status).toContainText("Preview · 745");
});
