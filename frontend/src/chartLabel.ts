/** A bar, or the part of a line that belongs to one time. Shares from 0 to 1,
 * across from the earliest time and up from the bottom of the chart. */
export type ChartShape = {
  start: number;
  end: number;
  low: number;
  high: number;
};
type Size = { width: number; height: number };
type Box = { left: number; right: number; top: number; bottom: number };

/** The label may reach a little into the free space above the chart. */
const above = 12;
/** Space between the label and the selected value. */
const gap = 8;

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));

/**
 * Finds the place for the label of the selected value. It never covers that
 * value if there is room beside it, leaves its neighbours visible where possible
 * and stays close to it. Lower costs mean a better place.
 */
export function placeLabel(
  label: Size,
  plot: Size,
  shapes: ChartShape[],
  selected: number,
) {
  const boxes = shapes.map(({ start, end, low, high }) => {
    // A thin line is as important as a narrow bar.
    const center = ((start + end) / 2) * plot.width;
    const half = Math.max(((end - start) / 2) * plot.width, 1.5);
    return {
      left: center - half,
      right: center + half,
      top: Math.min((1 - high) * plot.height, plot.height - 2),
      bottom: (1 - low) * plot.height,
    };
  });
  const target = boxes[selected];
  const center = (target.left + target.right) / 2;
  const keep = {
    left: target.left - gap,
    right: target.right + gap,
    top: target.top - gap,
    bottom: target.bottom,
  };
  const near = plot.width / 8;
  const obstacles = boxes.map((box, index) => ({
    box,
    weight:
      index === selected
        ? 0
        : Math.abs(index - selected) === 1
          ? 20
          : Math.abs((box.left + box.right) / 2 - center) < near
            ? 4
            : 1,
  }));
  const furthest = Math.max(0, plot.width - label.width);
  const lefts = [center - label.width / 2];
  for (let step = 0; step <= 64; step += 4)
    lefts.push(keep.right + step, keep.left - label.width - step);
  let best = { left: 0, top: 0, cost: Infinity };
  for (const wanted of lefts) {
    const left = Math.min(Math.max(wanted, 0), furthest);
    for (let top = -above; top <= plot.height - label.height; top += 4) {
      const box = {
        left,
        right: left + label.width,
        top,
        bottom: top + label.height,
      };
      const distance = Math.hypot(
        Math.max(keep.left - box.right, box.left - keep.right, 0),
        Math.max(keep.top - box.bottom, box.top - target.top, 0),
      );
      let cost = overlap(box, keep) * 1000 + distance * 5;
      for (const { box: other, weight } of obstacles)
        cost += overlap(box, other) * weight;
      if (cost < best.cost) best = { left, top, cost };
    }
  }
  return best;
}
