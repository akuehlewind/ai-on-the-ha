import assert from "node:assert/strict";
import test from "node:test";
import {
  formatReading,
  normalizeReading,
  readingPattern,
} from "../src/localizedNumbers.ts";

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
      assert.equal(validate.test(shown), true);
      assert.equal(normalizeReading(shown, locale), value);
    }
    assert.equal(formatReading("–", locale), "–");
    assert.equal(validate.test(formatReading("01.00", locale)), false);
    assert.equal(validate.test(formatReading("2.1234567", locale)), false);
    assert.equal(validate.test("1,234.56"), false);
  }
  assert.equal(formatReading("01.200", "de"), "01,200");
  assert.equal(normalizeReading("۰۵۳۰۱٫۶۱۵۰", "fa"), "05301.6150");
  assert.equal(normalizeReading("٥٣٠١٫٦١٥٠", "ar"), "5301.6150");
  for (const [locale, input] of [
    ["hi", "१२.३४"],
    ["ta", "௧௨.௩௪"],
    ["th", "๑๒.๓๔"],
  ]) {
    assert.equal(normalizeReading(input, locale), "12.34");
    assert.equal(
      new RegExp("^" + readingPattern(locale, pattern) + "$", "u").test(input),
      true,
    );
  }
  assert.equal(normalizeReading("?", "de"), "?");
});
