/** Positions on a gauge in photo pixels. Angles are clockwise from the top. */
export type Point = { x: number; y: number };
/** A number on the dial. The text is what a person typed. */
export type GaugeMark = Point & { text: string };
export type GaugeDraft = Point & { marks: GaugeMark[] };
type Size = { width: number; height: number };

export const angleTo = (center: Point, { x, y }: Point) =>
  ((Math.atan2(x - center.x, center.y - y) * 180) / Math.PI + 360) % 360;

export const pointAt = (center: Point, angle: number, radius: number) => ({
  x: center.x + radius * Math.sin((angle * Math.PI) / 180),
  y: center.y - radius * Math.cos((angle * Math.PI) / 180),
});

export const radiusOf = ({ x, y, marks }: GaugeDraft) =>
  marks.reduce((sum, mark) => sum + Math.hypot(mark.x - x, mark.y - y), 0) /
  marks.length;

/** Most dials leave a quarter free at the bottom, so start with that shape. */
export function commonScale(
  circle: (Point & { radius: number }) | null | undefined,
  { width, height }: Size,
): GaugeDraft {
  const center = circle ?? { x: width / 2, y: height / 2 };
  const radius = circle ? circle.radius * 0.75 : Math.min(width, height) * 0.3;
  return {
    x: center.x,
    y: center.y,
    marks: [
      { ...pointAt(center, 225, radius), text: "0" },
      { ...pointAt(center, 135, radius), text: "10" },
    ],
  };
}

/** The same positions after the photo was turned clockwise by quarter turns. */
export function turnScale<T extends Point & { marks: Point[] }>(
  scale: T,
  turns: number,
  size: Size,
): T {
  let { height } = size;
  let other = size.width;
  let turned = scale;
  for (let i = 0; i < ((turns % 4) + 4) % 4; i++) {
    const limit = height;
    const turn = <P extends Point>(point: P): P => ({
      ...point,
      x: limit - point.y,
      y: point.x,
    });
    turned = { ...turn(turned), marks: turned.marks.map(turn) };
    [height, other] = [other, height];
  }
  return turned;
}

/** Add a number in the middle of the largest gap. */
export function addMark(scale: GaugeDraft): GaugeDraft {
  const { marks } = scale;
  const angles = marks.map((mark) => angleTo(scale, mark));
  const gaps = angles
    .slice(1)
    .map((angle, index) => (angle - angles[index] + 360) % 360);
  const widest = gaps.indexOf(Math.max(...gaps));
  const between = pointAt(
    scale,
    angles[widest] + gaps[widest] / 2,
    radiusOf(scale),
  );
  return {
    ...scale,
    marks: [
      ...marks.slice(0, widest + 1),
      { ...between, text: "" },
      ...marks.slice(widest + 1),
    ],
  };
}

/** An SVG path along the scale. */
export function scalePath(scale: GaugeDraft) {
  const radius = radiusOf(scale);
  const first = angleTo(scale, scale.marks[0]);
  const last = angleTo(scale, scale.marks[scale.marks.length - 1]);
  const from = pointAt(scale, first, radius);
  const to = pointAt(scale, last, radius);
  const large = (last - first + 360) % 360 > 180 ? 1 : 0;
  return `M${from.x} ${from.y}A${radius} ${radius} 0 ${large} 1 ${to.x} ${to.y}`;
}
