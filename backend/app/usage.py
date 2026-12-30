"""Consumption over consecutive readings, attributed to the end of each interval."""

from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel


class Bucket(BaseModel):
    end: int
    start: int | None = None
    amount: str | None = None
    samples: int = 0


class Usage(BaseModel):
    buckets: list[Bucket]
    amount: str | None
    skipped: int
    first: str | None
    last: str | None
    latest: str | None


def summarize(rows: list[dict], end: int, days: int) -> Usage:
    count = 24 if days == 1 else days
    step = days * 86400 // count
    start = end - count * step
    buckets = [Bucket(end=start + (i + 1) * step) for i in range(count)]
    return summarize_buckets(rows, buckets, start, end)


UsagePeriod = Literal["day", "week", "month", "year"]


def calendar_boundaries(anchor: date, period: UsagePeriod, zone: ZoneInfo) -> list[int]:
    def midnight(day: date) -> int:
        return int(datetime.combine(day, time.min, zone).timestamp())

    def next_month(day: date) -> date:
        return date(day.year + (day.month == 12), day.month % 12 + 1, 1)

    if period == "year":
        months = [date(anchor.year, month, 1) for month in range(1, 13)]
        return [midnight(day) for day in [*months, next_month(months[-1])]]
    if period == "day":
        start = midnight(anchor)
        end = midnight(anchor + timedelta(days=1))
        return [*range(start, end, 3600), end]
    start_day = (
        anchor - timedelta(days=anchor.weekday()) if period == "week" else anchor.replace(day=1)
    )
    end_day = start_day + timedelta(days=7) if period == "week" else next_month(start_day)
    return [midnight(start_day + timedelta(days=i)) for i in range((end_day - start_day).days + 1)]


def summarize_calendar(rows: list[dict], boundaries: list[int]) -> Usage:
    buckets = [
        Bucket(start=start, end=end) for start, end in zip(boundaries, boundaries[1:], strict=False)
    ]
    return summarize_buckets(rows, buckets, boundaries[0], boundaries[-1] - 1)


def summarize_buckets(rows: list[dict], buckets: list[Bucket], start: int, end: int) -> Usage:
    edges = [bucket.end for bucket in buckets]
    previous = None
    total = Decimal(0)
    skipped = 0
    first = last = latest = None
    for row in rows:
        at = row["at"]
        timestamp = int(datetime.fromisoformat(at).timestamp())
        if timestamp > end:
            continue
        if timestamp < start:
            # Only the starting point for the first change in this period.
            previous = None if row["value"] is None else (Decimal(row["value"]), at)
            continue
        if row["value"] is None:
            previous = None
            skipped += 1
            continue
        current = Decimal(row["value"])
        latest = row["value"]
        if previous is not None and not row.get("reset"):
            prior, prior_at = previous
            if current < prior:
                skipped += 1
            else:
                first = first or prior_at
                last = at
                delta = current - prior
                total += delta
                bucket = buckets[min(len(buckets) - 1, bisect_right(edges, timestamp))]
                bucket.amount = format(Decimal(bucket.amount or "0") + delta, "f")
                bucket.samples += 1
        previous = current, at
    return Usage(
        buckets=buckets,
        amount=format(total, "f") if first else None,
        skipped=skipped,
        first=first,
        last=last,
        latest=latest,
    )
