import { expect, test, type Page } from "@playwright/test";

const headers = { Authorization: "Bearer test-only-workspace" };

export async function virtualCall(
  page: Page,
  method: string,
  path: string,
  data?: unknown,
) {
  const response = await page.request.fetch("/api/v1" + path, {
    method,
    headers,
    data,
  });
  expect(response.ok(), path + (await response.text())).toBe(true);
  return response.status() === 204 ? undefined : response.json();
}

export async function photo(page: Page, meter: string) {
  const job = await virtualCall(page, "POST", `/meters/${meter}/capture`, {});
  let state = job;
  await expect
    .poll(
      async () => {
        state = await virtualCall(page, "GET", `/jobs/${job.id}`);
        return state.state;
      },
      { timeout: 30_000 },
    )
    .toBe("succeeded");
  return state.capture_id as string;
}

export async function turnCamera(page: Page, device: string, turn: number) {
  await virtualCall(page, "PUT", `/devices/${device}/virtual-camera`, {
    per_hour: "0",
    moving: false,
    picture: { turn },
  });
}

/** A meter with saved areas. Every photo of it can be turned afterwards. */
export async function prepareMeter(
  page: Page,
  instrument: string,
  automatic: boolean,
) {
  // The first photo takes seconds, because the app looks for the best light and orientation.
  test.setTimeout(60_000);
  const meter = await virtualCall(page, "POST", "/setup", {
    name: "Turned",
    quantity: "water",
    unit: "m³",
    device: { board: "virtual-camera", snapshot_url: null, instrument },
  });
  const reference = await photo(page, meter.id);
  const { regions } = await virtualCall(
    page,
    "POST",
    `/meters/${meter.id}/area-suggestions`,
    { capture_id: reference, rotation: 0 },
  );
  await virtualCall(page, "POST", `/meters/${meter.id}/profiles`, {
    expected_revision: 0,
    reference_capture_id: reference,
    regions,
    auto_register: automatic,
    confirmed_initial_reading: "1234",
  });
  return { ...meter, regions, reference };
}

export async function openPage(page: Page, hash: string) {
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "en");
  });
  await page.goto("/" + hash);
}
