import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { reading } from "./i18n";
import { Modal } from "./Modal";
import { PhotoTimestamp } from "./PhotoTimestamp";
import { enlargedStyle, type PhotoSize, type PhotoView } from "./photoView";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type Region = Schema["ProfileOut"]["regions"][number];
type Matrix = Schema["PhotoPlacement"]["matrix"];

/** Where the saved areas lie in a photo. Their values stay upright. */
export function placeAreas(regions: Region[], matrix?: Matrix): Region[] {
  const [[a, b, x], [c, d, y]] = matrix ?? [
    [1, 0, 0],
    [0, 1, 0],
  ];
  const scale = Math.hypot(a, c);
  return regions
    .filter((region) => region.kind !== "anchor")
    .map((region) => {
      const centerX = region.x + region.width / 2;
      const centerY = region.y + region.height / 2;
      const width = region.width * scale;
      const height = region.height * scale;
      return {
        ...region,
        x: a * centerX + b * centerY + x - width / 2,
        y: c * centerX + d * centerY + y - height / 2,
        width,
        height,
      };
    });
}

/** The frames of a photo with the value above each of them, as in the meter settings. */
export function PhotoAreas({
  regions,
  matrix,
  size,
  digits,
}: {
  regions: Region[];
  matrix?: Matrix;
  size: PhotoSize;
  digits?: Schema["PhotoDigits"]["digits"];
}) {
  const [[a, b, x], [c, d, y]] = matrix ?? [
    [1, 0, 0],
    [0, 1, 0],
  ];
  const kind = (region: Region) =>
    (region.kind === "dial" ? "dial-area" : "digit-area") +
    (digits?.[region.id] === null ? " unclear" : "");
  return (
    <>
      <svg
        className="reading-photo-areas"
        aria-hidden="true"
        viewBox={`0 0 ${size.width} ${size.height}`}
      >
        <g transform={`matrix(${a} ${c} ${b} ${d} ${x} ${y})`}>
          {regions
            .filter((r) => r.kind !== "anchor")
            .map((r) =>
              r.kind === "dial" ? (
                <ellipse
                  key={r.id}
                  className={kind(r)}
                  cx={r.x + r.width / 2}
                  cy={r.y + r.height / 2}
                  rx={r.width / 2}
                  ry={r.height / 2}
                />
              ) : (
                <rect
                  key={r.id}
                  className={kind(r)}
                  x={r.x}
                  y={r.y}
                  width={r.width}
                  height={r.height}
                />
              ),
            )}
        </g>
      </svg>
      {digits &&
        placeAreas(regions, matrix)
          .filter((r) => digits[r.id] !== undefined)
          .map((r) => (
            <span
              key={r.id}
              aria-hidden="true"
              className={
                "area-value " +
                kind(r) +
                (r.y < size.height * 0.1 ? " value-below" : "")
              }
              style={{
                left: `${(r.x / size.width) * 100}%`,
                top: `${(r.y / size.height) * 100}%`,
                width: `${(r.width / size.width) * 100}%`,
                height: `${(r.height / size.height) * 100}%`,
              }}
            >
              <strong className="roi-value">
                {digits[r.id] === null ? "?" : reading(String(digits[r.id]))}
              </strong>
            </span>
          ))}
    </>
  );
}

/** The photo of the meter page in large, with everything that is marked in it. */
export function PhotoLightbox({
  title,
  at,
  size,
  view,
  areas,
  children,
  onClose,
}: {
  title: string;
  at: string | null;
  size: PhotoSize & { src: string };
  view: PhotoView;
  areas: Region[];
  children: ReactNode;
  onClose: () => void;
}) {
  return (
    <Modal title={title} className="camera-photo-lightbox" onClose={onClose}>
      <Stage size={size} view={view} areas={areas} title={title} at={at}>
        {children}
      </Stage>
    </Modal>
  );
}

function Stage({
  title,
  at,
  size,
  view,
  areas,
  children,
}: {
  title: string;
  at: string | null;
  size: PhotoSize & { src: string };
  view: PhotoView;
  areas: Region[];
  children: ReactNode;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const [frame, setFrame] = useState<PhotoSize>();
  useLayoutEffect(() => {
    const measure = () =>
      setFrame({
        width: stage.current!.clientWidth,
        height: stage.current!.clientHeight,
      });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(stage.current!);
    return () => observer.disconnect();
  }, []);
  const surface = frame && enlargedStyle(view, areas, size, frame);
  return (
    <div className="lightbox-stage" ref={stage}>
      {surface && (
        <div
          className="lightbox-photo"
          style={{
            width: surface.width,
            height: (surface.width * size.height) / size.width,
          }}
        >
          <div className="image-surface" style={surface}>
            <img src={size.src} alt={title} />
            {children}
          </div>
          {at && <PhotoTimestamp at={at} />}
        </div>
      )}
    </div>
  );
}
