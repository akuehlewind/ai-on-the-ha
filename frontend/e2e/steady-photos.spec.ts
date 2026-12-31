import { expect, test, type Page } from "@playwright/test";
import {
  openPage,
  photo,
  prepareMeter,
  turnCamera,
  virtualCall as call,
} from "./virtual-fixture";

type Seen = {
  photo: string;
  left: number;
  top: number;
  width: number;
  height: number;
  turning: boolean;
  look: number[];
};

/** Note every state of the photo that a person can see, frame by frame. */
async function watch(page: Page) {
  await page.addInitScript(() => {
    const seen: unknown[] = [];
    const looks = new Map<string, number[]>();
    let last = "";
    Object.assign(window, { seenPhotos: seen });
    const look = (img: HTMLImageElement) => {
      const known = looks.get(img.src);
      if (known) return known;
      const canvas = document.createElement("canvas");
      canvas.width = 32;
      canvas.height = 24;
      const context = canvas.getContext("2d")!;
      context.drawImage(img, 0, 0, 32, 24);
      const { data } = context.getImageData(0, 0, 32, 24);
      const gray = Array.from({ length: 768 }, (_, i) => data[i * 4 + 1]);
      looks.set(img.src, gray);
      return gray;
    };
    const step = () => {
      requestAnimationFrame(step);
      const stages = ".image-stage, .reading-photo:not([data-state=loading])";
      for (const stage of document.querySelectorAll(stages)) {
        const img = stage.querySelector("img");
        if (!img?.complete || !img.naturalWidth) continue;
        if (getComputedStyle(img).visibility !== "visible") continue;
        const a = stage.getBoundingClientRect();
        const b = img.getBoundingClientRect();
        const round = (value: number) => Math.round(value * 1000) / 1000;
        const state = {
          photo: img.src,
          left: round((b.left - a.left) / a.width),
          top: round((b.top - a.top) / a.height),
          width: round(b.width / a.width),
          height: round(b.height / a.height),
          turning: img.classList.contains("photo-turning"),
          look: look(img),
        };
        const text = JSON.stringify(state);
        if (text !== last) seen.push(state);
        last = text;
      }
    };
    step();
  });
}
const seen = (page: Page) =>
  page.evaluate(
    () => (window as unknown as { seenPhotos: Seen[] }).seenPhotos,
  ) as Promise<Seen[]>;

/** Every visible state looks like the last one. Only the value may differ. */
async function expectSteady(page: Page) {
  const states = await seen(page);
  expect(states.length).toBeGreaterThan(0);
  const end = states[states.length - 1];
  for (const state of states) {
    expect(state.turning).toBe(false);
    for (const side of ["left", "top", "width", "height"] as const)
      expect(Math.abs(state[side] - end[side]), side).toBeLessThan(0.004);
    const difference =
      state.look.reduce((sum, v, i) => sum + Math.abs(v - end.look[i]), 0) /
      end.look.length;
    expect(difference).toBeLessThan(2.5);
  }
  return states;
}

const status = (page: Page) => page.locator(".next-step .digit-status");
const upright = "The camera was turned. The app shows the photo upright.";
const shown = async (page: Page) =>
  new Set((await seen(page)).map((state) => state.photo)).size;

for (const turn of [0, 180])
  test(`settings open with the final photo, camera turned by ${turn}`, async ({
    page,
  }) => {
    const meter = await prepareMeter(page, "water-dials", true);
    await turnCamera(page, meter.device_id, turn);
    await photo(page, meter.id);
    await watch(page);
    await openPage(page, `#/meters/${meter.id}/settings`);
    await expect(status(page)).toContainText("Preview · 1", {
      timeout: 20_000,
    });
    await page.waitForTimeout(700);
    await expectSteady(page);
    // The next photo replaces the first one without a gap or a jump.
    await page.getByRole("button", { name: "Take new photo" }).click();
    await expect.poll(() => shown(page), { timeout: 15_000 }).toBe(2);
    await expect(status(page)).toContainText("Preview · 1");
    await page.waitForTimeout(700);
    await expectSteady(page);
  });

test("a photo taken by itself replaces the older one without a gap or an error", async ({
  page,
}) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await page.addInitScript(() => {
    // The latest photo is already a minute old.
    const now = Date.now;
    Date.now = () => now() + 60_000;
    const seen: string[] = [];
    let shown = false;
    Object.assign(window, { seenProblems: seen });
    const step = () => {
      requestAnimationFrame(step);
      if (document.querySelector("[role=alert]")) seen.push("error");
      const visible =
        !!document.querySelector<HTMLImageElement>(".image-stage img")
          ?.naturalWidth;
      if (shown && !visible) seen.push("gap");
      shown ||= visible;
    };
    step();
  });
  await watch(page);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect.poll(() => shown(page), { timeout: 15_000 }).toBe(2);
  await expect(status(page)).toContainText("Preview · 1");
  await page.waitForTimeout(700);
  await expectSteady(page);
  expect(
    await page.evaluate(
      () => (window as unknown as { seenProblems: string[] }).seenProblems,
    ),
  ).toEqual([]);
});

test("a photo that cannot be loaded is reported and does not block the settings", async ({
  page,
}) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await photo(page, meter.id);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  await page.route("**/captures/*/image*", (route) =>
    route.fulfill({ status: 200, contentType: "image/jpeg", body: "broken" }),
  );
  const take = page.getByRole("button", { name: "Take new photo" });
  await take.click();
  await expect(page.getByRole("alert")).toContainText(
    "Could not load the new reference photo.",
    { timeout: 15_000 },
  );
  await expect(page.locator(".image-stage .busy-status")).toHaveCount(0);
  await expect(take).toBeEnabled();
});

test("the meter page and the settings keep the photo steady", async ({
  page,
}) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await call(page, "PATCH", `/meters/${meter.id}`, {
    enabled: true,
    interval_seconds: 3600,
  });
  await watch(page);
  await openPage(page, `#/meters/${meter.id}`);
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await page.waitForTimeout(500);
  await photo(page, meter.id);
  await expect.poll(() => shown(page), { timeout: 25_000 }).toBeGreaterThan(1);
  await page.waitForTimeout(700);
  await expectSteady(page);
  // The section is stored, so a restarted page shows it before searching again.
  let search = () => {};
  const held = new Promise<void>((resolve) => (search = resolve));
  await page.route("**/outline", async (route) => {
    await held;
    await route.continue();
  });
  await page.reload();
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.locator(".reading-photo img")).toBeVisible();
  search();
  await page.waitForTimeout(700);
  await expectSteady(page);
  const stored = async () =>
    (await call(page, "GET", "/meters")).items.find(
      ({ id }: { id: string }) => id === meter.id,
    ).automatic_view;
  const before = await stored();
  expect(before.zoom).toBeGreaterThan(1.1);
  // A camera that really stands farther away gets a new section, which is kept again.
  await call(page, "PUT", `/devices/${meter.device_id}/virtual-camera`, {
    per_hour: "0",
    moving: false,
    picture: { turn: 180, size: 75 },
  });
  await photo(page, meter.id);
  await page.reload();
  await expect
    .poll(async () => (await stored()).zoom, { timeout: 15_000 })
    .toBeGreaterThan(before.zoom * 1.15);
});

test("the hint about a turned camera appears once", async ({ page }) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText(upright, { timeout: 20_000 });
  await page.goto(`/#/meters/${meter.id}`);
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await page.goto(`/#/meters/${meter.id}/settings`);
  await expect(status(page)).toHaveText(/^Preview · 1[\d.,]+ m³$/, {
    timeout: 20_000,
  });
  await page.reload();
  await expect(status(page)).toHaveText(/^Preview · 1[\d.,]+ m³$/, {
    timeout: 20_000,
  });
  // Another turn is news again.
  await turnCamera(page, meter.device_id, 90);
  await photo(page, meter.id);
  await page.reload();
  await expect(status(page)).toContainText(upright, { timeout: 20_000 });
});

test("a saved zoom is there from the first moment", async ({ page }) => {
  const meter = await prepareMeter(page, "water-dials", true);
  await call(page, "PUT", `/meters/${meter.id}/photo-view`, {
    photo_view: { zoom: 3, x: 0, y: -90 },
  });
  await turnCamera(page, meter.device_id, 180);
  await photo(page, meter.id);
  await watch(page);
  await openPage(page, `#/meters/${meter.id}/settings`);
  await expect(status(page)).toContainText("Preview · 1", { timeout: 20_000 });
  await page.waitForTimeout(500);
  await expectSteady(page);
  await page.goto(`/#/meters/${meter.id}`);
  await page.reload();
  await expect(page.locator(".reading-photo-areas")).toBeVisible();
  await page.waitForTimeout(500);
  await expectSteady(page);
});

for (const width of [1440, 390])
  test(`the cards of the meter page never move while it loads, ${width} wide`, async ({
    page,
  }) => {
    test.setTimeout(60_000);
    await page.setViewportSize({ width, height: 900 });
    const meter = await prepareMeter(page, "water-dials", true);
    await photo(page, meter.id);
    const start = Math.floor(Date.now() / 86_400_000) * 86_400;
    let known = false;
    let slow = "/flow?";
    const answer = (url: string) => {
      if (url.includes("/flow?"))
        return {
          start,
          end: start + 86_400,
          unit: "L/min",
          points: known
            ? [{ start: start + 3600, end: start + 7200, value: "5.02" }]
            : [],
          highest: known ? "5.02" : null,
          highest_at: known ? start + 5400 : null,
        };
      return {
        amount: known ? "3.5535" : null,
        buckets: Array.from({ length: 24 }, (_, hour) => ({
          start: start + hour * 3600,
          end: start + (hour + 1) * 3600,
          amount: known ? "0.1481" : null,
        })),
      };
    };
    await page.route(/\/(usage|flow)\?/, async (route) => {
      const url = route.request().url();
      await new Promise((done) =>
        setTimeout(done, url.includes(slow) ? 500 : 100),
      );
      await route.fulfill({ json: answer(url) });
    });
    await page.route(/\/api\/v1\/meters(\?.*)?$/, async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      const flow = { value: "5.02", unit: "L/min", seconds: 300, at: "" };
      for (const item of data.items)
        Object.assign(item, { measures_flow: true, flow: known ? flow : null });
      await route.fulfill({ response, json: data });
    });
    await page.addInitScript(() => {
      const places: string[] = [];
      const ratios = new Set<string>();
      Object.assign(window, { cardPlaces: places, nextRatios: ratios });
      const step = () => {
        requestAnimationFrame(step);
        const cards = [".usage-card", ".current-reading", ".latest-meter-photo"]
          .map((card) => document.querySelector(card)?.getBoundingClientRect())
          .map(
            (box) =>
              box &&
              [box.x, box.y + scrollY, box.width, box.height].map(Math.round),
          );
        const next = document.querySelector(".reading-photo[data-state]");
        if (next) ratios.add(getComputedStyle(next).aspectRatio);
        if (!cards[0]) return;
        const text = JSON.stringify(cards);
        if (text !== places[places.length - 1]) places.push(text);
      };
      step();
    });
    const places = () =>
      page.evaluate(
        () => (window as unknown as { cardPlaces: string[] }).cardPlaces,
      );
    const all = new Set<string>();
    const settled = async () => {
      await expect(page.locator(".reading-photo-areas")).toBeVisible();
      await expect(page.locator(".usage-card .busy-status")).toHaveCount(0);
      await expect(page.locator(".flow-chart polyline")).toHaveCount(
        known ? 1 : 0,
      );
      await page.waitForTimeout(400);
      for (const place of await places()) all.add(place);
      expect([...all]).toHaveLength(1);
    };
    await openPage(page, `#/meters/${meter.id}`);
    await settled();
    // Values arrive while the page is open.
    known = true;
    await photo(page, meter.id);
    await page.getByRole("button", { name: "Refresh data" }).click();
    await expect(page.locator(".current-flow")).toContainText("5.02");
    // With a ratio of its own, WebKit would not keep the next photo inside the card.
    await expect
      .poll(() =>
        page.evaluate(() => [
          ...(window as unknown as { nextRatios: Set<string> }).nextRatios,
        ]),
      )
      .toEqual(["auto"]);
    await page.waitForTimeout(500);
    for (const place of await places()) all.add(place);
    await page.reload();
    await settled();
    slow = "/usage?";
    await page.reload();
    await settled();
  });
