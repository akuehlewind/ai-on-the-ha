import { useEffect, useState } from "react";
import { Minus, Plus } from "lucide-react";
import { t, reading } from "./i18n";
import type { components } from "./generated-api";
type Region = components["schemas"]["Region"];
export function placeValue(place: number) {
  return reading(
    place < 0 ? "0." + "0".repeat(-place - 1) + "1" : "1" + "0".repeat(place),
  );
}
export function RegionEditor({
  draft,
  profile,
  change,
  apply,
  cancel,
  remove,
  width,
  height,
  unit,
}: {
  draft: Region;
  profile: Region[];
  change: (r: Region) => void;
  apply: () => void;
  cancel: () => void;
  remove?: () => void;
  width: number;
  height: number;
  unit: string;
}) {
  useEffect(() => {
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") cancel();
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [cancel]);
  const others = profile.filter((r) => r.id !== draft.id);
  const used = others.filter((r) => r.kind !== "anchor");
  const [expanded, expand] = useState(false);
  const wide = expanded || draft.decimal_place > 4 || draft.decimal_place < -3;
  const positions = Array.from({ length: 16 }, (_, i) => 9 - i).filter(
    (p) => wide || (p <= 4 && p >= -3),
  );
  const occupied = (p: number) => used.find((r) => r.decimal_place === p);
  const anchor = draft.kind === "anchor";
  const control = (
    key: "x" | "y" | "width" | "height",
    label: string,
    min: number,
    max: number,
  ) => {
    const value = draft[key];
    function update(n: number) {
      change({ ...draft, [key]: Math.min(max, Math.max(min, Math.round(n))) });
    }
    return (
      <div className="nudge">
        <label htmlFor={"edit-" + key}>{label}</label>
        <div>
          <button
            type="button"
            disabled={value <= min}
            aria-label={t("Decrease {field}", { field: label })}
            onClick={() => update(value - 1)}
          >
            <Minus size="0.875rem" />
          </button>
          <input
            id={"edit-" + key}
            name={key}
            type="number"
            min={min}
            max={max}
            required
            value={value}
            onChange={(e) => update(Number(e.target.value))}
          />
          <button
            type="button"
            disabled={value >= max}
            aria-label={t("Increase {field}", { field: label })}
            onClick={() => update(value + 1)}
          >
            <Plus size="0.875rem" />
          </button>
        </div>
      </div>
    );
  };
  return (
    <form
      className="panel area-tools form-stack"
      onSubmit={(e) => {
        e.preventDefault();
        apply();
      }}
    >
      <h2>{t("Adjust the frame")}</h2>
      <label>
        {t("Label")}
        <input
          value={draft.label}
          maxLength={120}
          required
          onChange={(e) => change({ ...draft, label: e.target.value })}
        />
      </label>
      <label>
        {t("What is inside the frame?")}
        <select
          value={draft.kind}
          onChange={(e) =>
            change({ ...draft, kind: e.target.value as Region["kind"] })
          }
        >
          <option value="digit">{t("Number on a wheel")}</option>
          <option value="segments">{t("Digital display digit")}</option>
          <option value="dial">{t("Red pointer dial")}</option>
          <option
            value="anchor"
            disabled={others.filter((r) => r.kind === "anchor").length >= 2}
          >
            {t("Fixed landmark")}
          </option>
        </select>
      </label>
      {!anchor && (
        <div className="place-picker">
          <b>{t("Where is this digit?")}</b>
          <p>
            {t("Choose its position in this example. The bold digit is yours.")}
          </p>
          <div dir="ltr" className={"place-strip" + (wide ? " wide" : "")}>
            {positions.map((p) => (
              <span key={p}>
                {p === -1 && <b>{reading(".")}</b>}
                <button
                  type="button"
                  aria-label={placeValue(p) + " " + unit}
                  title={occupied(p)?.label ?? placeValue(p) + " " + unit}
                  disabled={!!occupied(p)}
                  aria-pressed={draft.decimal_place === p}
                  onClick={() => change({ ...draft, decimal_place: p })}
                >
                  {reading(p === draft.decimal_place ? "1" : "0")}
                </button>
              </span>
            ))}
          </div>
          {!wide && (
            <button
              type="button"
              className="text-button"
              onClick={() => expand(true)}
            >
              {t("More positions")}
            </button>
          )}{" "}
          <small>
            {t("One step here equals {value}", {
              value: placeValue(draft.decimal_place) + " " + unit,
            })}
          </small>
          {!!occupied(draft.decimal_place) && (
            <p role="alert">
              {t("That position is taken. Choose a free digit.")}
            </p>
          )}
        </div>
      )}
      {draft.kind === "dial" && (
        <>
          <label>
            {t("Zero angle (° clockwise from 12)")}
            <input
              type="number"
              min="0"
              max="359"
              value={draft.zero_degrees ?? 0}
              onChange={(e) =>
                change({ ...draft, zero_degrees: Number(e.target.value) })
              }
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={draft.clockwise ?? true}
              onChange={(e) =>
                change({ ...draft, clockwise: e.target.checked })
              }
            />
            {t("Values increase clockwise")}
          </label>
        </>
      )}
      <div className="nudges">
        {control("x", t("Left edge"), 0, width - draft.width)}
        {control("y", t("Top edge"), 0, height - draft.height)}
        {control("width", t("Width"), 1, width - draft.x)}
        {control("height", t("Height"), 1, height - draft.y)}
      </div>
      <div className="panel-actions">
        {remove && (
          <button type="button" className="text-button" onClick={remove}>
            {t("Remove {value}", { value: draft.label })}
          </button>
        )}
        <button type="button" className="button secondary" onClick={cancel}>
          {t("Cancel")}
        </button>
        <button
          type="submit"
          className="button primary"
          disabled={
            !draft.label.trim() || (!anchor && !!occupied(draft.decimal_place))
          }
        >
          {t("Use frame")}
        </button>
      </div>
    </form>
  );
}
