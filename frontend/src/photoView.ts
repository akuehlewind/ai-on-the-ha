/** The visible part of a photo. It only changes the display, never a reading. */
export type PhotoView = {
  zoom: number;
  /** Distance of the visible center from the center of the photo, in its pixels. */
  x: number;
  y: number;
};
export type PhotoSize = { width: number; height: number };
type Box = PhotoSize & { x: number; y: number };

export const stageRatio = 1.55;
export const maxZoom = 6;
export const wholePhoto: PhotoView = { zoom: 1, x: 0, y: 0 };

/** Height in photo pixels that the frame shows without zoom. */
export function fittedHeight({ width, height }: PhotoSize) {
  return Math.max(height, width / stageRatio);
}

/** Place the photo so that the visible part fills a frame with the ratio above. */
export function surfaceStyle(view: PhotoView, { width, height }: PhotoSize) {
  return {
    width: Math.min(1, width / height / stageRatio) * view.zoom * 100 + "%",
    transform: `translate(${(-view.x / width) * 100}%, ${(-view.y / height) * 100}%)`,
  };
}

/** The saved form of a view. Nobody sees smaller differences. */
export function roundView({ zoom, x, y }: PhotoView): PhotoView {
  return {
    zoom: Math.round(zoom * 100) / 100,
    // Adding zero turns -0 into 0.
    x: Math.round(x) + 0,
    y: Math.round(y) + 0,
  };
}

export function sameView(a: PhotoView | null, b: PhotoView | null) {
  return a && b ? a.zoom === b.zoom && a.x === b.x && a.y === b.y : a === b;
}

/** Keep the visible part inside the photo. */
export function limitView(view: PhotoView, size: PhotoSize): PhotoView {
  const zoom = Math.max(1, Math.min(maxZoom, view.zoom));
  const height = fittedHeight(size) / zoom;
  const reachX = Math.max(0, (size.width - height * stageRatio) / 2);
  const reachY = Math.max(0, (size.height - height) / 2);
  return {
    zoom,
    x: Math.max(-reachX, Math.min(reachX, view.x)),
    y: Math.max(-reachY, Math.min(reachY, view.y)),
  };
}

/** Fill the frame with the meter. Areas and their values always stay visible. */
export function viewOfMeter(
  outline: Box | null,
  areas: Box[],
  size: PhotoSize,
): PhotoView {
  if (!areas.length) return wholePhoto;
  const around = (boxes: Box[], margin: number) => {
    const left = Math.min(...boxes.map((box) => box.x));
    const top = Math.min(...boxes.map((box) => box.y));
    const right = Math.max(...boxes.map((box) => box.x + box.width));
    const bottom = Math.max(...boxes.map((box) => box.y + box.height));
    const extra = Math.max(right - left, bottom - top) * margin;
    return {
      x: left - extra,
      y: top - extra,
      width: right - left + 2 * extra,
      height: bottom - top + 2 * extra,
    };
  };
  const box = outline
    ? around([outline, around(areas, 0.1)], 0.03)
    : around(areas, 0.35);
  return limitView(
    {
      zoom:
        fittedHeight(size) / Math.max(box.height, box.width / stageRatio, 1),
      x: box.x + box.width / 2 - size.width / 2,
      y: box.y + box.height / 2 - size.height / 2,
    },
    size,
  );
}

/** Keep showing the same part after the photo was turned by some degrees. */
export function turnView(
  view: PhotoView,
  degrees: number,
  before: PhotoSize,
  after: PhotoSize,
): PhotoView {
  if (view.zoom === 1) return wholePhoto;
  const angle = (degrees * Math.PI) / 180;
  return limitView(
    {
      zoom: (view.zoom * fittedHeight(after)) / fittedHeight(before),
      x: view.x * Math.cos(angle) - view.y * Math.sin(angle),
      y: view.x * Math.sin(angle) + view.y * Math.cos(angle),
    },
    after,
  );
}

export type Transform = number[][];

/** Show the same part of the meter in another photo, in which it lies elsewhere. */
export function followView(
  view: PhotoView,
  [[a, b, x], [c, d, y]]: Transform,
  before: PhotoSize,
  after: PhotoSize,
): PhotoView {
  if (view.zoom === 1) return wholePhoto;
  const centerX = before.width / 2 + view.x;
  const centerY = before.height / 2 + view.y;
  return limitView(
    {
      zoom:
        (view.zoom * fittedHeight(after)) /
        fittedHeight(before) /
        Math.hypot(a, c),
      x: a * centerX + b * centerY + x - after.width / 2,
      y: c * centerX + d * centerY + y - after.height / 2,
    },
    after,
  );
}

export function inverse([[a, b, x], [c, d, y]]: Transform): Transform {
  const area = a * d - b * c;
  return [
    [d / area, -b / area, (b * y - d * x) / area],
    [-c / area, a / area, (c * x - a * y) / area],
  ];
}
