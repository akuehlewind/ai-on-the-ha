import { useCallback, useState, type ReactNode } from "react";
import { BusyStatus } from "./BusyStatus";
import { ChartValue } from "./ChartLines";
import { usageCalendarLocale } from "./OverviewDatePicker";
import type { Period } from "./UsageChart";
import { locale, reading, t } from "./i18n";
import { useLiveData } from "./useLiveData";
import { useTapOutside } from "./useTapOutside";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type Measurements = Schema["Measurements"];
type Measured = Measurements["points"][number];
const plot = { width: 600, height: 100 };

/** Neighbouring points belong together. A line across missing photos would be a guess. */
function connected(points: Measured[], step: number, interval: number) {
  const groups: Measured[][] = [];
  for (const point of points) {
    const group = groups[groups.length - 1];
    const before = group?.[group.length - 1];
    // One photo may fall just outside its step. Two intervals mean a missing photo.
    if (before && point.start - before.start - step < interval * 1.5)
      group.push(point);
    else groups.push([point]);
  }
  return groups;
}

function Course({
  data,
  interval,
  period,
  unit,
  scale,
}: {
  data: Measurements;
  interval: number;
  period: Period;
  unit: string;
  scale?: Schema["MeterScale"] | null;
}) {
  const [active, setActive] = useState<number>();
  const course = useTapOutside<HTMLDivElement>(active !== undefined, () =>
    setActive(undefined),
  );
  const low = Number(data.low);
  const high = Number(data.high);
  // A value that hardly changes must not look like a big jump.
  const span = Math.max(
    high - low,
    scale ? (scale.high - scale.low) / 10 : 0,
    Math.abs(high) / 100,
    1e-6,
  );
  const bottom = (low + high) / 2 - span * 0.6;
  const x = (at: number) =>
    ((at + data.step / 2 - data.start) / (data.end - data.start)) * plot.width;
  const y = (value: number) =>
    plot.height * (1 - (value - bottom) / (span * 1.2));
  const step = (data.step / (data.end - data.start)) * plot.width;
  const number = new Intl.NumberFormat(locale, { maximumSignificantDigits: 4 });
  const time = new Intl.DateTimeFormat(
    period === "day" ? locale : usageCalendarLocale(),
    period === "day"
      ? { hour: "2-digit", minute: "2-digit" }
      : period === "year"
        ? { day: "numeric", month: "short" }
        : {
            day: "2-digit",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
          },
  );
  const axis = new Intl.DateTimeFormat(
    period === "day" ? locale : usageCalendarLocale(),
    period === "day"
      ? { hour: "2-digit", minute: "2-digit" }
      : period === "year"
        ? { month: "short" }
        : { day: "2-digit", month: "2-digit" },
  );
  const division = period === "day" ? 3600 : 86400;
  const withUnit = (value: string) => `${value} ${unit}`.trim();
  const point = active === undefined ? undefined : data.points[active];
  const parts = ({ start, low, high }: Measured) => ({
    time: time.format(start * 1000),
    values: [
      withUnit(
        low === high
          ? number.format(low)
          : `${number.format(low)} – ${number.format(high)}`,
      ),
    ],
  });
  const describe = (point: Measured) => {
    const { time, values } = parts(point);
    return [time, ...values].join(" · ");
  };
  const nearest = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const at = ((event.clientX - box.left) / box.width) * plot.width;
    let best = 0;
    data.points.forEach((candidate, index) => {
      if (
        Math.abs(x(candidate.start) - at) <
        Math.abs(x(data.points[best].start) - at)
      )
        best = index;
    });
    setActive(best);
  };
  const range = t("Lowest {low} · highest {high}", {
    low: withUnit(reading(data.low!)),
    high: withUnit(reading(data.high!)),
  });
  return (
    <div className="plot compact-plot course">
      <div
        ref={course}
        className="course-lines"
        role="slider"
        tabIndex={0}
        aria-label={t("Course of the values")}
        aria-valuemin={0}
        aria-valuemax={data.points.length - 1}
        aria-valuenow={active ?? data.points.length - 1}
        aria-valuetext={point ? describe(point) : range}
        onPointerMove={nearest}
        onPointerDown={nearest}
        onPointerLeave={(event) => {
          if (event.pointerType === "mouse") setActive(undefined);
        }}
        onBlur={() => setActive(undefined)}
        onKeyDown={(event) => {
          const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
          if (!by) return;
          event.preventDefault();
          const from = active ?? data.points.length - 1;
          setActive(Math.max(0, Math.min(data.points.length - 1, from + by)));
        }}
      >
        <svg
          aria-hidden="true"
          viewBox={`0 0 ${plot.width} ${plot.height}`}
          preserveAspectRatio="none"
        >
          {connected(data.points, data.step, interval).map((group) => {
            // A single value still needs a visible length.
            const points =
              group.length > 1
                ? group.map((entry) => ({ ...entry, at: x(entry.start) }))
                : [-2, 2].map((by) => ({
                    ...group[0],
                    at: x(group[0].start) + by,
                  }));
            const line = (key: "low" | "high" | "last") =>
              points.map((entry) => `${entry.at},${y(entry[key])}`);
            return (
              <g key={group[0].start}>
                <polygon
                  points={[...line("high"), ...line("low").reverse()].join(" ")}
                />
                <polyline points={line("last").join(" ")} />
              </g>
            );
          })}
        </svg>
        {point && (
          <i
            aria-hidden="true"
            style={{
              left: (x(point.start) / plot.width) * 100 + "%",
              top: (y(point.last) / plot.height) * 100 + "%",
            }}
          />
        )}
        {active !== undefined && point && (
          <ChartValue
            shapes={data.points.map(({ start, low, high }) => ({
              start: (x(start) - step / 2) / plot.width,
              end: (x(start) + step / 2) / plot.width,
              low: 1 - y(low) / plot.height,
              high: 1 - y(high) / plot.height,
            }))}
            selected={active}
            {...parts(point)}
          />
        )}
      </div>
      <div className="axis">
        {[0, 1, 2, 3].map((part) => (
          <span key={part}>
            {axis.format(
              // Like the bars of a consumption chart, whole hours or days.
              (data.start +
                Math.round(
                  ((data.end - data.start) / division - 1) * (part / 3),
                ) *
                  division +
                // At noon, a change of the clock does not lead to another date.
                (period === "day" ? 0 : 43200)) *
                1000,
            )}
          </span>
        ))}
      </div>
      <div className="chart-range">{range}</div>
    </div>
  );
}

/** Like the consumption chart, but for a value that rises and falls. */
export function MeasurementChart({
  meter,
  query,
  period,
  load,
  heading,
  children,
  readingVersion,
}: {
  meter: Schema["MeterOut"];
  query: string;
  period: Period;
  load: <T>(path: string) => Promise<T>;
  heading: ReactNode;
  children?: ReactNode;
  readingVersion?: number;
  labelRoom?: number;
}) {
  const { data, error } = useLiveData(
    useCallback(
      () => load<Measurements>(`/meters/${meter.id}/measurements?${query}`),
      [load, meter.id, query],
    ),
    [meter.baseline_id, meter.baseline_at, readingVersion].join("/"),
  );
  return (
    <>
      <header>
        {heading}
        <strong className="usage-amount">
          <span>{reading(meter.baseline_value ?? "—")}</span>{" "}
          <small>{meter.unit}</small>
        </strong>
      </header>
      {children}
      {data?.points.length ? (
        <Course
          key={query}
          data={data}
          interval={meter.interval_seconds}
          period={period}
          unit={meter.unit}
          scale={meter.scale}
        />
      ) : (
        <div className="usage-placeholder">
          <div className="placeholder-bars" aria-hidden="true" />
          <p role={error || data ? "status" : undefined}>
            {error ? (
              error.message
            ) : data ? (
              t("No values in this period")
            ) : (
              <BusyStatus label={t("Loading readings…")} />
            )}
          </p>
        </div>
      )}
    </>
  );
}
