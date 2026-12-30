import { expect, test } from "@playwright/test";

const views = [
  { name: "overview", path: "/", button: "Zähler hinzufügen" },
  { name: "cameras", path: "/#/cameras", button: "Kamera hinzufügen" },
];

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 900 },
]) {
  test.describe(`Empty views at ${viewport.width}px`, () => {
    test.use({ viewport, locale: "de-DE", colorScheme: "light" });

    for (const view of views) {
      test(`${view.name} explains the first step`, async ({ page }) => {
        for (const list of ["meters", "devices"])
          await page.route(`**/api/v1/${list}`, (route) =>
            route.fulfill({ json: { items: [] } }),
          );
        await page.addInitScript(() => {
          sessionStorage.setItem("meter-token", "test-only-workspace");
          localStorage.setItem("meter-language", "de");
        });
        await page.goto(view.path);
        const card = page.locator(".empty-card");
        const picture = card.locator("img");
        await expect(picture).toBeVisible();
        await expect
          .poll(() =>
            picture.evaluate((image: HTMLImageElement) => image.naturalWidth),
          )
          .toBeGreaterThan(0);

        // One font for all texts, and one size below the heading.
        const fonts = await card
          .locator("h2, p, button, .empty-hint")
          .evaluateAll((elements) =>
            elements.map((element) => {
              const style = getComputedStyle(element);
              return { family: style.fontFamily, size: style.fontSize };
            }),
          );
        expect(fonts).toHaveLength(4);
        expect(new Set(fonts.map((font) => font.family)).size).toBe(1);
        expect(new Set(fonts.slice(1).map((font) => font.size)).size).toBe(1);
        expect(
          await card.evaluate((element) => element.scrollWidth),
        ).toBeLessThanOrEqual(
          await card.evaluate((element) => element.clientWidth),
        );
        await expect(card).toHaveScreenshot(
          `empty-${view.name}-${viewport.width}.png`,
          { maxDiffPixelRatio: 0.005 },
        );

        // The action is offered once, inside the card.
        const action = page.getByRole("button", { name: view.button });
        await expect(action).toHaveCount(1);
        await action.click();
        await expect(page.getByRole("dialog")).toBeVisible();
      });
    }

    test("diagnostics stay available without a camera", async ({ page }) => {
      await page.route("**/api/v1/devices", (route) =>
        route.fulfill({ json: { items: [] } }),
      );
      await page.addInitScript(() => {
        sessionStorage.setItem("meter-token", "test-only-workspace");
        localStorage.setItem("meter-language", "de");
      });
      await page.goto("/#/cameras");
      await expect(
        page.getByRole("button", { name: "Diagnosedaten herunterladen" }),
      ).toBeVisible();
    });
  });
}
