import { useEffect, useRef, useState } from "react";
import { RotateCw, Trash2, ZoomIn } from "lucide-react";

import { placeValue } from "./RegionEditor";
import { locale, reading, t } from "./i18n";
import { maxZoom } from "./photoView";
import type { components } from "./generated-api";

type Region = components["schemas"]["Region"];

export function insertedPosition(position: number, from: number, to: number) {
  if (position === from) return to;
  if (from > to && position >= to && position < from) return position + 1;
  if (from < to && position <= to && position > from) return position - 1;
  return position;
}

type DigitKind = "digit" | "segments" | "dial";

export function DigitLayout({
  headerAction,
  review,
  readingValue,
  result,
  regionDigits,
  areas,
  place,
  select,
  move,
  remove,
  clear,
  whole,
  setWhole,
  undo,
  canUndo,
  kind,
  chooseKind,
  disabled,
  selectReadOnly = false,
  canDraw,
}: {
  headerAction?: React.ReactNode;
  review?: React.ReactNode;
  result?: React.ReactNode;
  readingValue?: string | null;
  regionDigits?: components["schemas"]["BrightnessRegionOut"][];
  areas: Region[];
  place: number | null;
  select: (position: number | null) => void;
  move: (from: number, to: number) => void;
  remove: (position: number) => void;
  clear: (position: number) => void;
  whole: number;
  setWhole: (count: number) => void;
  undo: () => void;
  canUndo: boolean;
  kind: DigitKind | null;
  chooseKind: (kind: DigitKind) => void;
  disabled: boolean;
  selectReadOnly?: boolean;
  canDraw: boolean;
}) {
  const [integer, decimals = ""] = readingValue?.split(".") ?? [];
  function digitAt(position: number) {
    const area = areas.find((entry) => entry.decimal_place === position);
    const detected = regionDigits?.find(
      (region) => region.id === area?.id,
    )?.digit;
    if (detected != null) return String(detected);
    if (!integer) return "–";
    return position >= 0
      ? (integer.at(-position - 1) ?? "0")
      : (decimals[-position - 1] ?? "–");
  }
  const [fraction, setFraction] = useState(2);
  const [drag, setDrag] = useState<number | null>(null);
  const [insertion, setInsertion] = useState<number | null>(null);
  const gesture = useRef<{
    id: number;
    x: number;
    from: number;
    centers: number[];
    moved: boolean;
  } | null>(null);
  const strip = useRef<HTMLDivElement>(null);
  const previousSize = useRef<{ whole: number; fraction: number } | null>(null);
  const suppressClick = useRef(false);
  const first = Math.max(
    whole - 1,
    place ?? 0,
    ...areas.map((a) => a.decimal_place),
  );
  const last = Math.min(
    -fraction,
    place ?? 0,
    ...areas.map((a) => a.decimal_place),
  );
  const positions = Array.from(
    { length: first - last + 1 },
    (_, i) => first - i,
  );
  const current = areas.find((a) => a.decimal_place === place);
  function finish(commit: boolean) {
    const g = gesture.current;
    if (g?.moved) {
      suppressClick.current = true;
      if (commit && insertion !== null && insertion !== g.from) {
        move(g.from, insertion);
        focusPosition(insertion);
      }
      window.setTimeout(() => {
        suppressClick.current = false;
      }, 0);
    }
    strip.current
      ?.querySelectorAll<HTMLButtonElement>(".digit-cell button")
      .forEach((button) => {
        button.style.transform = "";
        button.classList.remove("dragging");
      });
    gesture.current = null;
    setDrag(null);
    setInsertion(null);
  }
  function focusPosition(position: number) {
    requestAnimationFrame(() =>
      strip.current
        ?.querySelector<HTMLButtonElement>('[data-position="' + position + '"]')
        ?.focus({ preventScroll: true }),
    );
  }
  function add(left: boolean) {
    if (left && first < 9) {
      setWhole(first + 2);
      select(first + 1);
    }
    if (!left && last > -6) {
      setFraction(-last + 1);
      select(last - 1);
    }
  }
  return (
    <section className="digit-layout">
      <div className="digit-layout-header">
        <h2>{t("Meter digits")}</h2>
        {headerAction}
      </div>
      <div
        className="digit-strip"
        dir="ltr"
        style={{ "--slots": positions.length } as React.CSSProperties}
        role="group"
        aria-label={t("Digit positions")}
        aria-describedby="digit-instructions"
      >
        <button
          type="button"
          className="digit-add"
          aria-label={t("Add whole digit")}
          disabled={disabled || first >= 9}
          onClick={() => add(true)}
        >
          +
        </button>
        <div
          ref={strip}
          className={"digit-track" + (drag !== null ? " sorting" : "")}
          onPointerMove={(event) => {
            const g = gesture.current;
            if (!g || g.id !== event.pointerId) return;
            const dx = event.clientX - g.x;
            if (!g.moved && Math.abs(dx) < 5) return;
            g.moved = true;
            const index = first - g.from;
            const x = Math.max(
              g.centers[0],
              Math.min(g.centers.at(-1)!, g.centers[index] + dx),
            );
            const to = g.centers.reduce(
              (best, c, i) =>
                Math.abs(x - c) < Math.abs(x - g.centers[best]) ? i : best,
              0,
            );
            setDrag(g.from);
            setInsertion(first - to);
            const buttons =
              strip.current?.querySelectorAll<HTMLButtonElement>(
                ".digit-cell button",
              );
            buttons?.forEach((button, i) => {
              const slot =
                i > index && i <= to ? i - 1 : i < index && i >= to ? i + 1 : i;
              button.classList.toggle("dragging", i === index);
              button.style.transform =
                "translateX(" +
                ((i === index ? x : g.centers[slot]) - g.centers[i]) +
                "px)";
            });
          }}
          onPointerUp={() => finish(true)}
          onPointerCancel={() => finish(false)}
          onLostPointerCapture={() => finish(false)}
        >
          {positions.map((position) => {
            const area = areas.find((a) => a.decimal_place === position);

            return (
              <div
                key={position}
                className={
                  "digit-cell" +
                  (drag !== null && insertion === position && drag !== insertion
                    ? " insertion"
                    : "")
                }
              >
                {position === -1 && (
                  <span className="digit-comma" aria-hidden="true">
                    {reading(".")}
                  </span>
                )}
                <button
                  type="button"
                  data-position={position}
                  className={area ? "assigned" : ""}
                  aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight"
                  aria-label={t("Position {value}", {
                    value: placeValue(position),
                  })}
                  aria-pressed={place === position}
                  title={area?.label}
                  disabled={disabled && !(selectReadOnly && area)}
                  onClick={() => {
                    if (!suppressClick.current)
                      select(!disabled && place === position ? null : position);
                  }}
                  onPointerDown={(event) => {
                    if (
                      event.currentTarget.matches(":disabled") ||
                      disabled ||
                      event.button !== 0 ||
                      !event.isPrimary
                    )
                      return;
                    const buttons = Array.from(
                      strip.current!.querySelectorAll<HTMLButtonElement>(
                        ".digit-cell button",
                      ),
                    );
                    const centers = buttons.map((b) => {
                      const r = b.getBoundingClientRect();
                      return r.left + r.width / 2;
                    });
                    gesture.current = {
                      id: event.pointerId,
                      x: event.clientX,
                      from: position,
                      centers,
                      moved: false,
                    };
                    event.currentTarget.setPointerCapture(event.pointerId);
                  }}
                  onKeyDown={(event) => {
                    if (
                      disabled ||
                      !event.altKey ||
                      !["ArrowLeft", "ArrowRight"].includes(event.key)
                    )
                      return;
                    event.preventDefault();
                    const to = Math.max(
                      last,
                      Math.min(
                        first,
                        position + (event.key === "ArrowLeft" ? 1 : -1),
                      ),
                    );
                    if (to !== position) {
                      move(position, to);
                      focusPosition(to);
                    }
                  }}
                >
                  {reading(digitAt(position))}
                </button>
              </div>
            );
          })}
        </div>
        <button
          type="button"
          className="digit-add"
          aria-label={t("Add decimal digit")}
          disabled={disabled || last <= -6}
          onClick={() => add(false)}
        >
          +
        </button>
      </div>
      {review}
      {canDraw &&
        !disabled &&
        place === null &&
        positions.some(
          (p) =>
            p >= Math.min(0, ...areas.map((a) => a.decimal_place)) &&
            !areas.some((a) => a.decimal_place === p),
        ) && (
          <p className="digit-hint" role="status">
            {t("Choose a free meter digit.")}
          </p>
        )}
      {place !== null && !disabled && (
        <>
          <fieldset className="digit-kinds">
            <legend>{t("Type")}</legend>
            {(["digit", "segments", "dial"] as const).map((value, i) => (
              <button
                type="button"
                key={value}
                aria-label={
                  [
                    t("Number on a wheel"),
                    t("Digital display digit"),
                    t("Red pointer dial"),
                  ][i]
                }
                aria-pressed={kind === value}
                onClick={() => chooseKind(value)}
              >
                <svg
                  viewBox="0 0 36 36"
                  width="2.25rem"
                  height="2.25rem"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  {value === "digit" ? (
                    <>
                      <rect x="7" y="3" width="22" height="30" rx="5" />
                      <path d="M7 9h22M7 27h22M15 14h6l-4 8" />
                    </>
                  ) : value === "segments" ? (
                    <>
                      <rect x="3" y="7" width="30" height="22" rx="4" />
                      <path d="M10 12h5m1 1v4m0 2v4m-6 1h5m-6-5v4m0-10v4m1 1h5m6-6h5m1 1v4m0 2v4m-6 1h5m-6-5v4m0-10v4m1 1h5" />
                    </>
                  ) : (
                    <>
                      <circle cx="18" cy="18" r="14" />
                      <circle cx="18" cy="18" r="2" />
                      <path d="m19.5 16.5 6-6M18 5v3M5 18h3m20 0h3M18 28v3M9 9l2 2m-2 16 2-2m16 2-2-2" />
                    </>
                  )}
                </svg>
                {[t("Roller"), t("Digital"), t("Dial")][i]}
              </button>
            ))}
          </fieldset>
          {!current && (
            <p role="status">
              {kind
                ? t("Draw the frame on the photo.")
                : t("Choose a type for the selected digit.")}
            </p>
          )}
          {result}
          <div className="digit-edit">
            {current && (
              <button
                className="text-button"
                type="button"
                onClick={() => clear(place)}
              >
                {t("Clear marking")}
              </button>
            )}
            {(place < 0 || first > 0) && (
              <button
                className="remove-digit"
                type="button"
                onClick={() => {
                  previousSize.current = { whole, fraction };
                  if (place >= 0) setWhole(Math.max(1, first));
                  else setFraction(Math.max(0, -last - 1));
                  remove(place);
                }}
              >
                <Trash2 size="1rem" aria-hidden="true" /> {t("Remove digit")}
              </button>
            )}
          </div>
        </>
      )}
      {canUndo && !disabled && (
        <button
          className="text-button"
          type="button"
          onClick={() => {
            if (previousSize.current) {
              setWhole(previousSize.current.whole);
              setFraction(previousSize.current.fraction);
            }
            undo();
          }}
        >
          {t("Undo removal")}
        </button>
      )}
      <small id="digit-instructions" className="sr-only">
        {t("Drag a digit to insert it, or use Alt and the arrow keys.")}
      </small>
    </section>
  );
}

export function RotatePhoto({
  disabled,
  angle,
  change,
}: {
  disabled: boolean;
  angle: number;
  change: (angle: number) => boolean;
}) {
  return (
    <button
      type="button"
      className="mirror-toggle"
      disabled={disabled}
      aria-label={t("Rotate photo 90° clockwise")}
      title={t("Rotate photo 90° clockwise")}
      onClick={() => change(((angle + 90 + 540) % 360) - 180)}
    >
      <RotateCw size="1.3125rem" aria-hidden="true" />
    </button>
  );
}

export function PhotoOrientation({
  angle,
  change,
  preview,
  disabled,
}: {
  angle: number;
  disabled: boolean;
  change: (angle: number) => boolean;
  preview: (angle: number) => void;
}) {
  const fine = ((((angle + 45) % 90) + 90) % 90) - 45;
  const [pending, setPending] = useState(fine);
  const base = angle - fine;
  function adjust(next: number) {
    setPending(next);
    preview(next - fine);
  }
  function commit() {
    if (pending === fine) return;
    if (!change(base + pending)) setPending(fine);
    preview(0);
  }
  useEffect(() => () => preview(0), [preview]);
  return (
    <div className="photo-orientation">
      <label>
        <RotateCw size="1rem" aria-hidden="true" />
        <input
          aria-label={t("Fine rotation")}
          disabled={disabled}
          style={
            {
              "--start": Math.min(50, 50 + (pending * 50) / 45) + "%",
              "--end": Math.max(50, 50 + (pending * 50) / 45) + "%",
            } as React.CSSProperties
          }
          type="range"
          min={-45}
          max={45}
          value={pending}
          onChange={(e) => adjust(Number(e.target.value))}
          onPointerUp={commit}
          onKeyUp={commit}
          onBlur={commit}
        />
        <output>{base + pending}°</output>
      </label>
    </div>
  );
}

/** Only changes how large the photo is shown. */
export function PhotoZoom({
  zoom,
  change,
  disabled,
}: {
  zoom: number;
  disabled: boolean;
  change: (zoom: number) => void;
}) {
  const share = ((zoom - 1) / (maxZoom - 1)) * 100 + "%";
  return (
    <div className="photo-orientation photo-zoom">
      <label>
        <ZoomIn size="1rem" aria-hidden="true" />
        <input
          aria-label={t("Zoom")}
          disabled={disabled}
          style={{ "--start": "0%", "--end": share } as React.CSSProperties}
          type="range"
          min={1}
          max={maxZoom}
          step={0.1}
          value={zoom}
          onChange={(e) => change(Number(e.target.value))}
        />
        <output>
          {zoom.toLocaleString(locale, {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
          })}
          ×
        </output>
      </label>
    </div>
  );
}
