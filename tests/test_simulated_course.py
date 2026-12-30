"""The natural consumption of drawn meters and the movement of drawn gauges."""

from decimal import Decimal
from itertools import pairwise

import pytest

from backend.app.analysis_store import reading_limit
from backend.simulator.course import DAY, ENERGY, GAS, MACHINE, WATER, WEEK, swing
from backend.simulator.instruments import INSTRUMENTS

START = 1_800_000_000
COUNTERS = [instrument for instrument in INSTRUMENTS.values() if instrument.counts]


@pytest.mark.parametrize("course", [WATER, GAS, ENERGY, MACHINE])
def test_the_average_of_every_week_is_exact(course):
    assert (sum(course.slots), sum(course.hours), sum(course.days)) == (120, 240, 70)
    for start in (START, START + 12_345.678):
        week = course.total("a", start + WEEK / 1000) - course.total("a", start)
        # The week starts and ends in the middle of two different weeks.
        assert week == pytest.approx(WEEK * 1000, rel=0.35)
    aligned = WEEK / 1000 * 3000
    assert course.total("a", aligned) == aligned * 1_000_000


def test_the_course_only_depends_on_time_and_seed():
    # These numbers may only change together with the course of all saved cameras.
    assert WATER.total("a", START) == 1799960004000000
    assert WATER.total("a", START) != WATER.total("b", START)
    assert swing("a", 5000) == swing("a", 5000) != swing("b", 5000)


@pytest.mark.parametrize("instrument", COUNTERS, ids=lambda found: found.id)
def test_every_reading_stays_below_the_limit_of_the_app(instrument):
    meter = {"quantity": instrument.quantity, "unit": instrument.unit}
    limit = Decimal(reading_limit(meter | {"max_increase_per_hour": None}))
    for per_hour in (instrument.per_hour, instrument.max_per_hour, Decimal("0.01")):
        moments = [START + 60 * step for step in range(2 * 24 * 60)]
        values = [instrument.used("a", START, moment, per_hour) for moment in moments]
        rates = [(after - before) * 60 for before, after in pairwise(values)]
        assert min(rates) >= 0
        assert max(rates) <= instrument.peak * Decimal("1.0001") < limit
    assert instrument.used("a", START, START + 3600, Decimal(0)) == 0


def test_water_has_pauses_and_days_differ():
    water = INSTRUMENTS["water-dials"]
    hour = [water.used("a", START, START + 300 * i, water.per_hour) for i in range(289)]
    steps = [after - before for before, after in pairwise(hour)]
    assert 100 < steps.count(0) < 190
    totals = [WATER.total("a", START + DAY / 1000 * i) for i in range(8)]
    assert len({after - before for before, after in pairwise(totals)}) == 7


def test_a_needle_moves_less_than_a_jump_that_needs_a_second_photo():
    for seed in "abcd":
        way = [swing(seed, 60 * minute) for minute in range(3 * 24 * 60)]
        assert way[0] == 0
        assert 0.09 < max(way) <= 0.12 and -0.12 <= min(way) < -0.09
