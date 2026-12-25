import { expect, test } from "@playwright/test";
import {
  formatReading,
  normalizeReading,
  readingPattern,
} from "../src/localizedNumbers";

test("meter readings retain exact digits through localized entry and display", () => {
  const pattern = "(?:[0]|[1-9][0-9]{0,9})(?:[.][0-9]{1,6})?";
  for (const locale of [
    "en-GB",
    "de-DE",
    "fr-FR",
    "ar-EG",
    "fa-IR",
    "bn-BD",
    "th-TH",
  ]) {
    const validate = new RegExp(
      "^" + readingPattern(locale, pattern) + "$",
      "u",
    );
    for (const value of ["0", "5301.615100", "9876543210.000001"]) {
      const shown = formatReading(value, locale);
      expect(validate.test(shown)).toBe(true);
      expect(normalizeReading(shown, locale)).toBe(value);
    }
    expect(formatReading("–", locale)).toBe("–");
    expect(validate.test(formatReading("01.00", locale))).toBe(false);
    expect(validate.test(formatReading("2.1234567", locale))).toBe(false);
    expect(validate.test("1,234.56")).toBe(false);
  }
  expect(formatReading("01.200", "de")).toBe("01,200");
  expect(normalizeReading("۰۵۳۰۱٫۶۱۵۰", "fa")).toBe("05301.6150");
  expect(normalizeReading("٥٣٠١٫٦١٥٠", "ar")).toBe("5301.6150");
  for (const [locale, input] of [
    ["hi", "१२.३४"],
    ["ta", "௧௨.௩௪"],
    ["th", "๑๒.๓๔"],
  ]) {
    expect(normalizeReading(input, locale)).toBe("12.34");
    expect(
      new RegExp("^" + readingPattern(locale, pattern) + "$", "u").test(input),
    ).toBe(true);
  }
});
