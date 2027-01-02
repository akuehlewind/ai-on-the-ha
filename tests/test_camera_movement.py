"""A camera that slips out of its holder."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image, ImageChops

from backend.app.camera_movement import CameraMovement
from backend.recognition.analysis import Estimate, Frame, analyze
from backend.recognition.proposals import suggest_regions
from backend.simulator.instruments import INSTRUMENTS
from backend.simulator.photo import NORMAL
from tests.test_doubts import Meter

START = datetime(2026, 1, 1, tzinfo=UTC)


def after(*rooms, step=timedelta(hours=1)):
    movement = CameraMovement()
    for count, room in enumerate(rooms):
        movement.add("meter", 1, START + count * step, room / 1000)
    return movement


def test_a_slipping_camera_is_noticed_until_it_is_put_back():
    slipped = [70, 66, 58, 45, 33, 25]
    assert after(*slipped).slipping("meter", 1)
    # It does not have to be back exactly where it was.
    assert not after(*slipped, 50, 50).slipping("meter", 1)
    # New reading areas start from where the camera is now.
    assert not after(*slipped).slipping("meter", 2)


def test_harmless_movement_is_not_reported():
    assert not CameraMovement().slipping("meter", 1)
    # The meter is still well inside the photo.
    assert not after(70, 60, 50, 40).slipping("meter", 1)
    assert not after(70, 90, 120, 120).slipping("meter", 1)
    # One misplaced photo.
    assert not after(70, 70, 70, 5).slipping("meter", 1)
    # The areas were close to the edge from the start.
    assert not after(8, 7, 3, 3).slipping("meter", 1)
    # It has stayed there for a day.
    assert not after(70, 70, *[30] * 26).slipping("meter", 1)


def test_reading_reports_how_far_the_meter_moved():
    meter = INSTRUMENTS["water-dials"]
    reference = meter.photograph(meter.value, replace(NORMAL, seed=1))
    areas, _ = suggest_regions(reference)
    photo = ImageChops.offset(reference, -30, 12)
    frame = Frame("m", "c", 1, areas, photo, reference, (), START, None, None, True)
    estimate = analyze(frame)
    assert estimate.candidate_value == str(meter.value)
    assert abs(estimate.shift[0] + 30) <= 1 and abs(estimate.shift[1] - 12) <= 1
    # The meter moved to the left, so its leftmost area is now closer to the edge.
    x = min(area.x for area in areas)
    assert estimate.room is not None
    assert estimate.room <= (x - 29) / max(photo.size)


@pytest.mark.parametrize("failed", [False, True])
def test_positions_come_from_camera_photos_that_were_aligned(tmp_path, failed):
    meter = Meter(tmp_path)
    with meter.store.db:
        meter.store.db.execute("UPDATE meters SET profile_revision=1")
    image = Image.new("L", (100, 80))
    for hour, room in enumerate((0.2, 0.2, 0.08, 0.08)):
        capture = meter.store.add_capture("m", 100, 80, "0" * 64, "snapshot", "")["id"]
        at = START + timedelta(hours=hour)
        frame = Frame("m", capture, 1, meter.areas, image, image, (), at, None, None)
        estimate = Estimate(capture, 1, "unreadable", "", room=None if failed else room)
        meter.analysis.save(frame, estimate, accept_snapshot=True)
    assert meter.analysis.movement.slipping("m", 1) is not failed
