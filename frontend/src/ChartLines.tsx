import type { CSSProperties, ReactNode } from "react";
import { locale } from "./i18n";
import { roundSteps } from "./chartScale";

/** The scale of a chart that starts at zero. */
export function chartLines(max: number, unit: string) {
  const format = new Intl.NumberFormat(locale, { maximumSignificantDigits: 3 });
  // A long unit of its own is already shown next to the total.
  const suffix = unit && unit.length <= 6 ? `\u00a0${unit}` : "";
  return roundSteps(max).map((value) => ({
    at: value / max,
    label: format.format(value) + suffix,
  }));
}

/** A chart with labels at the start of its lines. Charts with equal room align. */
export function LabeledPlot({
  lines,
  room = 0,
  className,
  children,
}: {
  lines: ReturnType<typeof chartLines>;
  room?: number;
  className: string;
  children: ReactNode;
}) {
  const length = Math.max(room, ...lines.map(({ label }) => label.length));
  return (
    <div
      className={`plot labeled-plot ${className}`}
      style={{ "--label-length": length } as CSSProperties}
    >
      {children}
    </div>
  );
}

export function ChartLines({
  lines,
}: {
  lines: ReturnType<typeof chartLines>;
}) {
  return (
    <div className="chart-lines" aria-hidden="true">
      {lines.map(({ at, label }) => (
        <span key={label} style={{ bottom: `${at * 100}%` }}>
          <small>{label}</small>
        </span>
      ))}
    </div>
  );
}
