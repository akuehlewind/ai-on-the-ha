import { CalendarDate } from "@internationalized/date";
import { ChevronLeft, ChevronRight } from "lucide-react";
import {
  Button,
  Calendar,
  CalendarCell,
  CalendarGrid,
  Dialog,
  DialogTrigger,
  Heading,
  I18nProvider,
  Popover,
} from "react-aria-components";
import { useState } from "react";
import type { Period } from "./UsageChart";
import { locale, t } from "./i18n";

// Consumption buckets and the API's date boundaries use the Gregorian calendar.
export function usageCalendarLocale() {
  return new Intl.Locale(locale, { calendar: "gregory" }).toString();
}

export function OverviewDatePicker({
  date,
  label,
  shownLabel = label,
  select,
  period,
}: {
  date: Date;
  label: string;
  /** A shorter form of the label for narrow screens. */
  shownLabel?: string;
  select: (date: Date) => void;
  period: Period;
}) {
  const localDate = (value: Date) =>
    new CalendarDate(
      value.getFullYear(),
      value.getMonth() + 1,
      value.getDate(),
    );
  const today = localDate(new Date());
  const toDate = (value: CalendarDate) =>
    new Date(value.year, value.month - 1, value.day);
  return (
    <I18nProvider locale={usageCalendarLocale()}>
      <DialogTrigger>
        <Button
          className="overview-date-label"
          aria-label={t("Choose date · {date}", { date: label })}
        >
          {shownLabel}
        </Button>
        <Popover
          className="overview-date-popover"
          placement="bottom"
          offset={8}
        >
          <Dialog aria-label={t("Choose date")}>
            {({ close }) => (
              <>
                {period === "day" ? (
                  <>
                    <Calendar
                      aria-label={t("Choose date")}
                      value={localDate(date)}
                      minValue={new CalendarDate(1970, 1, 1)}
                      maxValue={today}
                      onChange={(value) => {
                        select(toDate(value));
                        close();
                      }}
                    >
                      <header className="overview-calendar-head">
                        <Button slot="previous" className="icon-btn">
                          <ChevronLeft size="1.0625rem" aria-hidden="true" />
                        </Button>
                        <Heading />
                        <Button slot="next" className="icon-btn">
                          <ChevronRight size="1.0625rem" aria-hidden="true" />
                        </Button>
                      </header>
                      <CalendarGrid>
                        {(day) => <CalendarCell date={day} />}
                      </CalendarGrid>
                    </Calendar>
                    <div className="overview-calendar-shortcuts">
                      {[
                        {
                          label: t("Yesterday"),
                          target: today.subtract({ days: 1 }),
                        },
                        { label: t("Today"), target: today },
                      ].map(({ label, target }) => (
                        <Button
                          key={label}
                          className="button secondary"
                          onPress={() => {
                            select(toDate(target));
                            close();
                          }}
                        >
                          {label}
                        </Button>
                      ))}
                    </div>
                  </>
                ) : (
                  <PeriodGrid
                    period={period}
                    date={date}
                    select={(value) => {
                      select(value);
                      close();
                    }}
                  />
                )}
              </>
            )}
          </Dialog>
        </Popover>
      </DialogTrigger>
    </I18nProvider>
  );
}

function PeriodGrid({
  period,
  date,
  select,
}: {
  period: Exclude<Period, "day">;
  date: Date;
  select: (date: Date) => void;
}) {
  const block = (year: number) => Math.floor(year / 10) * 10;
  const [page, setPage] = useState(
    () =>
      new Date(
        period === "year" ? block(date.getFullYear()) : date.getFullYear(),
        period === "week" ? date.getMonth() : 0,
        1,
      ),
  );
  const today = new Date();
  const minimum = new Date(1970, 0, 1);
  const year = page.getFullYear();
  const month = page.getMonth();
  const week = period === "week";
  function turn(by: number) {
    return new Date(
      year + (period === "year" ? 10 * by : period === "month" ? by : 0),
      month + (week ? by : 0),
      1,
    );
  }
  const calendarLocale = usageCalendarLocale();
  const number = new Intl.NumberFormat(locale, { useGrouping: false });
  const heading = week
    ? page.toLocaleDateString(calendarLocale, {
        month: "long",
        year: "numeric",
      })
    : period === "month"
      ? number.format(year)
      : number.format(year) + "–" + number.format(year + 9);
  const firstWeekDay = 1 - ((page.getDay() + 6) % 7);
  const count = week
    ? Math.ceil(
        (((page.getDay() + 6) % 7) + new Date(year, month + 1, 0).getDate()) /
          7,
      )
    : period === "month"
      ? 12
      : 10;
  const formatRange = new Intl.DateTimeFormat(calendarLocale, {
    dateStyle: "medium",
  });
  return (
    <section className="overview-period-picker">
      <header className="overview-calendar-head">
        <Button
          className="icon-btn"
          aria-label={t("Previous period")}
          isDisabled={page <= minimum}
          onPress={() => setPage(turn(-1))}
        >
          <ChevronLeft size="1.0625rem" />
        </Button>
        <h2 aria-live="polite">{heading}</h2>
        <Button
          className="icon-btn"
          aria-label={t("Next period")}
          isDisabled={turn(1) > today}
          onPress={() => setPage(turn(1))}
        >
          <ChevronRight size="1.0625rem" />
        </Button>
      </header>
      {week && (
        <div className="picker-weekdays" aria-hidden="true">
          {Array.from({ length: 7 }, (_, i) => (
            <span key={i}>
              {new Date(2024, 0, 1 + i).toLocaleDateString(locale, {
                weekday: "short",
              })}
            </span>
          ))}
        </div>
      )}
      <div className={week ? "picker-weeks" : "picker-periods"}>
        {Array.from({ length: count }, (_, i) => {
          const start = week
            ? new Date(year, month, firstWeekDay + i * 7)
            : period === "month"
              ? new Date(year, i, 1)
              : new Date(year + i, 0, 1);
          const end = week
            ? new Date(year, month, firstWeekDay + i * 7 + 6)
            : period === "month"
              ? new Date(year, i + 1, 0)
              : new Date(year + i, 11, 31);
          const selected =
            date >= start &&
            date <
              new Date(end.getFullYear(), end.getMonth(), end.getDate() + 1);
          const label = week
            ? formatRange.formatRange(start, end)
            : period === "month"
              ? start.toLocaleDateString(calendarLocale, { month: "long" })
              : number.format(start.getFullYear());
          return (
            <Button
              key={start.toISOString()}
              aria-label={label}
              aria-pressed={selected}
              isDisabled={start > today || end < minimum}
              onPress={() => select(start < minimum ? minimum : start)}
            >
              {week
                ? Array.from({ length: 7 }, (_, j) => {
                    const day = new Date(
                      start.getFullYear(),
                      start.getMonth(),
                      start.getDate() + j,
                    );
                    return (
                      <span
                        key={j}
                        data-outside={day.getMonth() !== month || undefined}
                      >
                        {number.format(day.getDate())}
                      </span>
                    );
                  })
                : label}
            </Button>
          );
        })}
      </div>
    </section>
  );
}
