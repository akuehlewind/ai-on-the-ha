"""Unusual readings wait for more photos, and a wrong reading does not stop the app."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from backend.app import doubts, readings
from backend.app.analysis_store import AnalysisStore
from backend.app.publication import Publications
from backend.app.store import Store
from backend.recognition.alignment import Area
from backend.recognition.analysis import Estimate, Frame

START = datetime(2026, 3, 2, 6, tzinfo=UTC)
WHEELS = [Area(f"w{p}", "", 0, 0, 20, 30, "digit", p) for p in range(3, -1, -1)]
DIALS = [Area(f"d{p}", "", 0, 0, 60, 60, "dial", -p) for p in range(1, 5)]


class Meter:
    """A water meter whose photos have already been turned into numbers."""

    def __init__(self, path, interval=300, areas=(*WHEELS, *DIALS)):
        self.store = Store(path / "meter.sqlite3")
        self.analysis = AnalysisStore(self.store, path)
        self.areas = tuple(areas)
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO devices "
                "VALUES('camera','Camera',NULL,'esp32cam','2026-01-01T00:00:00Z')"
            )
            self.store.db.execute(
                "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) "
                "VALUES('m','Water','camera','water','m³',?)",
                (interval,),
            )

    def photo(self, minutes, value):
        """Return whether the value of a photo was accepted, otherwise the reason."""
        taken = START + timedelta(minutes=minutes)
        at = taken.isoformat().replace("+00:00", "Z")
        capture = self.store.add_capture("m", 8, 8, "0" * 64, "snapshot", "")["id"]
        meter = self.store.one(
            "SELECT *,NULL AS max_increase_per_hour FROM meters WHERE id='m'",
        )
        image = None
        frame = Frame("m", capture, 1, self.areas, image, image, (), taken, None, None)
        with self.store.db:
            self.store.db.execute("UPDATE captures SET created_at=? WHERE id=?", (at, capture))
            found = self.analysis.accept_reading(
                meter, frame, Estimate(capture, 1, "needs_review", "", value)
            )
        return True if found.status == "confirmed" else found.reason

    def known(self, value, hours=24):
        """Store regular readings without going through the checks."""
        with self.store.db:
            for hour in range(hours, -1, -4):
                at = START + timedelta(hours=-hour)
                readings.add(
                    self.store,
                    "m",
                    format(Decimal(value) - Decimal("0.02") * hour, "f"),
                    readings.AUTOMATIC,
                    at.isoformat().replace("+00:00", "Z"),
                )
            for row in self.store.rows("SELECT id FROM baseline_events"):
                readings.count_usage(self.store, "m", row["id"])
        return self

    @property
    def value(self):
        return self.store.one("SELECT baseline_value AS v FROM meters")["v"]

    @property
    def used(self):
        rows = self.store.rows("SELECT amount FROM usage_quarters")
        return sum((Decimal(row["amount"]) for row in rows), Decimal(0))

    @property
    def values(self):
        return [r["value"] for r in self.store.rows("SELECT value FROM baseline_events")]


@pytest.fixture
def meter(tmp_path):
    made = Meter(tmp_path)
    yield made
    made.store.close()


def test_the_same_misread_wheel_in_many_photos_never_becomes_a_reading(meter):
    """After a pause, the wheel is one ahead until the first dial has passed zero."""
    meter.known("4167.9250")
    for i in range(70):
        value = Decimal("4168.9410") + i * Decimal("0.0008")
        assert meter.photo(105 + i / 2, str(value)) == doubts.CHECKING
    assert meter.value == "4167.9250"
    # The right values are close to the last one, so nothing has to be confirmed.
    results = [meter.photo(141 + i, f"4168.{100 + i:04d}") for i in range(4)]
    assert results[-1] is True and meter.value == "4168.0103"
    assert meter.used == Decimal("4168.0103") - Decimal("4167.4450")


def test_a_step_without_a_pause_before_it_is_impossible(meter):
    meter.known("4167.3000")
    for i in range(1, 60):
        assert meter.photo(5 * i, "4169.3000") in (doubts.CHECKING, doubts.TOO_FAST)
    assert meter.photo(300, "4167.3400") is True


def test_real_consumption_after_a_pause_is_soon_accepted(meter):
    meter.known("4167.3000")
    results = [meter.photo(600 + 5 * i, f"4168.{2000 + i}") for i in range(3)]
    assert results == [doubts.CHECKING, doubts.CHECKING, True]
    assert meter.value == "4168.2002"


def test_a_single_misread_dial_waits_for_the_next_photo(meter):
    meter.known("4167.3000")
    assert meter.photo(5, "4167.5010") == doubts.CHECKING
    assert meter.photo(10, "4167.3020") is True
    # A shower uses more than usual, but the next photo confirms it.
    assert meter.photo(15, "4167.3720") == doubts.CHECKING
    assert meter.photo(20, "4167.4120") is True


def test_small_steps_never_wait(meter):
    meter.known("4167.3000")
    assert all(meter.photo(5 * i, f"4167.{3000 + 40 * i}") is True for i in range(1, 100))


@pytest.mark.parametrize("wrong", ("4168.9250", "4197.9250"))
def test_readings_after_a_wrong_step_are_corrected_without_help(meter, wrong):
    meter.known("4167.9250")
    with meter.store.db:
        for i in range(3):
            at = (START + timedelta(minutes=5 + 5 * i)).isoformat().replace("+00:00", "Z")
            value = format(Decimal(wrong) + i * Decimal("0.001"), "f")
            event = readings.add(meter.store, "m", value, readings.AUTOMATIC, at)
            readings.count_usage(meter.store, "m", event)
    assert meter.used > 1
    results = [meter.photo(20 + 5 * i, f"4167.{9500 + i}") for i in range(7)]
    assert results == [doubts.CHECKING] * 6 + [True]
    assert meter.value == "4167.9506"
    assert meter.values[-4:] == ["4167.9250", "4167.9260", "4167.9270", "4167.9506"]
    # No wrong bar stays in the charts.
    assert meter.used == Decimal("4167.9506") - Decimal("4167.4450")


def test_a_misread_wheel_does_not_change_good_readings(meter):
    """Without a wrong step before, the readings are right and the photos are not."""
    meter.known("4168.3000")
    before = meter.values
    for i in range(100):
        assert meter.photo(5 + 5 * i, f"4163.{3000 + i}") == doubts.CHECKING
    assert meter.values == before
    assert meter.photo(510, "4168.3300") is True


def test_photos_that_agree_for_three_days_win_in_any_case(meter):
    """For example after a wrong value was entered by hand."""
    meter.known("4167.3000")
    with meter.store.db:
        readings.add(meter.store, "m", "4267.3000", "Correction", "2026-03-02T06:01:00Z")
    results = [meter.photo(5 + 20 * i, f"4167.{3000 + i}") for i in range(218)]
    assert results.index(True) == 216
    assert meter.value == "4167.3217"
    # The step back is no consumption, and Home Assistant gets it as a correction.
    assert meter.store.one("SELECT value FROM descents")["value"] == "4267.3000"


def test_a_new_meter_is_recognized_without_help(meter):
    meter.known("4167.3000")
    results = [meter.photo(5 + 20 * i, f"0002.{3000 + i}") for i in range(217)]
    assert results.index(True) == 216
    # Home Assistant sees the drop at once and counts on from there.
    assert not meter.store.rows("SELECT * FROM descents")


def test_a_very_high_consumption_during_a_pause_is_accepted_after_a_day(meter):
    meter.known("4167.3000", hours=72)
    results = [meter.photo(1440 + 20 * i, f"4207.{3000 + i}") for i in range(74)]
    assert results.index(True) == 72


def test_the_first_reading_needs_three_photos_that_agree(meter):
    assert meter.photo(0, "9167.2000") == doubts.CHECKING
    assert [meter.photo(5 + 5 * i, f"4167.200{i}") for i in range(5)] == [
        doubts.CHECKING,
        doubts.CHECKING,
        doubts.CHECKING,
        True,
        True,
    ]


def test_a_wrong_first_reading_is_corrected_as_soon_as_the_right_one_lasts_longer(meter):
    assert [meter.photo(5 * i, f"4197.{2000 + i}") for i in range(13)][-1] is True
    results = [meter.photo(65 + 5 * i, f"4167.{2020 + i}") for i in range(13)]
    # The wrong value was seen from the third photo on, which is 50 minutes.
    assert results.index(True) == 10
    assert all(value.startswith("4167") for value in meter.values)


def test_after_its_highest_number_a_meter_goes_on_with_zero(meter):
    meter.known("9999.9900")
    results = [meter.photo(5 + 5 * i, f"0000.{100 + i:04d}") for i in range(4)]
    assert results == [doubts.CHECKING, doubts.CHECKING, True, True]
    assert not meter.store.rows("SELECT * FROM descents")


def test_a_dial_that_falls_back_a_little_changes_nothing(meter):
    meter.known("4167.3000")
    for i in range(1, 400):
        assert meter.photo(5 * i, "4167.2999") == doubts.BELOW
    assert meter.value == "4167.3000"


def test_long_intervals_do_not_delay_every_reading(tmp_path):
    meter = Meter(tmp_path, interval=86400)
    meter.known("4167.3000")
    results = [meter.photo(1440 * i, format(4167.3 + 0.7 * i, ".4f")) for i in range(1, 8)]
    assert results == [True] * 7
    meter.store.close()


class Broker:
    def __init__(self):
        self.values = []
        self.online = True

    def configured(self):
        return True

    def publish(self, meter):
        if self.online:
            self.values.append(Decimal(meter["baseline_value"]))
        return self.online


def deliver(meter, broker, rounds=12):
    publications = Publications(meter.store, broker)
    for _ in range(rounds):
        meter.store.execute("UPDATE publications SET retry_at=0")
        publications.retry()
    return broker.values


def test_home_assistant_never_takes_a_correction_for_a_new_meter(meter):
    """A drop of more than 10% would add the whole value to the consumption again."""
    meter.known("9.9250")
    broker = Broker()
    with meter.store.db:
        event = readings.add(
            meter.store, "m", "14.9250", readings.AUTOMATIC, "2026-03-02T06:05:00Z"
        )
        readings.count_usage(meter.store, "m", event)
    assert deliver(meter, broker, 1) == [Decimal("14.9250")]
    assert [meter.photo(20 + 5 * i, f"9.{9500 + i}") for i in range(7)][-1] is True
    broker.online = False
    deliver(meter, broker, 2)
    broker.online = True
    sent = deliver(meter, broker)
    assert sent[-1] == Decimal("9.9506")
    assert all(after > before * Decimal("0.9") for before, after in zip(sent, sent[1:]))
    assert sent == sorted(sent, reverse=True) and len(sent) == len(set(sent))
    # A person who enters the value of another meter means it that way.
    with meter.store.db:
        readings.add(meter.store, "m", "2.5000", "New meter", "2026-03-02T08:00:00Z", reset=True)
    assert deliver(meter, broker, 1)[-1] == Decimal("2.5000")


@pytest.mark.parametrize("wrong,right", (("12", "3"), ("0.0007", "0.0002")))
def test_a_correction_of_a_small_value_arrives(meter, wrong, right):
    """So few steps are left that a smaller part of the value rounds to the same number."""
    with meter.store.db:
        readings.add(meter.store, "m", right, readings.AUTOMATIC, "2026-03-02T06:05:00Z")
        meter.store.db.execute("INSERT INTO descents VALUES('m',?)", (wrong,))
    sent = deliver(meter, Broker())
    assert sent[-1] == Decimal(right)
    assert len(sent) == len(set(sent))
    assert not meter.store.rows("SELECT * FROM descents")
