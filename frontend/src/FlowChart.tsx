import { useCallback, useState } from "react";
import { BusyStatus } from "./BusyStatus";
import { ChartLines, ChartValue, LabeledPlot, chartLines } from "./ChartLines";
import { locale, reading, t } from "./i18n";
import { useLiveData } from "./useLiveData";
import { useTapOutside } from "./useTapOutside";
import type { components } from "./generated-api";

type Schema = components["schemas"];
type FlowCourse = Schema["FlowCourse"];
type Point = FlowCourse["points"][number];
const plot = { width: 600, height: 100 };

/** Room for a label such as "15 L/min", so that the consumption above aligns. */
export const flowLabelRoom = 8;

export const showsFlow = (quantity: string) =>
  quantity === "water" || quantity === "gas";

function Course({ data }: { data: FlowCourse }) {
  const [active, setActive] = useState<number>();
  const course = useTapOutside<HTMLDivElement>(active !== undefined, () =>
    setActive(undefined),
  );
  const highest = Number(data.highest);
  const lines = chartLines(highest, data.unit);
  const share = (at: number) => (at - data.start) / (data.end - data.start);
  const y = (value: string) =>
    plot.height * (1 - (highest ? Number(value) / highest : 0));
  const time = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
  });
  const clock = (at: number) => time.format(at * 1000);
  // A line across an unknown time would be a guess.
  const groups: Point[][] = [];
  for (const point of data.points) {
    const group = groups[groups.length - 1];
    if (group && group[group.length - 1].end === point.start) group.push(point);
    else groups.push([point]);
  }
  const point = active === undefined ? undefined : data.points[active];
  const parts = ({ start, end, value }: Point) => ({
    time: `${clock(start)} – ${clock(end)}`,
    values: [`${reading(value)} ${data.unit}`],
  });
  const describe = (point: Point) => {
    const { time, values } = parts(point);
    return [time, ...values].join(" · ");
  };
  const nearest = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const rtl = getComputedStyle(event.currentTarget).direction === "rtl";
    const offset = rtl ? box.right - event.clientX : event.clientX - box.left;
    const at = data.start + (offset / box.width) * (data.end - data.start);
    const distance = ({ start, end }: Point) =>
      Math.max(start - at, at - end, 0);
    let best = 0;
    data.points.forEach((candidate, index) => {
      if (distance(candidate) < distance(data.points[best])) best = index;
    });
    setActive(best);
  };
  const peak = `${reading(data.highest!)} ${data.unit}`;
  const summary = t("Highest value {value} at {time}", {
    value: peak,
    time: clock(data.highest_at!),
  });
  const [beforePeak, afterPeak] = summary.split(peak);
  return (
    <>
      <header>
        <h3>{t("Flow")}</h3>
        <span className="flow-highest">
          {beforePeak}
          <b>{peak}</b>
          {afterPeak}
        </span>
      </header>
      <LabeledPlot
        lines={lines}
        room={flowLabelRoom}
        className="compact-plot course"
      >
        <div
          ref={course}
          className="course-lines"
          role="slider"
          tabIndex={0}
          aria-label={t("Flow")}
          aria-valuemin={0}
          aria-valuemax={data.points.length - 1}
          aria-valuenow={active ?? data.points.length - 1}
          aria-valuetext={point ? describe(point) : summary}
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
          <ChartLines lines={lines} />
          <svg
            aria-hidden="true"
            viewBox={`0 0 ${plot.width} ${plot.height}`}
            preserveAspectRatio="none"
          >
            {groups.map((group) => {
              // Each value is an average, so it holds for its whole time.
              const steps = group.flatMap(({ start, end, value }) =>
                [start, end].map(
                  (at) => `${share(at) * plot.width},${y(value)}`,
                ),
              );
              const edge = (at: number) =>
                `${share(at) * plot.width},${plot.height}`;
              return (
                <g key={group[0].start}>
                  <polygon
                    points={[
                      edge(group[0].start),
                      ...steps,
                      edge(group[group.length - 1].end),
                    ].join(" ")}
                  />
                  <polyline points={steps.join(" ")} />
                </g>
              );
            })}
          </svg>
          {point && (
            <i
              aria-hidden="true"
              style={{
                insetInlineStart: `${share((point.start + point.end) / 2) * 100}%`,
                top: `${y(point.value)}%`,
              }}
            />
          )}
          {active !== undefined && point && (
            <ChartValue
              shapes={data.points.map(({ start, end, value }) => ({
                start: share(start),
                end: share(end),
                low: 0,
                high: 1 - y(value) / plot.height,
              }))}
              selected={active}
              {...parts(point)}
            />
          )}
        </div>
        <div className="axis">
          {[0, 1, 2, 3].map((part) => (
            <span key={part}>
              {clock(
                // The same hours as below the consumption.
                data.start +
                  Math.round(
                    ((data.end - data.start) / 3600 - 1) * (part / 3),
                  ) *
                    3600,
              )}
            </span>
          ))}
        </div>
      </LabeledPlot>
    </>
  );
}

/** How fast water or gas flowed during a day. */
export function FlowChart({
  meter,
  query,
  load,
  readingVersion,
}: {
  meter: Schema["MeterOut"];
  query: string;
  load: <T>(path: string) => Promise<T>;
  readingVersion?: number;
}) {
  const { data, error } = useLiveData(
    useCallback(
      () => load<FlowCourse>(`/meters/${meter.id}/flow?${query}`),
      [load, meter.id, query],
    ),
    [meter.baseline_id, meter.baseline_at, readingVersion].join("/"),
  );
  // With too few decimal places there is no flow. Otherwise the chart keeps its place.
  if (!meter.measures_flow && !data?.points.length) return null;
  return (
    <section className="flow-chart" aria-label={t("Flow")}>
      {data?.points.length ? (
        <Course key={query} data={data} />
      ) : (
        <>
          <header>
            <h3>{t("Flow")}</h3>
          </header>
          <div className="usage-placeholder">
            <div className="placeholder-bars" aria-hidden="true" />
            <p role={error || data ? "status" : undefined}>
              {error ? (
                error.message
              ) : data ? (
                t("No flow data")
              ) : (
                <BusyStatus label={t("Loading readings…")} />
              )}
            </p>
          </div>
        </>
      )}
    </section>
  );
}
