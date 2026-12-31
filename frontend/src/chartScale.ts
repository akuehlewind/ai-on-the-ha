/** Two to five round values between zero and the highest one, for the lines of a chart. */
export function roundSteps(max: number) {
  if (!(max > 0) || !Number.isFinite(max)) return [];
  const power = Math.floor(Math.log10(max));
  for (const exponent of [power, power - 1])
    for (const digit of [5, 2, 1]) {
      // Negative powers of ten are not exact, but dividing by a whole number is.
      const step = (count: number) =>
        exponent < 0
          ? (count * digit) / 10 ** -exponent
          : count * digit * 10 ** exponent;
      const count = Math.floor(max / step(1) + 1e-9);
      if (count >= 2)
        return Array.from({ length: count }, (_, index) => step(index + 1));
    }
  return [];
}
