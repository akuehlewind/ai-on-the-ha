import { useRef, useState, type PointerEvent } from "react";
import type { components } from "./generated-api";
import { locale, reading, t } from "./i18n";

type Region = components["schemas"]["Region"];
export function squareRegion(
  region: Region,
  width: number,
  height: number,
): Region {
  if (region.kind !== "dial") return region;
  const cx = region.x + region.width / 2;
  const cy = region.y + region.height / 2;
  const side = Math.max(
    1,
    Math.floor(
      Math.min(
        region.width,
        region.height,
        2 * cx,
        2 * cy,
        2 * (width - cx),
        2 * (height - cy),
      ),
    ),
  );
  return {
    ...region,
    x: Math.max(0, Math.min(width - side, Math.round(cx - side / 2))),
    y: Math.max(0, Math.min(height - side, Math.round(cy - side / 2))),
    width: side,
    height: side,
  };
}
type Gesture = {
  id: number;
  x: number;
  y: number;
  original: Region;
  mode: "move" | "resize" | "zero";
};

export function RegionFrame({
  region,
  unit,
  width,
  height,
  dx = 0,
  dy = 0,
  current,
  readOnly = false,
  overview = false,
  result,
  disabled,
  edit,
  change,
}: {
  region: Region;
  unit: string;
  width: number;
  height: number;
  dx?: number;
  dy?: number;
  current: boolean;
  readOnly?: boolean;
  overview?: boolean;
  result?: number | "pending" | "unclear";
  disabled: boolean;
  edit: () => void;
  change: (region: Region) => void;
}) {
  const gesture = useRef<Gesture | null>(null);
  const moved = useRef(false);
  const press = useRef<{ id: number; x: number; y: number } | null>(null);
  const [draft, setDraft] = useState<Region | null>(null);
  const r = draft ?? region;
  function point(e: PointerEvent<HTMLButtonElement>) {
    const rect = e.currentTarget.parentElement!.getBoundingClientRect();
    return {
      x: ((e.clientX - rect.left) * width) / rect.width,
      y: ((e.clientY - rect.top) * height) / rect.height,
    };
  }
  function update(e: PointerEvent<HTMLButtonElement>) {
    const g = gesture.current;
    if (!g || g.id !== e.pointerId) return null;
    const p = point(e),
      a = g.original;
    const x = Math.round(p.x - g.x),
      y = Math.round(p.y - g.y);
    if (
      !moved.current &&
      Math.hypot(
        e.clientX -
          ((g.x *
            e.currentTarget.parentElement!.getBoundingClientRect().width) /
            width +
            e.currentTarget.parentElement!.getBoundingClientRect().left),
        e.clientY -
          ((g.y *
            e.currentTarget.parentElement!.getBoundingClientRect().height) /
            height +
            e.currentTarget.parentElement!.getBoundingClientRect().top),
      ) < 4
    )
      return null;
    moved.current = true;
    if (g.mode === "zero") {
      const angle = Math.round(
        (Math.atan2(p.x - (a.x + a.width / 2), -(p.y - (a.y + a.height / 2))) *
          180) /
          Math.PI,
      );
      return { ...a, zero_degrees: (angle + 360) % 360 };
    }
    if (g.mode === "resize") {
      if (a.kind === "dial") {
        const side = Math.max(
          3,
          Math.min(
            width - a.x,
            height - a.y,
            a.width +
              (Math.sin(((a.zero_degrees ?? 0) * Math.PI) / 180) > 0.75
                ? y
                : x),
          ),
        );
        return { ...a, width: side, height: side };
      }
      return {
        ...a,
        width: Math.max(3, Math.min(width - a.x, a.width + x)),
        height: Math.max(3, Math.min(height - a.y, a.height + y)),
      };
    }
    return {
      ...a,
      x: Math.max(0, Math.min(width - a.width, a.x + x)),
      y: Math.max(0, Math.min(height - a.height, a.y + y)),
    };
  }
  function end(e: PointerEvent<HTMLButtonElement>, commit: boolean) {
    if (!gesture.current || gesture.current.id !== e.pointerId) return;
    const next = commit ? update(e) : null;
    gesture.current = null;
    setDraft(null);
    if (next && moved.current) change(next);
    if (!commit) moved.current = false;
  }
  function trackSelection(e: PointerEvent<HTMLButtonElement>) {
    const start = press.current;
    if (
      start?.id === e.pointerId &&
      Math.hypot(e.clientX - start.x, e.clientY - start.y) >= 4
    ) {
      moved.current = true;
    }
  }
  function endSelection(e: PointerEvent<HTMLButtonElement>, commit: boolean) {
    if (press.current?.id !== e.pointerId) return;
    if (commit) trackSelection(e);
    else moved.current = true;
    press.current = null;
  }
  const angle = ((r.zero_degrees ?? 0) * Math.PI) / 180;
  return (
    <button
      type="button"
      className={
        "roi-box" +
        (current ? " current" : "") +
        (readOnly ? " readonly" : "") +
        (overview ? " overview-region" : "") +
        (result !== undefined ? " result-region" : "") +
        (result === "unclear" ? " unclear" : "") +
        (result !== undefined && r.y + dy < height * 0.1
          ? " value-below"
          : "") +
        (r.kind === "anchor" ? " landmark" : "") +
        (r.kind === "dial" ? " dial-frame" : "")
      }
      disabled={disabled}
      style={{
        left: `${((r.x + dx) / width) * 100}%`,
        top: `${((r.y + dy) / height) * 100}%`,
        width: `${(r.width / width) * 100}%`,
        height: `${(r.height / height) * 100}%`,
      }}
      aria-label={
        t("{value}, x {a}, y {b}, width {c}, height {d}", {
          value: r.label,
          a: r.x + dx,
          b: r.y + dy,
          c: r.width,
          d: r.height,
        }) +
        (result === undefined
          ? ""
          : " · " +
            (result === "pending"
              ? t("Recognizing…")
              : result === "unclear"
                ? t("Unclear · adjust the frame")
                : t("Detected · {value}", { value: result })))
      }
      onPointerDown={(e) => {
        if (e.button !== 0 || !e.isPrimary || disabled) return;
        moved.current = false;
        if (readOnly) {
          press.current = { id: e.pointerId, x: e.clientX, y: e.clientY };
          e.currentTarget.setPointerCapture(e.pointerId);
          return;
        }
        const p = point(e);
        const mode = (e.target as HTMLElement).dataset.handle;
        gesture.current = {
          id: e.pointerId,
          ...p,
          original: region,
          mode: mode === "resize" || mode === "zero" ? mode : "move",
        };
        moved.current = false;
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        if (readOnly) {
          trackSelection(e);
          return;
        }
        const next = update(e);
        if (next) setDraft(next);
      }}
      onPointerUp={(e) => (readOnly ? endSelection(e, true) : end(e, true))}
      onPointerCancel={(e) =>
        readOnly ? endSelection(e, false) : end(e, false)
      }
      onLostPointerCapture={(e) =>
        readOnly ? endSelection(e, false) : end(e, false)
      }
      onClick={(e) => {
        if (!moved.current || e.detail === 0) edit();
        moved.current = false;
      }}
    >
      {result !== undefined && result !== "pending" && (
        <strong className="roi-value" aria-hidden="true">
          {result === "unclear" ? "?" : reading(String(result))}
        </strong>
      )}
      <span className="roi-label">
        {r.kind === "anchor"
          ? r.label
          : (10 ** r.decimal_place).toLocaleString(locale, {
              maximumFractionDigits: 6,
            }) +
            " " +
            unit}
      </span>
      {!readOnly && (
        <i
          className={
            r.kind === "dial" && Math.sin(angle) > 0.75
              ? "roi-resize below"
              : "roi-resize"
          }
          data-handle="resize"
          aria-hidden="true"
        />
      )}
      {!readOnly && r.kind === "dial" && (
        <i
          className="roi-zero"
          data-handle="zero"
          aria-hidden="true"
          style={{
            left: `${50 + Math.sin(angle) * 50}%`,
            top: `${50 - Math.cos(angle) * 50}%`,
          }}
        >
          0
        </i>
      )}
    </button>
  );
}
