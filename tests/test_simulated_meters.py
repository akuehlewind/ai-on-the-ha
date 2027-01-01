"""Read drawn water, gas and electricity meters. A wrong value is worse than none."""

from datetime import UTC, datetime
from decimal import Decimal
from functools import cache

import numpy as np
import pytest

from backend.recognition.analysis import Frame, analyze
from backend.recognition.proposals import suggest_regions
from backend.simulator.instruments import INSTRUMENTS, small
from backend.simulator.meters import METERS, draw, photograph
from backend.simulator.photo import CONDITIONS, HARSH, NORMAL, Shot, moved

VALUES = {
    "water-dials": "4162.7385",
    "water-wheels": "4162.738",
    "gas-wheels": "2913.046",
    "gas-dark": "12078.516",
    "energy-wheels": "31864.7",
    "hours": "5120.9",
}


def test_wheels_show_complete_steps_and_start_again():
    water = METERS["water-dials"]
    assert water.shown(Decimal("1234.56789")) == "012345678"
    assert water.shown(Decimal("99999.99999")) == "999999999"
    assert water.shown(Decimal("100000.5")) == "000005000"
    instrument = INSTRUMENTS["energy-wheels"]
    assert (instrument.shown(Decimal("1000012.39")), instrument.step) == (
        Decimal("12.3"),
        Decimal("0.1"),
    )


def different(first, second):
    """The box around everything that differs between two drawings."""
    changed = np.abs(np.asarray(first, int) - np.asarray(second, int)).sum(axis=2) > 60
    rows, columns = np.nonzero(changed)
    return columns.min(), rows.min(), columns.max(), rows.max()


def test_only_the_changed_wheel_and_dial_move():
    meter = METERS["water-dials"]
    before = draw(meter, Decimal("1234"))
    left, top, right, bottom = different(before, draw(meter, Decimal("1235")))
    assert right - left < 58 and bottom - top < 84
    # A quarter of a step on the first dial does not touch the wheels.
    _, top, _, _ = different(before, draw(meter, Decimal("1234.025")))
    assert top > 390
    left, _, right, _ = different(before, draw(meter, Decimal("1234"), rolling=True))
    assert right - left < 58


def test_every_instrument_can_be_photographed():
    for instrument in INSTRUMENTS.values():
        assert instrument.low <= instrument.value < instrument.high
        assert instrument.shown(instrument.value) == instrument.value
        assert 0 <= instrument.per_hour <= instrument.max_per_hour
        photo = instrument.photograph(instrument.value, small(NORMAL, 160))
        assert photo.size == (160, 120)


@cache
def reference(name):
    photo = photograph(METERS[name], Decimal(VALUES[name]))
    areas, uncertain = suggest_regions(photo)
    return photo, tuple(areas), uncertain


def read(name, value, shot, rolling=False):
    photo, areas, _ = reference(name)
    later = photograph(METERS[name], value, shot, rolling)
    frame = Frame("m", "c", 1, areas, later, photo, (), datetime.now(UTC), None, None, True)
    found = analyze(frame).candidate_value
    return found and Decimal(found)


@pytest.mark.parametrize("name", METERS)
def test_every_kind_of_meter_is_detected_and_read(name):
    meter = METERS[name]
    _, areas, uncertain = reference(name)
    assert len(areas) == meter.wheels + meter.places
    # Without red wheels, a person confirms where the decimal point is.
    assert bool(uncertain) == (not meter.red)
    assert sorted(area.decimal_place for area in areas) == list(range(-meter.places, meter.wheels))
    start = Decimal(VALUES[name])
    step = Decimal(1).scaleb(-meter.places)
    assert read(name, start, NORMAL) == start
    for seed, steps in enumerate((1, 17, 902)):
        value = start + steps * step
        assert read(name, value, moved(NORMAL, seed, 0.3)) == value


@pytest.mark.parametrize("condition", {**CONDITIONS, **HARSH})
@pytest.mark.parametrize("name", METERS)
def test_bad_photos_never_give_a_higher_wrong_value(name, condition):
    """A lower value cannot be stored, because a counter does not run backwards."""
    meter = METERS[name]
    value = Decimal(VALUES[name]) + 23 * Decimal(1).scaleb(-meter.places)
    found = read(name, value, moved({**CONDITIONS, **HARSH}[condition], 5, 0.3))
    if condition in ("clear", "noise and compression"):
        assert found == value
    # Wheels between two digits and dials allow one step of the last place.
    assert found is None or found <= value + Decimal(1).scaleb(-meter.places)


@pytest.mark.parametrize("name", ["water-wheels", "gas-wheels", "gas-dark", "energy-wheels"])
def test_a_wheel_between_two_digits_gives_a_neighbor_or_nothing(name):
    value = Decimal(VALUES[name])
    found = read(name, value, NORMAL, rolling=True)
    assert found is None or 0 <= found - value <= Decimal(1).scaleb(-METERS[name].places)


@pytest.mark.parametrize("blur", (2.6, 3.1, 3.6))
def test_a_blurred_water_meter_gives_all_dials_and_no_wrong_wheel(blur):
    meter = METERS["water-dials"]
    for seed, value in enumerate(("1238.4328", "25670.8516", "9685.2074")):
        photo = photograph(meter, Decimal(value), Shot(blur=blur, seed=seed))
        areas, _ = suggest_regions(photo)
        frame = Frame("m", "c", 1, tuple(areas), photo, photo, (), datetime.now(UTC), None, None)
        places = {area.id: area.decimal_place for area in areas}
        found = {places[region.id]: region.digit for region in analyze(frame).regions}
        for place, digit in zip(range(4, -5, -1), meter.shown(Decimal(value)), strict=True):
            assert found[place] == int(digit) or (place >= 0 and found[place] is None)
