import { test, expect } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
import ts from "typescript";
import { deApp } from "../src/deApp";
import { deSetup } from "../src/deSetup";
import { deApi } from "../src/deApi";
import { deFirmware } from "../src/deFirmware";

test("German messages preserve placeholders and cover literal UI keys", () => {
  const catalog = { ...deApp, ...deSetup, ...deApi, ...deFirmware };
  const placeholders = (value: string) =>
    (value.match(/\{\w+\}/g) ?? []).sort();
  for (const [key, value] of Object.entries(catalog)) {
    expect(placeholders(value), key).toEqual(placeholders(key));
  }
  const missing = new Set<string>();
  for (const name of readdirSync("src").filter((file) =>
    file.endsWith(".tsx"),
  )) {
    const file = ts.createSourceFile(
      name,
      readFileSync("src/" + name, "utf8"),
      ts.ScriptTarget.Latest,
    );
    const visit = (node: ts.Node) => {
      if (
        ts.isCallExpression(node) &&
        ts.isIdentifier(node.expression) &&
        node.expression.text === "t" &&
        ts.isStringLiteral(node.arguments[0]) &&
        !Object.hasOwn(catalog, node.arguments[0].text)
      )
        missing.add(node.arguments[0].text);
      ts.forEachChild(node, visit);
    };
    visit(file);
  }
  expect([...missing]).toEqual([]);
});

const sourceKeys = Object.keys({
  ...deSetup,
  ...deApi,
  ...deFirmware,
  ...deApp,
}).sort();
const localeDirectory = "src/locales";
const catalogFiles = readdirSync(localeDirectory).filter((file) =>
  file.endsWith(".json"),
);

for (const file of catalogFiles) {
  const language = file.replace(/\.json$/, "");
  test(`${language} catalog contains every message and preserves substitutions`, () => {
    expect(Intl.getCanonicalLocales(language)[0]).toBe(language);
    const messages = JSON.parse(
      readFileSync(localeDirectory + "/" + file, "utf8"),
    );
    expect(Object.keys(messages).sort()).toEqual(sourceKeys);
    const invalid = sourceKeys.filter((source) => {
      const value = messages[source];
      return (
        typeof value !== "string" ||
        !value.trim() ||
        // Filenames, protocol headers and example addresses are copied verbatim.
        (
          source.match(/api-token|Idempotency-Key|https?:\/\/[^\s]+?\.jpg/g) ??
          []
        ).some((literal) => !value.includes(literal)) ||
        // Several messages are fragments joined to dynamic text in the UI.
        value.match(/^\s*/)?.[0] !== source.match(/^\s*/)?.[0] ||
        value.match(/\s*$/)?.[0] !== source.match(/\s*$/)?.[0] ||
        (value.match(/\{\w+\}/g) ?? []).sort().join() !==
          (source.match(/\{\w+\}/g) ?? []).sort().join()
      );
    });
    expect(invalid).toEqual([]);
  });
}

test("translated messages avoid unexpected script fragments", () => {
  // CLDR groups Japanese and Korean writing systems into composite scripts.
  const componentScripts: Record<string, string[]> = {
    Hans: ["Han"],
    Hant: ["Han"],
    Jpan: ["Han", "Hiragana", "Katakana"],
    Kore: ["Hangul", "Han"],
  };
  // Latin technical names are valid in every catalog, but Russian and
  // Ukrainian words don't join directly to a Latin technical term.
  const mixedCyrillic = /[a-z]\p{Script=Cyrillic}|\p{Script=Cyrillic}[a-z]/iu;
  for (const file of catalogFiles) {
    const code = file.slice(0, -5);
    const script = new Intl.Locale(code).maximize().script!;
    const supportedLetters = new RegExp(
      [
        "Latin",
        "Common",
        "Inherited",
        ...(componentScripts[script] ?? [script]),
      ]
        .map((part) => `\\p{Script_Extensions=${part}}`)
        .join("|"),
      "u",
    );
    const messages: Record<string, string> = JSON.parse(
      readFileSync(localeDirectory + "/" + file, "utf8"),
    );
    const unexpected = Object.entries(messages).filter(
      ([source, value]) =>
        [...value].some(
          (letter) =>
            /\p{L}/u.test(letter) &&
            !supportedLetters.test(letter) &&
            !source.includes(letter),
        ) ||
        (["ru", "uk"].includes(code) && mixedCyrillic.test(value)),
    );
    expect(unexpected, file).toEqual([]);
  }
});

test("all shipped languages are selectable, persistent and loaded on demand", async ({
  page,
}) => {
  await page.goto("/");
  const selector = page.locator("select").first();
  const options = await selector
    .locator("option")
    .evaluateAll((elements) =>
      elements.map((option) => (option as HTMLOptionElement).value).sort(),
    );
  expect(options).toEqual(
    [
      "auto",
      "en",
      "de",
      ...catalogFiles.map((name) => name.slice(0, -5)),
    ].sort(),
  );
  const labels = await selector
    .locator("option[lang]")
    .evaluateAll((elements) =>
      elements.map((option) => ({
        code: option.getAttribute("lang")!,
        text: option.textContent ?? "",
      })),
    );
  for (const { code, text } of labels) {
    const initial = Array.from(text)[0];
    expect(initial, code).toBe(initial.toLocaleUpperCase(code));
  }
  test.setTimeout(60_000);
  for (const file of catalogFiles) {
    const code = file.slice(0, -5);
    const messages = JSON.parse(
      readFileSync(`${localeDirectory}/${file}`, "utf8"),
    );
    await selector.selectOption(code);
    await expect(page.locator("html")).toHaveAttribute("lang", code);
    await expect(selector).toHaveAccessibleName(messages["Language"]);
    await expect(page.locator("html")).toHaveAttribute(
      "dir",
      ["ar", "fa", "he", "ur"].includes(code) ? "rtl" : "ltr",
    );
    await expect(
      page.getByRole("button", { name: messages["Choose key file"] }),
    ).toBeVisible();
  }
  await selector.selectOption("sv");
  await page.reload();
  await expect(selector).toHaveValue("sv");
});

test("automatic selection uses the browser language list and preserves Chinese script", async ({
  page,
}) => {
  const traditional = catalogFiles.includes("zh-Hant.json");
  const browserTags = traditional ? ["xx", "zh-TW"] : ["xx", "de-AT"];
  await page.addInitScript(
    (tags) => Object.defineProperty(navigator, "languages", { value: tags }),
    browserTags,
  );
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute(
    "lang",
    traditional ? "zh-Hant" : "de-DE",
  );
  await expect(page.locator("select").first()).toHaveValue("auto");
});

if (catalogFiles.includes("nb.json") && !catalogFiles.includes("no.json")) {
  test("Norwegian browser preferences select the available Bokmål catalog", async ({
    page,
  }) => {
    await page.addInitScript(() =>
      Object.defineProperty(navigator, "languages", { value: ["no-NO", "en"] }),
    );
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "nb");
    await expect(page.locator("select").first()).toHaveValue("auto");
  });
}

test("language picker shows a focus ring for keyboard navigation and clears it on click", async ({
  page,
}) => {
  await page.goto("/");
  const selector = page.getByRole("combobox", { name: "Language" });
  await selector.click();
  await expect(selector).toBeFocused();
  await expect(selector).toHaveCSS("outline-style", "none");
  await expect(selector).toHaveCSS("box-shadow", "none");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Shift+Tab");
  await expect(selector).toBeFocused();
  await expect(selector).toHaveCSS("outline-style", "solid");
  await selector.click();
  await expect(selector).toHaveCSS("outline-style", "none");
});
