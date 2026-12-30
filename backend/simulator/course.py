"""How the value of an instrument changes over time, as in everyday use.

The course only depends on the time and a seed. So it goes on after a restart.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from math import pi, sin

SLOT = 300_000  # Milliseconds in which the consumption stays the same.
HOUR = 12 * SLOT
DAY = 24 * HOUR
WEEK = 7 * DAY
UNIT = 1000  # Three weights of 10 are the average consumption.

EVEN_WEEK = (10,) * 7
WEEKDAYS = (6, 8, 9, 10, 11, 12, 14)
EVEN_DAY = (10,) * 24
# Little at night, most in the morning and in the evening.
HOUSEHOLD = (4, 4, 4, 4, 5, 8, 14, 16, 14, 11, 10, 11, 13, 11, 9, 9, 10, 12, 15, 16, 14, 11, 8, 7)


@dataclass(frozen=True)
class Course:
    """Weights that are on average 10. Only their order is random, so the average is exact."""

    slots: tuple[int, ...]
    hours: tuple[int, ...] = HOUSEHOLD
    days: tuple[int, ...] = WEEKDAYS

    @property
    def top(self) -> float:
        """The highest consumption as a multiple of the average."""
        return max(self.slots) * max(self.hours) * max(self.days) / UNIT

    def total(self, seed: str, moment: float) -> int:
        """The consumption since the epoch, as average milliseconds times UNIT. Never falls."""
        week, rest = divmod(int(moment * 1000), WEEK)
        day, rest = divmod(rest, DAY)
        hour, rest = divmod(rest, HOUR)
        slot, rest = divmod(rest, SLOT)
        days = shuffled(self.days, f"{seed}/{week}")
        found = week * WEEK * UNIT + sum(days[:day]) * DAY * 100
        # Neighboring hours change places, but the night stays quiet.
        hours = [
            weight
            for start in range(0, 24, 3)
            for weight in shuffled(self.hours[start : start + 3], f"{seed}/{week}/{day}/{start}")
        ]
        found += days[day] * sum(hours[:hour]) * HOUR * 10
        slots = shuffled(self.slots, f"{seed}/{week}/{day}/{hour}")
        return found + days[day] * hours[hour] * (sum(slots[:slot]) * SLOT + slots[slot] * rest)

    def hours_between(self, seed: str, start: float, end: float, strength: float) -> float:
        """The hours of average consumption that count as passed.

        A strength of 0 is an even consumption, 1 the whole up and down.
        """
        natural = (self.total(seed, end) - self.total(seed, start)) / UNIT / HOUR
        return strength * natural + (1 - strength) * (end - start) / 3600


# Short use with pauses, such as a tap.
WATER = Course((0, 0, 0, 0, 0, 0, 5, 10, 15, 25, 30, 35))
GAS = Course((4, 5, 6, 8, 9, 10, 10, 11, 12, 13, 15, 17))
ENERGY = Course((3, 3, 4, 5, 5, 6, 8, 9, 12, 15, 20, 30))
# A machine is either on or off.
MACHINE = Course((0,) * 6 + (20,) * 6, EVEN_DAY, EVEN_WEEK)


@lru_cache(maxsize=1024)
def shuffled(weights: tuple[int, ...], seed: str) -> tuple[int, ...]:
    # Unlike random.shuffle, this stays the same in every version of Python.
    order = sorted(range(len(weights)), key=lambda i: sha256(f"{seed}/{i}".encode()).digest())
    return tuple(weights[i] for i in order)


def swing(seed: str, passed: float) -> float:
    """The way of a needle from its value, as a part of the scale. It starts at zero.

    Two photos never differ by a quarter of the scale, which would need a second photo.
    """
    pace = 0.8 + 0.4 * sha256(seed.encode()).digest()[0] / 255
    waves = ((0.05, 1800), (0.04, 7100), (0.03, 25300))
    return sum(size * sin(2 * pi * passed * pace / seconds) for size, seconds in waves)
