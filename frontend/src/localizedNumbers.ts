// The API represents readings as decimal strings. Mapping characters individually
// keeps leading and trailing zeroes and avoids floating-point rounding.
const symbolCache = new Map<string, ReturnType<typeof numberSymbols>>();

function numberSymbols(locale: string) {
  const format = new Intl.NumberFormat(locale, { useGrouping: false });
  const decimal =
    format.formatToParts(0.1).find((part) => part.type === "decimal")?.value ??
    ".";
  const digits = Array.from({ length: 10 }, (_, digit) => format.format(digit));
  const inputs = new Map<string, string>();
  // Keyboards may use a script's own digits even if Intl defaults to Latin.
  const keyboardDigits = [
    "0123456789",
    "٠١٢٣٤٥٦٧٨٩",
    "۰۱۲۳۴۵۶۷۸۹",
    "०१२३४५६७८९",
    "০১২৩৪৫৬৭৮৯",
    "௦௧௨௩௪௫௬௭௮௯",
    "๐๑๒๓๔๕๖๗๘๙",
  ];
  for (const [index, digit] of digits.entries()) {
    inputs.set(digit, String(index));
    for (const keyboard of keyboardDigits)
      inputs.set(keyboard[index], String(index));
  }
  const inputSeparators = [...new Set([".", ",", "٫", decimal])];
  const digitClass = (include: (digit: string) => boolean) =>
    "[" +
    [...inputs]
      .filter(([, digit]) => include(digit))
      .map(([glyph]) => glyph)
      .join("") +
    "]";
  return {
    decimal,
    digits,
    inputs,
    inputSeparators,
    digit: digitClass(() => true),
    nonzero: digitClass((digit) => digit !== "0"),
    zero: digitClass((digit) => digit === "0"),
    separator: "[" + inputSeparators.join("") + "]",
  };
}

function symbols(locale: string) {
  let result = symbolCache.get(locale);
  if (!result) {
    result = numberSymbols(locale);
    symbolCache.set(locale, result);
  }
  return result;
}

export function formatReading(value: string, locale: string) {
  const { decimal, digits } = symbols(locale);
  return value.replace(/[0-9.]/g, (char) =>
    char === "." ? decimal : digits[Number(char)],
  );
}

// Rounded for reading at a glance. The exact amount is always shown next to it.
export function formatLiters(cubicMeters: string, locale: string) {
  const liters = Number(cubicMeters) * 1000;
  return new Intl.NumberFormat(locale, {
    maximumFractionDigits: Math.abs(liters) < 10 ? 1 : 0,
  })
    .formatToParts(liters)
    .map(({ type, value }) =>
      // A point or comma would look like a decimal separator beside the m³ value.
      type === "group" ? "\u202f" : value,
    )
    .join("");
}

export function normalizeReading(value: string, locale: string) {
  const { inputs, inputSeparators } = symbols(locale);
  return [...value]
    .map((char) =>
      inputSeparators.includes(char) ? "." : (inputs.get(char) ?? char),
    )
    .join("");
}

export function readingPattern(locale: string, canonicalPattern: string) {
  const { digit, zero, nonzero, separator } = symbols(locale);
  return canonicalPattern
    .replaceAll("[0-9]", digit)
    .replaceAll("[1-9]", nonzero)
    .replaceAll("[0]", zero)
    .replaceAll("[.]", separator);
}
