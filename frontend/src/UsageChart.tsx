import { useCallback, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { BusyStatus } from "./BusyStatus";
import { OverviewDatePicker, usageCalendarLocale } from "./OverviewDatePicker";
import { ChartLines, ChartValue, LabeledPlot, chartLines } from "./ChartLines";
import { liters, locale, reading, t } from "./i18n";
import { useLiveData } from "./useLiveData";
import { usePhoneLayout } from "./usePhoneLayout";
import { useTapOutside } from "./useTapOutside";
import type { components } from "./generated-api";

type Meter = components["schemas"]["MeterOut"];
type Usage = components["schemas"]["Usage"];
export type LoadUsage = (path: string) => Promise<Usage>;

const periods = ["day", "week", "month", "year"] as const;
export type Period = (typeof periods)[number];

function shift(anchor: Date, period: Period, by: number) {
  const year = anchor.getFullYear();
  const month = anchor.getMonth();
  const day = anchor.getDate();
  if (period === "year") return new Date(year + by, 0, 1);
  if (period === "month") return new Date(year, month + by, 1);
  const weekDay = (anchor.getDay() + 6) % 7;
  return new Date(
    year,
    month,
    period === "week" ? day - weekDay + by * 7 : day + by,
  );
}

function periodLabel(anchor: Date, period: Period, compact = false) {
  const start = shift(anchor, period, 0);
  if (period === "week") {
    const end = new Date(
      start.getFullYear(),
      start.getMonth(),
      start.getDate() + 6,
    );
    // Only the current year is clear without naming it.
    if (compact && end.getFullYear() === new Date().getFullYear())
      return [start, end]
        .map((day) =>
          day.toLocaleDateString(usageCalendarLocale(), {
            day: "numeric",
            month: "numeric",
          }),
        )
        .join(" – ");
    return new Intl.DateTimeFormat(usageCalendarLocale(), {
      dateStyle: "medium",
    }).formatRange(start, end);
  }
  return start.toLocaleDateString(
    usageCalendarLocale(),
    period === "year"
      ? { year: "numeric" }
      : period === "month"
        ? { month: compact ? "short" : "long", year: "numeric" }
        : { dateStyle: "medium" },
  );
}

export function useUsagePeriod() {
  const [period, setPeriod] = useState<Period>("day");
  const [anchor, setAnchor] = useState(() => new Date());
  const start = shift(anchor, period, 0);
  const date = [start.getFullYear(), start.getMonth() + 1, start.getDate()]
    .map((value) => String(value).padStart(2, "0"))
    .join("-");
  const query = new URLSearchParams({
    period,
    on: date,
    zone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  }).toString();
  return { period, setPeriod, anchor, setAnchor, query };
}

export function UsagePeriodControls({
  period,
  setPeriod,
  anchor,
  setAnchor,
}: ReturnType<typeof useUsagePeriod>) {
  const phone = usePhoneLayout();
  const labels = {
    day: t("Day"),
    week: t("Week"),
    month: t("Month"),
    year: t("Year"),
  };

  return (
    <div className="overview-toolbar">
      <div
        className="periods overview-periods"
        role="group"
        aria-label={t("Period")}
      >
        {periods.map((value) => (
          <button
            key={value}
            aria-pressed={period === value}
            onClick={() => setPeriod(value)}
          >
            {labels[value]}
          </button>
        ))}
      </div>
      <div
        className="overview-period-nav"
        role="group"
        aria-label={t("Browse consumption periods")}
      >
        <button
          className="icon-btn"
          type="button"
          aria-label={t("Previous period")}
          onClick={() => setAnchor(shift(anchor, period, -1))}
        >
          <ChevronLeft size="1.0625rem" aria-hidden="true" />
        </button>
        <OverviewDatePicker
          date={anchor}
          label={periodLabel(anchor, period)}
          shownLabel={periodLabel(anchor, period, phone)}
          select={setAnchor}
          period={period}
        />
        <button
          className="icon-btn"
          type="button"
          aria-label={t("Next period")}
          disabled={shift(anchor, period, 1) > new Date()}
          onClick={() => setAnchor(shift(anchor, period, 1))}
        >
          <ChevronRight size="1.0625rem" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

function Bars({
  data,
  period,
  unit,
  showLiters,
  labelRoom,
}: {
  data: Usage;
  period: Period;
  unit: string;
  showLiters: boolean;
  labelRoom?: number;
}) {
  const [hovered, setHovered] = useState<number>();
  const [focused, setFocused] = useState<number>();
  const active = hovered ?? focused;
  const bars = useTapOutside<HTMLDivElement>(focused !== undefined, () =>
    setFocused(undefined),
  );
  const max = Math.max(
    ...data.buckets.map((bucket) => Number(bucket.amount ?? 0)),
  );
  // Small amounts of water are easier to picture in liters.
  const lines =
    showLiters && max < 1 ? chartLines(max * 1000, "L") : chartLines(max, unit);
  const hour = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
  });
  const calendarLocale = usageCalendarLocale();
  const calendarDay = new Intl.DateTimeFormat(calendarLocale, {
    day: "2-digit",
    month: "short",
  });
  const axisDay = new Intl.DateTimeFormat(calendarLocale, {
    day: "2-digit",
    month: "2-digit",
  });
  const calendarMonth = new Intl.DateTimeFormat(calendarLocale, {
    month: "long",
    year: "numeric",
  });
  const axisMonth = new Intl.DateTimeFormat(calendarLocale, { month: "short" });
  const bucketStart = (bucket: Usage["buckets"][number]) =>
    (bucket.start ?? bucket.end - (period === "day" ? 3600 : 86400)) * 1000;

  function parts(i: number) {
    const bucket = data.buckets[i];
    const start = bucketStart(bucket);
    const label =
      period === "day"
        ? hour.format(start) + " – " + hour.format(bucket.end * 1000)
        : period === "year"
          ? calendarMonth.format(start)
          : calendarDay.format(start);
    const values =
      bucket.amount == null
        ? [t("No readings")]
        : [
            reading(bucket.amount) + " " + unit,
            ...(showLiters ? [`${liters(bucket.amount)}\u00a0L`] : []),
          ];
    return { time: label, values };
  }
  function describe(i: number) {
    const { time, values } = parts(i);
    return [time, ...values].join(" · ");
  }
  const shapes = data.buckets.map(({ amount }, index) => ({
    start: index / data.buckets.length,
    end: (index + 1) / data.buckets.length,
    low: 0,
    high: max ? Number(amount ?? 0) / max : 0,
  }));
  return (
    <LabeledPlot lines={lines} room={labelRoom} className="compact-plot">
      <div className="bars" ref={bars}>
        <ChartLines lines={lines} />
        {data.buckets.map((b, i) => (
          <button
            key={i}
            aria-pressed={i === active}
            aria-label={describe(i)}
            onFocus={(event) => {
              if (event.currentTarget.matches(":focus-visible")) setFocused(i);
            }}
            onBlur={() => setFocused(undefined)}
            onPointerEnter={(event) => {
              if (event.pointerType === "mouse") setHovered(i);
            }}
            onPointerLeave={(event) => {
              if (event.pointerType === "mouse") setHovered(undefined);
            }}
            onPointerUp={(event) => {
              if (event.pointerType !== "mouse") setFocused(i);
              else setFocused(undefined);
            }}
          >
            {b.amount != null ? (
              <i
                style={{
                  height:
                    Math.max(1, max ? (100 * Number(b.amount)) / max : 0) + "%",
                }}
              />
            ) : (
              <em />
            )}
          </button>
        ))}
        <div aria-live="polite">
          {active !== undefined && (
            <ChartValue shapes={shapes} selected={active} {...parts(active)} />
          )}
        </div>
      </div>
      <div className="axis">
        {[0, 1, 2, 3].map((n) => (
          <span key={n}>
            {(() => {
              const bucket =
                data.buckets[Math.round(((data.buckets.length - 1) * n) / 3)];
              const format =
                period === "day"
                  ? hour
                  : period === "year"
                    ? axisMonth
                    : axisDay;
              return format.format((bucket.start ?? bucket.end) * 1000);
            })()}
          </span>
        ))}
      </div>
      <small className="sr-only">
        {t("Each change counts at the later reading. A dash means no data.")}
      </small>
    </LabeledPlot>
  );
}

export function UsageChart({
  meter,
  query,
  period,
  load,
  heading,
  children,
  readingVersion,
  labelRoom,
}: {
  meter: Meter;
  query: string;
  period: Period;
  load: LoadUsage;
  heading: ReactNode;
  children?: ReactNode;
  readingVersion?: number;
  labelRoom?: number;
}) {
  const { data: usage, error } = useLiveData(
    useCallback(
      () => load(`/meters/${meter.id}/usage?${query}`),
      [load, meter.id, query],
    ),
    [meter.baseline_id, meter.baseline_at, readingVersion].join("/"),
  );
  const failed = !!error;
  const showLiters = meter.quantity === "water" && meter.unit === "m³";
  return (
    <>
      <header>
        {heading}
        <strong className="usage-amount">
          <span>
            <span>{usage?.amount == null ? "—" : reading(usage.amount)}</span>{" "}
            <small>{meter.unit}</small>
          </span>
          {showLiters && (
            // The line keeps its height while the amount is loading or unknown.
            <small className="usage-liters">
              {usage?.amount != null ? (
                <>
                  <span>{liters(usage.amount)}</span> <span>L</span>
                </>
              ) : (
                <span>{"\u00a0"}</span>
              )}
            </small>
          )}
        </strong>
      </header>
      {children}
      {usage?.amount != null ? (
        <Bars
          key={query}
          data={usage}
          period={period}
          unit={meter.unit}
          showLiters={showLiters}
          labelRoom={labelRoom}
        />
      ) : (
        <div className="usage-placeholder">
          <div className="placeholder-bars" aria-hidden="true">
            {[21, 37, 29, 48, 62, 40, 56, 32, 45, 28, 38, 22].map(
              (height, index) => (
                <i key={index} style={{ height: height + "%" }} />
              ),
            )}
          </div>
          <p role={failed || usage ? "status" : undefined}>
            {failed ? (
              t("Could not load consumption.")
            ) : usage ? (
              t("No consumption data yet")
            ) : (
              <BusyStatus label={t("Loading readings…")} />
            )}
          </p>
        </div>
      )}
    </>
  );
}
