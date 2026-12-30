import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import { t } from "./i18n";
import {
  angleTo,
  pointAt,
  radiusOf,
  scalePath,
  type GaugeDraft,
  type Point,
} from "./gaugeScale";

/** The scale and the needle on the photo. Every point can be moved. */
export function GaugeOverlay({
  scale,
  needle,
  width,
  height,
  disabled,
  change,
}: {
  scale: GaugeDraft;
  needle?: number | null;
  width: number;
  height: number;
  disabled: boolean;
  change: (scale: GaugeDraft) => void;
}) {
  const last = scale.marks.length - 1;
  const names = scale.marks.map((mark, index) =>
    index === 0
      ? t("Start of the scale")
      : index === last
        ? t("End of the scale")
        : t("Number {value} on the scale", { value: mark.text || "?" }),
  );
  const tip =
    needle != null ? pointAt(scale, needle, radiusOf(scale)) : undefined;
  const move = (index: number, { x, y }: Point) => {
    const to = {
      x: Math.max(0, Math.min(width, x)),
      y: Math.max(0, Math.min(height, y)),
    };
    change(
      index < 0
        ? { ...scale, ...to }
        : {
            ...scale,
            marks: scale.marks.map((mark, at) =>
              at === index ? { ...mark, ...to } : mark,
            ),
          },
    );
  };
  const handle = (index: number, at: Point) => (
    <GaugeHandle
      key={index}
      at={at}
      width={width}
      height={height}
      disabled={disabled}
      label={index < 0 ? t("Center of the needle") : names[index]}
      kind={index < 0 ? "center" : index % last ? "between" : "end"}
      text={index < 0 ? "" : scale.marks[index].text}
      angle={index < 0 ? 0 : angleTo(scale, at)}
      move={(to) => move(index, to)}
    />
  );
  return (
    <>
      <svg
        className="gauge-lines"
        aria-hidden="true"
        viewBox={`0 0 ${width} ${height}`}
      >
        <path d={scalePath(scale)} />
        {tip && (
          <line
            className="gauge-needle"
            x1={scale.x}
            y1={scale.y}
            x2={tip.x}
            y2={tip.y}
          />
        )}
      </svg>
      {/* The ends come last, so that they stay on top of close numbers. */}
      {scale.marks.map((mark, at) => at % last > 0 && handle(at, mark))}
      {handle(-1, scale)}
      {handle(0, scale.marks[0])}
      {handle(last, scale.marks[last])}
    </>
  );
}

function GaugeHandle({
  at,
  width,
  height,
  disabled,
  label,
  kind,
  text,
  angle,
  move,
}: {
  at: Point;
  width: number;
  height: number;
  disabled: boolean;
  label: string;
  kind: "center" | "end" | "between";
  text: string;
  angle: number;
  move: (to: Point) => void;
}) {
  // Where the finger is relative to the point, so that it does not jump.
  const grip = useRef<(Point & { id: number }) | null>(null);
  function pointer(event: PointerEvent<HTMLButtonElement>) {
    const surface = event.currentTarget.parentElement!.getBoundingClientRect();
    return {
      x: ((event.clientX - surface.left) * width) / surface.width,
      y: ((event.clientY - surface.top) * height) / surface.height,
    };
  }
  function press(event: KeyboardEvent) {
    const [x, y] =
      {
        ArrowLeft: [-1, 0],
        ArrowRight: [1, 0],
        ArrowUp: [0, -1],
        ArrowDown: [0, 1],
      }[event.key] ?? [];
    if (x === undefined) return;
    event.preventDefault();
    const step = event.shiftKey ? 10 : 1;
    move({ x: at.x + x * step, y: at.y + y * step });
  }
  const outside = pointAt({ x: 0, y: 0 }, angle, 24);
  return (
    <button
      type="button"
      className={`gauge-handle ${kind}`}
      aria-label={label}
      title={label}
      disabled={disabled}
      style={{
        left: (at.x / width) * 100 + "%",
        top: (at.y / height) * 100 + "%",
      }}
      onKeyDown={press}
      onPointerDown={(event) => {
        if (event.button !== 0 || !event.isPrimary) return;
        const { x, y } = pointer(event);
        grip.current = { id: event.pointerId, x: x - at.x, y: y - at.y };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const start = grip.current;
        if (start?.id !== event.pointerId) return;
        const { x, y } = pointer(event);
        move({ x: x - start.x, y: y - start.y });
      }}
      onLostPointerCapture={() => (grip.current = null)}
    >
      <i aria-hidden="true" />
      {text && (
        <span
          aria-hidden="true"
          style={{
            translate: `calc(-50% + ${outside.x}px) calc(-50% + ${outside.y}px)`,
          }}
        >
          {text}
        </span>
      )}
    </button>
  );
}
