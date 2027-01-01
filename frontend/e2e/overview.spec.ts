import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

test("overview shows a shared period, empty charts and independent meter navigation", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const makeMeter = async (name: string, quantity: string) => {
    const response = await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name,
        quantity,
        device: {
          name,
          board: "esp32cam-ai-thinker",
          snapshot_url:
            quantity === "water" ? "http://192.168.10.8/image.jpg" : null,
        },
      },
    });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const water = await makeMeter("Wasserzähler", "water");
  const gas = await makeMeter("Gaszähler", "gas");
  const photo = await page.request.post(
    `/api/v1/meters/${water.id}/fixture-image`,
    {
      headers: { ...headers, "Content-Type": "image/jpeg" },
      data: await readFile(
        new URL("../src/assets/esp32-cam-mb.jpg", import.meta.url),
      ),
    },
  );
  expect(photo.ok()).toBe(true);
  const capture = await photo.json();
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const data = await response.json();
    return route.fulfill({
      response,
      json: {
        ...data,
        items: data.items
          .filter((item: { id: string }) =>
            [water.id, gas.id].includes(item.id),
          )
          .map((item: { id: string }) =>
            item.id === water.id
              ? { ...item, latest_analysis: "unreadable" }
              : item,
          )
          .reverse(),
      },
    });
  });
  await page.route("**/usage?*", async (route) => {
    const url = new URL(route.request().url());
    const period = url.searchParams.get("period");
    const days = period === "day" ? 1 : period === "year" ? 12 : 7;
    const isWater = url.pathname.includes(water.id);
    const values = [
      null,
      0.02,
      0.03,
      null,
      null,
      0.06,
      0.1,
      0.04,
      null,
      0.09,
      0.08,
    ];
    const end = Date.parse("2026-12-14T07:00:00Z") / 1000;
    await route.fulfill({
      json: {
        amount: isWater ? (days === 1 ? "0.42" : "2.94") : null,
        buckets: Array.from({ length: days === 1 ? 24 : days }, (_, i) => ({
          end:
            end -
            (days === 1 ? 23 - i : days - i - 1) * (days === 1 ? 3600 : 86400),
          amount:
            isWater && values[i] != null ? String(values[i]! * days) : null,
        })),
        first: "2026-12-13T10:00:00Z",
        last: "2026-12-13T21:00:00Z",
      },
    });
  });
  await page.setViewportSize({ width: 390, height: 1080 });
  await page.goto("/");
  await page.getByLabel("Language", { exact: true }).selectOption("de");
  await page
    .getByLabel("Oder lokalen Schlüssel einfügen")
    .fill("test-only-workspace");
  await page.getByRole("button", { name: "Verbinden", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Übersicht" })).toBeVisible();
  await expect(page.locator(".usage-amount").first()).toContainText("0,42");
  await expect(page.getByText("Noch keine Verbrauchsdaten")).toBeVisible();
  expect(
    await page.evaluate(() => {
      const root = document.documentElement;
      return root.scrollWidth - root.clientWidth;
    }),
  ).toBeLessThanOrEqual(0);
  const previewDir = process.env.METER_PREVIEW_DIR;
  if (previewDir)
    await page.screenshot({
      path: join(previewDir, "verbrauch-mobil.png"),
      fullPage: true,
    });
  await page.setViewportSize({ width: 1440, height: 900 });
  if (previewDir)
    await page.screenshot({ path: join(previewDir, "verbrauch-desktop.png") });
  const heading = page.locator(".page-head h1");
  const addMeter = page.getByRole("button", {
    name: "Zähler hinzufügen",
    exact: true,
  });
  const start = async (target: ReturnType<typeof page.locator>) => {
    await expect(target).toBeVisible();
    const box = (await target.boundingBox())!;
    return { x: box.x, y: box.y };
  };
  const titleStart = await start(heading);
  const ctaStart = await start(addMeter);
  const addMeterSize = await addMeter.boundingBox();
  const sectionStart = await start(page.locator(".usage-overview"));
  expect(
    await page
      .locator(".brand img")
      .evaluate((img: HTMLImageElement) => img.naturalWidth),
  ).toBeGreaterThan(0);
  expect(await page.locator('link[rel="icon"]').getAttribute("href")).toMatch(
    /logo.*\.png$/,
  );
  for (const [nav, title] of [[/^Kameras/, "Kameras"]] as const) {
    await page.getByRole("button", { name: nav }).click();
    await expect(heading).toHaveText(title);
    expect(await start(heading)).toEqual(titleStart);
    const addCamera = page.getByRole("button", {
      name: "Kamera hinzufügen",
      exact: true,
    });
    const cameraAction = await addCamera.boundingBox();
    const meterAction = addMeterSize;
    expect(cameraAction!.y).toBe(ctaStart.y);
    expect(cameraAction!.x + cameraAction!.width).toBe(
      meterAction!.x + meterAction!.width,
    );
    const firstSection = page.locator(".page-head + *");
    expect(await start(firstSection)).toEqual(sectionStart);
  }
  await page.getByRole("button", { name: "Übersicht", exact: true }).click();
  await page.getByRole("button", { name: "Woche", exact: true }).click();
  await expect(page.locator(".usage-amount").first()).toContainText("2,94");
  await page.getByRole("button", { name: "Jahr", exact: true }).click();
  const dateLabel = page.locator(".overview-date-label");
  await expect(dateLabel).toHaveText(String(new Date().getFullYear()));
  await page.getByRole("button", { name: "Vorheriger Zeitraum" }).click();
  await expect(dateLabel).toHaveText(String(new Date().getFullYear() - 1));
  await page.getByRole("button", { name: "Nächster Zeitraum" }).click();
  await expect(
    page.getByRole("button", { name: "Nächster Zeitraum" }),
  ).toBeDisabled();
  const picker = page.getByRole("button", { name: /^Datum auswählen/ });
  await picker.click();
  const calendar = page.getByRole("dialog", { name: "Datum auswählen" });
  await expect(calendar).toBeVisible();
  const lastYear = String(new Date().getFullYear() - 1);
  if (new Date().getFullYear() % 10 === 0)
    await calendar.getByRole("button", { name: "Vorheriger Zeitraum" }).click();
  await calendar.getByRole("button", { name: lastYear, exact: true }).click();
  await expect(dateLabel).toHaveText(lastYear);
  await page.getByRole("button", { name: "Monat", exact: true }).click();
  await picker.click();
  await expect(calendar.locator(".picker-periods button")).toHaveCount(12);
  await calendar.getByRole("button", { name: "November", exact: true }).click();
  await expect(dateLabel).toHaveText("November " + lastYear);
  await page.getByRole("button", { name: "Woche", exact: true }).click();
  await picker.click();
  const week = calendar.locator(".picker-weeks button").nth(1);
  await expect(week.locator("span")).toHaveCount(7);
  const weekLabel = await week.getAttribute("aria-label");
  await week.press("Enter");
  await expect(dateLabel).toHaveText(weekLabel!);
  await picker.click();
  await expect(
    calendar.getByRole("button", { name: weekLabel!, exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Tag", exact: true }).click();
  await picker.click();
  await calendar.getByRole("button", { name: "Gestern", exact: true }).click();
  await expect(calendar).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Tag", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  const yesterday = await dateLabel.textContent();
  await picker.click();
  await calendar.getByRole("button", { name: "Heute", exact: true }).click();
  await expect(dateLabel).not.toHaveText(yesterday!);
  await expect(
    page.getByRole("button", { name: "Nächster Zeitraum" }),
  ).toBeDisabled();
  await picker.click();
  await calendar
    .locator(
      ".react-aria-CalendarCell:not([data-outside-month]):not([data-disabled])",
    )
    .first()
    .click();
  await expect(calendar).toHaveCount(0);
  const waterCard = page.locator(".usage-water");
  const chartBar = waterCard.locator(".bars button").first();
  await chartBar.hover();
  await expect(chartBar).toHaveAttribute("aria-pressed", "true");
  await waterCard.locator(".usage-amount").hover();
  await expect(chartBar).toHaveAttribute("aria-pressed", "false");
  await expect(waterCard.locator(".plot-top")).toHaveText("");
  const actionLayout = (card: typeof waterCard) =>
    card.locator(".card-action").evaluate((action) => {
      const row = action.getBoundingClientRect();
      const bounds = action
        .closest(".usage-card, .meter-card")!
        .getBoundingClientRect();
      const label = action.querySelector("span")!.getBoundingClientRect();
      const arrow = action
        .querySelector(".lucide-arrow-right")!
        .getBoundingClientRect();
      const styles = getComputedStyle(action);
      return {
        fullWidth: Math.abs(row.width - bounds.width) <= 2,
        padding: styles.padding,
        divider: styles.borderTopWidth,
        labelAtStart: Math.abs(label.left - row.left - 18) < 1,
        arrowAtEnd: Math.abs(row.right - arrow.right - 18) < 1,
      };
    });
  await expect(
    waterCard.getByRole("button", { name: "Zähler öffnen" }),
  ).toBeVisible();
  const expectedAction = {
    fullWidth: true,
    padding: "16.2px 18px",
    divider: "1px",
    labelAtStart: true,
    arrowAtEnd: true,
  };
  expect(await actionLayout(waterCard)).toEqual(expectedAction);

  const iconBounds = (await waterCard
    .locator(".icon-heading-symbol")
    .boundingBox())!;
  const textBounds = (await waterCard
    .locator(".icon-heading-copy")
    .boundingBox())!;
  expect(iconBounds.y).toBe(textBounds.y);
  expect(iconBounds.height).toBeCloseTo(textBounds.height, 1);
  const titleTrigger = waterCard.getByRole("button", {
    name: "Zählernamen bearbeiten",
  });
  const cardTitle = waterCard.getByRole("heading", {
    name: water.name,
    exact: true,
  });
  const titleColor = await cardTitle.evaluate(
    (element) => getComputedStyle(element).color,
  );
  await cardTitle.hover();
  await expect(titleTrigger).toHaveCSS("opacity", "1");
  await expect(cardTitle).toHaveCSS("color", titleColor);
  await titleTrigger.click();
  const overviewName = waterCard.getByRole("textbox", { name: "Zählername" });
  await overviewName.fill("Wasserzähler neu");
  await overviewName.press("Enter");
  const savedHeading = waterCard.getByRole("heading", {
    name: "Wasserzähler neu",
    exact: true,
  });
  await expect(savedHeading).toBeFocused();
  await expect(savedHeading).toHaveCSS("outline-style", "none");
  await expect(titleTrigger).not.toBeFocused();
  await expect(titleTrigger).not.toHaveAttribute("data-focus-visible");
  await page.keyboard.press("Tab");
  await expect(titleTrigger).toBeFocused();
  await expect(titleTrigger).toHaveAttribute("data-focus-visible", "true");
  await page.goto("/#/meters");
  await expect(page).toHaveURL(/#\/overview$/);
  await page.reload();
  await expect(
    page.locator(".sidebar").getByRole("button", { name: /^Zähler/ }),
  ).toHaveCount(0);
  await waterCard.getByRole("button", { name: "Zähler öffnen" }).click();
  await expect(
    page.getByRole("heading", { name: "Wasserzähler neu", level: 1 }),
  ).toBeVisible();
  await expect(page.getByLabel("Zähler auswählen")).toHaveCount(0);
  const detail = page.locator(".dashboard-grid.usage");
  const detailBar = detail.locator(".bars button").first();
  const barLabel = detail.locator(".plot-top");
  await detailBar.hover();
  await expect(barLabel).toHaveText(
    /^\d{2}:\d{2} – \d{2}:\d{2} · Keine Messwerte$/,
  );
  for (const period of ["Monat", "Woche"]) {
    await detail.getByRole("button", { name: period, exact: true }).click();
    await expect(detail.locator(".usage-amount")).toContainText("2,94");
    await detailBar.hover();
    await expect(barLabel).toHaveText(/^\d{2}\. \p{L}+\.? · Keine Messwerte$/u);
  }
  await expect(detail.locator(".compact-plot .bars button")).toHaveCount(7);
  await expect(detailBar).toHaveAttribute("aria-pressed", "true");
  await detail.locator(".usage-amount").hover();
  await expect(detailBar).toHaveAttribute("aria-pressed", "false");
  await detail.getByRole("button", { name: "Vorheriger Zeitraum" }).click();
  await expect(
    detail.getByRole("button", { name: "Nächster Zeitraum" }),
  ).toBeEnabled();
  await expect(
    detail.getByRole("img", { name: "Neuestes Zählerfoto" }),
  ).toBeVisible();
  const chartBounds = (await detail.locator(".consumption").boundingBox())!;
  const logBounds = (await detail.locator(".logbook").boundingBox())!;
  expect(logBounds.x).toBe(chartBounds.x);
  expect(logBounds.width).toBe(chartBounds.width);
  expect(logBounds.y).toBeGreaterThan(chartBounds.y + chartBounds.height);
  const warning = page.locator(".alert.warning");
  const unreadable = "Das letzte Foto konnte nicht abgelesen werden.";
  await expect(warning).toContainText(unreadable);
  await expect(detail.getByText(unreadable)).toHaveCount(0);
  const warningBounds = (await warning.boundingBox())!;
  const detailBounds = (await detail.boundingBox())!;
  expect(warningBounds.x).toBe(detailBounds.x);
  expect(warningBounds.width).toBe(detailBounds.width);
  expect(warningBounds.y + warningBounds.height).toBeLessThan(detailBounds.y);
  await expect(detail.locator(".capture-interval")).toHaveCount(0);
  const photoCard = detail.locator(".latest-meter-photo");
  const image = photoCard.getByRole("img", { name: "Neuestes Zählerfoto" });
  await expect(photoCard).not.toHaveCSS("box-shadow", "none");
  await expect(image).toHaveCSS("box-shadow", "none");
  await expect
    .poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBeGreaterThan(0);
  const imageBounds = (await image.boundingBox())!;
  const cardBounds = (await photoCard.boundingBox())!;
  expect(cardBounds.x).toBeGreaterThan(chartBounds.x + chartBounds.width);
  const frame = photoCard.locator(".reading-photo");
  expect(await frame.boundingBox()).toEqual(cardBounds);
  expect(cardBounds.width / cardBounds.height).toBeCloseTo(1.55, 2);
  const imageRatio = await image.evaluate(
    (img: HTMLImageElement) => img.naturalWidth / img.naturalHeight,
  );
  expect(imageBounds.width / imageBounds.height).toBeCloseTo(imageRatio, 2);
  const timestamp = photoCard.locator("time");
  await expect(timestamp).toHaveAttribute("datetime", capture.created_at);
  await expect(timestamp).toHaveText(/\d{2}\.\d{2}\.\d{4}.*\d{2}:\d{2}/);
  const stampBounds = (await timestamp.boundingBox())!;
  expect(
    cardBounds.x + cardBounds.width - stampBounds.x - stampBounds.width,
  ).toBeCloseTo(10.8, 1);
  expect(
    cardBounds.y + cardBounds.height - stampBounds.y - stampBounds.height,
  ).toBeCloseTo(10.8, 1);

  await page.setViewportSize({ width: 390, height: 900 });
  expect(await frame.boundingBox()).toEqual(await photoCard.boundingBox());
  expect(
    await page.evaluate(() => {
      const root = document.documentElement;
      return root.scrollWidth - root.clientWidth;
    }),
  ).toBeLessThanOrEqual(0);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page
    .getByRole("button", { name: "Zählereinstellungen", exact: true })
    .click();
  await expect(page).toHaveURL(/\/settings$/);
  const schedule = page.locator(".capture-interval");
  const pencilInterval = schedule.getByRole("button", {
    name: "Aufnahmeintervall bearbeiten",
  });
  const interval = schedule.locator(".capture-interval-trigger");
  const options = page.getByRole("listbox");
  await expect(interval).toHaveText("Aus");
  await expect(interval).toHaveCSS("border-top-width", "1px");
  expect((await interval.boundingBox())!.height).toBeCloseTo(32.4, 1);
  const closedWidth = (await interval.boundingBox())!.width;
  await interval.hover();
  await expect(pencilInterval).toHaveCSS("opacity", "1");
  await pencilInterval.click();
  await expect(options.getByRole("option").first()).toHaveText("Aus");
  await expect
    .poll(async () => (await interval.boundingBox())?.height)
    .toBeCloseTo(46.8, 1);
  expect((await interval.boundingBox())!.width).toBeGreaterThan(closedWidth);

  const saveInterval = async (label: string, keyboard = false) => {
    const saved = page.waitForResponse(
      (response) =>
        response.url().endsWith(`/api/v1/meters/${water.id}`) &&
        response.request().method() === "PATCH",
    );
    const option = options.getByRole("option", { name: label, exact: true });
    if (keyboard) await option.press("Enter");
    else await option.click();
    const response = await saved;
    expect(response.ok()).toBe(true);
    await expect(options).toBeHidden();
    return response.json();
  };
  expect(await saveInterval("15 Minuten")).toMatchObject({
    enabled: true,
    interval_seconds: 900,
  });
  await expect(interval).toHaveText("15 Minuten");
  await interval.click();
  await expect(options).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(options).toBeHidden();
  await expect(interval).toBeFocused();
  await interval.press("Enter");
  expect(await saveInterval("Aus", true)).toMatchObject({
    enabled: false,
    interval_seconds: 900,
  });
  await expect(interval).toHaveText("Aus");
  const intervalHeading = schedule.getByRole("heading", {
    name: "Aufnahmeintervall",
  });
  await expect(intervalHeading).toBeFocused();
  await expect(intervalHeading).toHaveCSS("outline-style", "none");
  await expect(interval).not.toBeFocused();
  await page
    .getByRole("navigation", { name: "Navigationspfad" })
    .getByRole("button", { name: "Wasserzähler neu", exact: true })
    .click();
  await expect(detail).toBeVisible();
  await page
    .getByRole("button", { name: "Zählernamen bearbeiten", exact: true })
    .click();
  const name = page.getByRole("textbox", { name: "Zählername", exact: true });
  await expect(name).toHaveCSS("border-top-left-radius", "10.8px");
  await name.fill("Wasserzähler Keller");
  await page.getByText("Verbrauch und Zählerstände", { exact: true }).click();
  await expect(name).toHaveCount(0);
  await expect(heading).toHaveText("Wasserzähler Keller");
  await page
    .getByRole("button", { name: "Zählernamen bearbeiten", exact: true })
    .click();
  await name.fill("Entwurf");
  await page.getByRole("button", { name: "Abbrechen", exact: true }).click();
  await expect(heading).toHaveText("Wasserzähler Keller");
  const breadcrumbs = page.getByRole("navigation", {
    name: "Navigationspfad",
  });
  await expect(breadcrumbs.locator('[aria-current="page"]')).toHaveText(
    "Wasserzähler Keller",
  );
  await expect(
    page.locator(".head-actions").getByRole("button", { name: "Alle Zähler" }),
  ).toHaveCount(0);
  await breadcrumbs
    .getByRole("button", { name: "Übersicht", exact: true })
    .click();
  await expect(page.locator(".usage-card")).toHaveCount(2);
});

test("the reading list grows beyond the largest server answer", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers,
      data: {
        name: "Long history",
        quantity: "water",
        device: {
          name: "Long history camera",
          snapshot_url: null,
          board: "esp32cam-ai-thinker",
        },
      },
    })
  ).json();
  const total = 505;
  await page.route(
    `**/api/v1/meters/${meter.id}/baseline-history?*`,
    (route) => {
      const query = new URL(route.request().url()).searchParams;
      const limit = Number(query.get("limit"));
      const offset = Number(query.get("offset"));
      if (limit < 1 || limit > 500) return route.fulfill({ status: 422 });
      const count = Math.max(0, Math.min(limit, total - offset));
      const items = Array.from({ length: count }, (_, index) => {
        const value = String(total - offset - index);
        const entry = {
          id: value,
          meter_id: meter.id,
          value,
          reason: "Test fixture",
          created_at: "2026-01-15T09:30:00Z",
        };
        return {
          latest: entry,
          earliest: entry,
          earliest_at: entry.created_at,
          count: 1,
          notes: [],
        };
      });
      return route.fulfill({ json: { total, items } });
    },
  );
  await page.goto(`/#/meters/${meter.id}`);
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const history = page.getByRole("region", { name: "Valid readings" });
  const rows = history.locator(".reading-history-row");
  const older = history.getByRole("button", { name: "Show older" });
  for (let shown = 20; shown < total; shown += 20) {
    await expect(rows).toHaveCount(shown);
    await older.click();
  }
  await expect(rows).toHaveCount(total);
  await expect(rows.last()).toContainText("1 m³");
  await expect(older).toHaveCount(0);
});

test("older valid readings load on request and can be edited or deleted", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await page.request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Reading history test",
      quantity: "water",
      device: {
        name: "History camera",
        board: "esp32cam-ai-thinker",
        snapshot_url: "http://192.168.10.1/fixture.jpg",
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  const path = `/api/v1/meters/${meter.id}/baseline-events`;
  for (let value = 1; value <= 21; value++) {
    const response = await page.request.post(path, {
      headers,
      data: { value: String(value) },
    });
    expect(response.ok()).toBe(true);
  }
  await page.goto(`/#/meters/${meter.id}`);
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();

  const history = page.getByRole("region", { name: "Valid readings" });
  const rows = history.locator(".reading-history-row");
  await expect(rows).toHaveCount(20);
  const older = history.getByRole("button", { name: "Show older" });
  const load = /\/baseline-history\?/;

  // A failed request keeps the list and can be repeated.
  await page.route(load, (route) =>
    route.fulfill({ status: 500, json: { detail: "Test failure" } }),
  );
  await older.click();
  await expect(history.getByRole("alert")).toBeVisible();
  await expect(rows).toHaveCount(20);
  await page.unroute(load);

  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(load, async (route) => {
    await held;
    await route.continue();
  });
  await older.click();
  await expect(history.getByRole("status")).toHaveText("Loading readings…");
  await expect(older).toBeDisabled();
  await expect(rows).toHaveCount(20);
  release();
  await expect(rows).toHaveCount(21);
  await expect(older).toHaveCount(0);
  await expect(rows.first()).toContainText("21 m³");
  await expect(rows.last()).toContainText("1 m³");
  const row = rows.last();
  await row.scrollIntoViewIfNeeded();
  await page.mouse.move(0, 0);
  const amount = row.getByRole("button", { name: "Edit reading 1 m³" });
  const rowBounds = (await row.boundingBox())!;
  const amountBounds = (await amount.boundingBox())!;
  expect(rowBounds.height).toBeLessThan(48);
  expect(amountBounds.x + amountBounds.width).toBeCloseTo(
    rowBounds.x + rowBounds.width,
    0,
  );
  const outlineColor = () =>
    amount.evaluate(
      (element) => getComputedStyle(element, "::after").borderTopColor,
    );
  const inactiveOutline = await outlineColor();
  await row.locator("time").hover();
  expect(await outlineColor()).toBe(inactiveOutline);
  await expect(row.getByRole("button", { name: "Delete reading" })).toHaveCount(
    0,
  );
  const amountColor = await amount.evaluate(
    (element) => getComputedStyle(element).color,
  );
  await amount.hover();
  expect(await outlineColor()).not.toBe(inactiveOutline);
  await expect(amount).toHaveCSS("color", amountColor);
  expect(await amount.boundingBox()).toEqual(amountBounds);
  await amount.click();
  const editor = rows.last().getByRole("textbox", { name: "Reading value" });
  const cancel = row.getByRole("button", { name: "Cancel" });
  await expect(editor).toHaveCSS("border-top-left-radius", "10.8px");
  await expect(row.getByRole("button", { name: "Save reading" })).toHaveCount(
    0,
  );
  await expect(
    row.getByRole("button", { name: "Delete reading" }),
  ).toBeVisible();
  await editor.fill("15");
  await cancel.click();
  await expect(amount).toHaveText("1 m³");
  await amount.click();
  await editor.press("Escape");
  await expect(amount).toBeFocused();
  await amount.press("Enter");
  await editor.press("Enter");
  const timestamp = row.locator("time");
  await expect(timestamp).toBeFocused();
  await expect(timestamp).toHaveCSS("outline-style", "none");
  await expect(amount).not.toBeFocused();
  await expect(amount).toHaveCSS("outline-style", "none");
  await amount.click();

  const inputBounds = (await editor.boundingBox())!;
  const cancelBounds = (await cancel.boundingBox())!;
  expect(inputBounds.height).toBeLessThan(36);
  expect(inputBounds.y + inputBounds.height / 2).toBeCloseTo(
    cancelBounds.y + cancelBounds.height / 2,
    0,
  );
  await editor.fill("1.5");
  await row.locator("time").click();
  await expect(rows.last()).toContainText("1.5 m³");
  await row.getByRole("button", { name: "Edit reading 1.5 m³" }).click();
  await rows.last().getByRole("button", { name: "Delete reading" }).click();
  const confirm = page.getByRole("dialog", { name: "Delete reading?" });
  await confirm.getByRole("button", { name: "Cancel" }).click();
  await expect(rows).toHaveCount(21);
  await expect(editor).toHaveValue("1.5");
  await rows.last().getByRole("button", { name: "Delete reading" }).click();
  await confirm
    .getByRole("button", { name: "Delete reading", exact: true })
    .click();
  await expect(rows).toHaveCount(20);
  await expect(older).toHaveCount(0);

  await rows
    .first()
    .getByRole("button", { name: "Edit reading 21 m³" })
    .click();
  const firstEditor = rows
    .first()
    .getByRole("textbox", { name: "Reading value" });
  await firstEditor.fill("22");
  await firstEditor.press("Enter");
  await expect(page.locator(".current-reading strong")).toHaveText("22 m³");
  await expect(
    rows.first().getByRole("button", { name: "Edit reading 22 m³" }),
  ).not.toBeFocused();
});

test("repeated readings appear once, the current one with its latest time", async ({
  page,
}) => {
  const meter = await (
    await page.request.post("/api/v1/setup", {
      headers: { Authorization: "Bearer test-only-workspace" },
      data: {
        name: "Grouped meter",
        quantity: "water",
        device: {
          name: "Camera",
          snapshot_url: null,
          board: "esp32cam-ai-thinker",
        },
      },
    })
  ).json();
  const base = `**/api/v1/meters/${meter.id}/baseline-history`;
  const items = ["09:17", "09:12", "09:07"].map((time, index) => ({
    created_at: `2026-12-20T${time}:00Z`,
    id: String(index),
    meter_id: meter.id,
    reason: "Automatic camera reading",
    value: "5301.6152",
  }));
  await page.route(base + "?*", (route) =>
    route.fulfill({
      json: {
        total: 1,
        items: [
          {
            latest: items[0],
            earliest: items[2],
            earliest_at: items[2].created_at,
            count: 3,
            notes: [],
          },
          {
            latest: { ...items[0], id: "older-latest", value: "5000" },
            earliest: {
              ...items[2],
              id: "older-earliest",
              value: "5000",
              created_at: "2026-12-19T09:00:00Z",
            },
            earliest_at: "2026-12-19T09:00:00Z",
            count: 2,
            notes: [],
          },
          {
            latest: { ...items[0], id: "single", value: "4000" },
            earliest: { ...items[0], id: "single", value: "4000" },
            earliest_at: items[0].created_at,
            count: 1,
            notes: [],
          },
        ],
      },
    }),
  );
  await page.goto(`/#/meters/${meter.id}`);
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const history = page.getByRole("region", { name: "Valid readings" });
  await expect(history.getByText(/no change/)).toHaveCount(0);
  await expect(history.locator("time")).toHaveCount(3);
  await expect(history.locator("time").first()).toHaveAttribute(
    "datetime",
    items[0].created_at,
  );
  await expect(history.locator("time").nth(1)).toHaveAttribute(
    "datetime",
    "2026-12-19T09:00:00Z",
  );
  await expect(
    history.getByRole("button", { name: /^Edit reading/ }),
  ).toHaveCount(3);
  await history
    .getByRole("button", { name: "Edit reading 5301.6152 m³" })
    .click();
  await expect(
    history.getByRole("textbox", { name: "Reading value" }),
  ).toHaveValue("5301.6152");
  await history.getByRole("textbox", { name: "Reading value" }).fill("5301.7");
  const edited = page.waitForRequest((request) => request.method() === "PATCH");
  await history.getByRole("textbox", { name: "Reading value" }).press("Enter");
  expect((await edited).url()).toContain(`/baseline-events/${items[0].id}`);
  await history.getByRole("button", { name: "Cancel" }).click();
  await page.evaluate(() => localStorage.setItem("meter-language", "de"));
  await page.reload();
  const germanHistory = page.getByRole("region", {
    name: "Gültige Zählerstände",
  });
  await expect(germanHistory.locator("time")).toHaveCount(3);
  await expect(germanHistory.getByText(/keine Änderung/)).toHaveCount(0);
});

test("overview cards reserve equal chart space in every data state", async ({
  page,
}) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const meters = await Promise.all(
    ["water", "gas", "energy", "generic"].map(async (quantity, index) => {
      const name =
        index === 3 ? "Zähler mit einem sehr langen Namen im Keller" : quantity;
      const response = await page.request.post("/api/v1/setup", {
        headers,
        data: {
          name,
          quantity,
          device: { name, board: "esp32cam-ai-thinker", snapshot_url: null },
        },
      });
      expect(response.ok()).toBe(true);
      return response.json();
    }),
  );
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const data = await response.json();
    await route.fulfill({
      response,
      json: {
        ...data,
        items: meters.map((meter) =>
          data.items.find((item: { id: string }) => item.id === meter.id),
        ),
      },
    });
  });
  let finishLoading!: () => void;
  const loading = new Promise<void>((resolve) => {
    finishLoading = resolve;
  });
  await page.route("**/usage?*", async (route) => {
    const index = meters.findIndex((meter) =>
      route.request().url().includes(meter.id),
    );
    if (index === 3) await loading;
    await route.fulfill({
      json: {
        amount: index === 0 ? "1.25" : index === 1 ? "0" : null,
        buckets: Array.from({ length: 24 }, (_, i) => ({
          end: Date.parse("2026-12-14T07:00:00Z") / 1000 + i * 3600,
          amount: index === 0 ? "1.25" : index === 1 ? "0" : null,
        })),
        first: null,
        last: null,
      },
    });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.getByLabel("Or paste the local key").fill("test-only-workspace");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const cards = page.locator(".usage-overview .usage-card");
  await expect(cards).toHaveCount(4);
  await expect(cards.nth(0).locator(".usage-amount")).toContainText("1.25");
  await expect(cards.nth(1).locator(".usage-amount")).toContainText("0");
  await expect(cards.nth(0).locator(".usage-liters")).toHaveText(
    "1\u202f250 L",
  );
  // Gas is billed by volume or energy, so liters only help for water.
  await expect(cards.nth(1).locator(".usage-liters")).toHaveCount(0);
  await expect(cards.nth(2).getByRole("status")).toHaveText(
    "No consumption data yet",
  );
  await expect(cards.nth(3).getByRole("status")).toHaveText(
    "Loading readings…",
  );
  const geometry = () =>
    cards.evaluateAll((items) =>
      items.map((card) => {
        const bounds = card.getBoundingClientRect();
        const plot = card
          .querySelector(".compact-plot, .usage-placeholder")!
          .getBoundingClientRect();
        const bars = card
          .querySelector(".bars, .placeholder-bars")!
          .getBoundingClientRect();
        const footer = card
          .querySelector(".card-action")!
          .getBoundingClientRect();
        return {
          top: bounds.top,
          height: bounds.height,
          plotHeight: plot.height,
          plotTop: plot.top - bounds.top,
          barsHeight: bars.height,
          barsTop: bars.top - bounds.top,
          footerTop: footer.top - bounds.top,
        };
      }),
    );
  const verifyGeometry = async () => {
    const bounds = await geometry();
    const { top: _, ...first } = bounds[0];
    for (const { top, ...card } of bounds) {
      for (const key of Object.keys(first) as (keyof typeof first)[]) {
        expect(card[key]).toBeCloseTo(first[key], 0);
      }
    }
    expect(first.barsHeight).toBeCloseTo(130.5, 1);
    for (const card of [cards.nth(0), cards.nth(1)]) {
      const gap = await card.evaluate((element) => {
        const axis = element.querySelector(".axis")!.getBoundingClientRect();
        const divider = element
          .querySelector(".card-action")!
          .getBoundingClientRect();
        return divider.top - axis.bottom;
      });
      expect(gap).toBeGreaterThanOrEqual(12);
      expect(gap).toBeLessThanOrEqual(16);
    }
    expect(bounds[3].top).toBeGreaterThan(bounds[0].top);
    return first;
  };
  const desktop = await verifyGeometry();
  await cards.first().locator(".bars button").first().hover();
  await expect(cards.first().locator(".plot-top")).toContainText(
    "1.25 m³ · 1\u202f250\u00a0L",
  );
  await expect(cards.first().locator(".plot-top")).toHaveCSS("opacity", "1");
  expect(await verifyGeometry()).toEqual(desktop);
  const verifyLabelPosition = async () => {
    const card = cards.first();
    const chart = (await card.locator(".bars").boundingBox())!;
    for (const index of [0, 6, 12, 23]) {
      const bar = card.locator(".bars button").nth(index);
      await bar.hover();
      await expect(bar).toHaveAttribute("aria-pressed", "true");
      const label = (await card.locator(".plot-top").boundingBox())!;
      const target = (await bar.boundingBox())!;
      const center = target.x + target.width / 2;
      expect(label.x).toBeLessThanOrEqual(center);
      expect(label.x + label.width).toBeGreaterThanOrEqual(center);
      expect(label.x).toBeGreaterThanOrEqual(chart.x - 1);
      expect(label.x + label.width).toBeLessThanOrEqual(
        chart.x + chart.width + 1,
      );
    }
  };
  await verifyLabelPosition();
  const direction = (dir: string) =>
    page.evaluate((dir) => (document.documentElement.dir = dir), dir);
  await direction("rtl");
  await verifyLabelPosition();
  await direction("ltr");
  await cards.first().locator(".usage-amount").hover();
  await expect(cards.first().locator(".plot-top")).toHaveCSS("opacity", "0");
  await page.setViewportSize({ width: 390, height: 900 });
  const mobile = await verifyGeometry();
  await verifyLabelPosition();
  expect(
    await page.evaluate(() => {
      const root = document.documentElement;
      return root.scrollWidth - root.clientWidth;
    }),
  ).toBeLessThanOrEqual(0);
  finishLoading();
  await expect(cards.nth(3).getByRole("status")).toHaveText(
    "No consumption data yet",
  );
  expect(await verifyGeometry()).toEqual(mobile);
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(await verifyGeometry()).toEqual(desktop);
});

test("shows that scheduled photos are missing", async ({ page, request }) => {
  const headers = { Authorization: "Bearer test-only-workspace" };
  const created = await request.post("/api/v1/setup", {
    headers,
    data: {
      name: "Meter without photos",
      quantity: "water",
      device: {
        name: "Camera without photos",
        board: "esp32cam-ai-thinker",
        snapshot_url: null,
      },
    },
  });
  expect(created.ok()).toBe(true);
  const meter = await created.json();
  let overdue = true;
  await page.route("**/api/v1/meters", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    return route.fulfill({
      response,
      json: {
        ...data,
        items: data.items
          .filter((item: { id: string }) => item.id === meter.id)
          .map((item: object) => ({
            ...item,
            enabled: true,
            photo_overdue: overdue,
          })),
      },
    });
  });
  await page.addInitScript(() => {
    sessionStorage.setItem("meter-token", "test-only-workspace");
    localStorage.setItem("meter-language", "de");
  });
  await page.goto(`/#/meters/${meter.id}`);
  const warning = page.locator(".alert.warning");
  await expect(warning).toContainText("Es fehlen automatische Fotos.");
  overdue = false;
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Meter without photos", level: 1 }),
  ).toBeVisible();
  await expect(warning).toHaveCount(0);
});
