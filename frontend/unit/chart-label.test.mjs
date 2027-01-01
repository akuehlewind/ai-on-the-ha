import assert from "node:assert/strict";
import test from "node:test";
import { placeLabel } from "../src/chartLabel.ts";

const plot = { width: 280, height: 130 };
const label = { width: 110, height: 44 };
const bars = (heights) =>
  heights.map((high, index) => ({
    start: index / heights.length,
    end: (index + 1) / heights.length,
    low: 0,
    high,
  }));
const covers = ({ left, top }, { start, end, high }) =>
  left < end * plot.width &&
  left + label.width > start * plot.width &&
  top + label.height > (1 - high) * plot.height;
const inside = ({ left, top }) =>
  left >= 0 &&
  left + label.width <= plot.width &&
  top >= -12 &&
  top + label.height <= plot.height;

test("the label avoids the selected bar and its neighbours", () => {
  const day = bars([
    0,
    0,
    1,
    0,
    0.16,
    0,
    0,
    0,
    0.18,
    0.97,
    0.5,
    ...Array(13).fill(0),
  ]);
  for (const selected of day.keys()) {
    const place = placeLabel(label, plot, day, selected);
    assert.ok(inside(place));
    for (const index of [selected - 1, selected, selected + 1])
      if (day[index]?.high)
        assert.ok(!covers(place, day[index]), `${index} at ${selected}`);
  }
});

test("the label moves up and down with the height of the bar", () => {
  const low = placeLabel(label, plot, bars([0, 0, 0.1, 0, 0]), 2);
  const high = placeLabel(label, plot, bars([0, 0, 0.9, 0, 0]), 2);
  assert.ok(low.top > high.top);
});

test("the selected bar stays visible when every bar is high", () => {
  const year = bars(Array(12).fill(1));
  for (const selected of year.keys()) {
    const place = placeLabel(label, plot, year, selected);
    assert.ok(inside(place));
    assert.ok(!covers(place, year[selected]));
  }
});

test("a label wider than the chart starts at its edge", () => {
  const place = placeLabel({ width: 400, height: 44 }, plot, bars([1, 0]), 0);
  assert.equal(place.left, 0);
});
