import {
  Fragment,
  useLayoutEffect,
  useRef,
  type CSSProperties,
  type ReactNode,
} from "react";
import { placeLabel, type ChartShape } from "./chartLabel";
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

/** The time and value of the selected bar or point, beside it in the chart. */
export function ChartValue({
  shapes,
  selected,
  time,
  values,
}: {
  shapes: ChartShape[];
  selected: number;
  time: string;
  values: string[];
}) {
  const label = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = label.current!;
    const plot = element.offsetParent!;
    const find = (narrow: boolean) => {
      element.classList.toggle("narrow", narrow);
      return placeLabel(
        { width: element.offsetWidth, height: element.offsetHeight },
        { width: plot.clientWidth, height: plot.clientHeight },
        shapes,
        selected,
      );
    };
    const place = () => {
      // With one value per line, a long label fits beside more bars. That is only
      // worth it if it uncovers a good part of one.
      const narrow = find(true);
      const wide = find(false);
      const best = narrow.cost + 1000 < wide.cost ? narrow : wide;
      element.classList.toggle("narrow", best === narrow);
      element.style.insetInlineStart = `${best.left}px`;
      element.style.top = `${best.top}px`;
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(plot);
    return () => observer.disconnect();
  });
  return (
    <div className="chart-value" ref={label}>
      <b>{time}</b>
      {values.map((value) => (
        <Fragment key={value}>
          <span className="separator"> · </span>
          <span>{value}</span>
        </Fragment>
      ))}
    </div>
  );
}
