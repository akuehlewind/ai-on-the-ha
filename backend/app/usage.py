"""Consumption per hour, day or month, added up from the stored quarters of an hour."""

from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel


class Bucket(BaseModel):
    start: int
    end: int
    amount: str | None = None


class Usage(BaseModel):
    buckets: list[Bucket]
    amount: str | None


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


def summarize(quarters: list[dict], boundaries: list[int]) -> Usage:
    """Without readings the amount stays empty, which differs from no consumption."""
    amounts: list[Decimal | None] = [None] * (len(boundaries) - 1)
    for quarter in quarters:
        index = bisect_right(boundaries, quarter["start"]) - 1
        if 0 <= index < len(amounts):
            amounts[index] = (amounts[index] or Decimal(0)) + Decimal(quarter["amount"])
    known = [amount for amount in amounts if amount is not None]
    return Usage(
        buckets=[
            Bucket(start=start, end=end, amount=None if amount is None else format(amount, "f"))
            for start, end, amount in zip(boundaries, boundaries[1:], amounts, strict=False)
        ],
        amount=format(sum(known, Decimal(0)), "f") if known else None,
    )
