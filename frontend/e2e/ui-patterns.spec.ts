import { expect, test, type Locator } from "@playwright/test";

async function expectCheck(group: Locator) {
  const check = group.locator("[data-selected] .card-check");
  await expect(check).toBeVisible();
  const geometry = await check.evaluate((icon) => {
    const card = icon.parentElement!.getBoundingClientRect();
    const box = icon.getBoundingClientRect();
    return {
      centered: Math.abs(box.y + box.height / 2 - card.y - card.height / 2) < 1,
      trailing: card.right - box.right >= 12.59 && card.right - box.right <= 17,
      size: [box.width, box.height],
    };
  });
  expect(geometry).toEqual({ centered: true, trailing: true, size: [24, 24] });
}

async function expectTrailingVisuals(group: Locator, count: number) {
  await expectCheck(group);
  const cards = group.locator(".choice-card-visual");
  await expect(cards).toHaveCount(count);
  await expect
    .poll(() =>
      group.evaluate((element) =>
        Array.from(element.querySelectorAll(".choice-card-visual")).map(
          (visual) => {
            const copy =
              visual.parentElement!.querySelector(".choice-card-copy")!;
            const text = copy.getBoundingClientRect();
            const image = visual.getBoundingClientRect();
            const middle = (box: DOMRect) => box.y + box.height / 2;
            return {
              leftAligned: getComputedStyle(copy).textAlign === "start",
              rightOfText: image.left >= text.right + 7.18,
              alignedVertically: Math.abs(middle(text) - middle(image)) < 2,
            };
          },
        ),
      ),
    )
    .toEqual(
      Array.from({ length: count }, () => ({
        leftAligned: true,
        rightOfText: true,
        alignedVertically: true,
      })),
    );
}

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 375, height: 812 },
]) {
  test.describe(`Setup layout at ${viewport.width}px`, () => {
    test.use({ locale: "de-DE", viewport });

    test("keeps text beside the visual on photo source, board and USB cards", async ({
      page,
    }) => {
      // An unassigned camera adds the third photo source.
      const spare = await page.request.post("/api/v1/devices", {
        headers: { Authorization: "Bearer test-only-workspace" },
        data: {
          name: "Ersatzkamera",
          board: "external-camera",
          snapshot_url: "http://192.168.10.14/image.jpg",
        },
      });
      expect(spare.ok()).toBe(true);
      await page.goto("/");
      await page
        .getByLabel("Oder lokalen Schlüssel einfügen")
        .fill("test-only-workspace");
      await page
        .getByRole("button", { name: "Verbinden", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Zähler hinzufügen", exact: true })
        .first()
        .click();

      const dialog = page.getByRole("dialog");
      await expectCheck(dialog.locator(".meter-choices"));
      const next = dialog.getByRole("button", { name: "Weiter", exact: true });
      await next.click();
      const photoSource = dialog.getByRole("radiogroup").filter({
        has: page.getByRole("radio", {
          name: /Neue Kamera per USB einrichten/,
        }),
      });
      await expectTrailingVisuals(photoSource, 3);

      await next.click();
      await expect(
        dialog.getByRole("heading", { name: "Welche Platine hast du?" }),
      ).toBeVisible();
      await expectTrailingVisuals(dialog.getByRole("radiogroup"), 3);
      await dialog
        .getByRole("button", { name: "Weiter zur USB-Einrichtung" })
        .click();

      await expectTrailingVisuals(
        dialog.getByRole("radiogroup", { name: "USB-Verbindung" }),
        2,
      );
      await dialog
        .getByRole("button", { name: "Einrichtung abbrechen" })
        .click();
      await page
        .getByRole("dialog", { name: "Einrichtung verwerfen?" })
        .getByRole("button", { name: "Einrichtung verwerfen" })
        .click();
    });
  });
}
