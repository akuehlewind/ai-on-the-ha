"""Unreadable scheduled photos are brightened or repeated with other light, within limits."""

import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import light_search, native_camera
from backend.app.api import create_app
from backend.app.builds import FIRMWARE_VERSION
from backend.app.config import Settings
from backend.app.imaging import decode_jpeg, encode_jpeg
from backend.app.light_search import FIRST_PAUSE, LONGEST_PAUSE, MIN_GAP, LightSearch
from backend.app.photo_settings import PhotoSettings
from backend.app.store import Store
from backend.recognition.analysis import WHEEL_MOVING, Estimate, Frame, Reading, analyze
from backend.recognition.analysis import light_may_help as may_help
from backend.recognition.exposure import brightened
from backend.recognition.proposals import suggest_regions
from tests.test_commissioning import setup
from tests.test_layout import camera_photo, meter_face

GRAY = Image.new("RGB", (320, 240), (120, 120, 120))
FULL = PhotoSettings(flash=100)


def test_search_is_limited_and_pauses_longer_after_every_failure():
    search = LightSearch()
    assert [s.flash for s in search.candidates(FULL, GRAY, 0)] == [40, 100]
    moment, pauses = 0.0, []
    for _ in range(7):
        assert len(search.candidates(FULL, GRAY, moment)) == light_search.MAX_PHOTOS
        search.failed(moment)
        pauses.append(search.not_before - moment)
        assert search.candidates(FULL, GRAY, search.not_before - 1) == []
        moment = search.not_before
    assert pauses[:3] == [FIRST_PAUSE, 2 * FIRST_PAUSE, 4 * FIRST_PAUSE]
    assert pauses[-1] == LONGEST_PAUSE
    # Settings changed by a person start a new search.
    assert search.candidates(FULL.model_copy(update={"flash": 80}), GRAY, moment - 1)


def test_only_light_that_helps_three_times_in_a_row_is_kept():
    search = LightSearch()
    dim, *_ = search.candidates(FULL, GRAY, 0)
    assert [search.succeeded(dim, n * MIN_GAP) for n in range(2)] == [False, False]
    search.readable()
    results = [search.succeeded(dim, n * MIN_GAP) for n in range(2, 5)]
    assert results == [False, False, True]
    assert search.candidates(FULL, GRAY, 5 * MIN_GAP)[0] == dim


def test_a_disabled_lamp_stays_off_and_manual_exposure_stays_manual():
    unlit = PhotoSettings(flash=0)
    assert {s.flash for s in LightSearch().candidates(unlit, GRAY, 0)} == {0}
    manual = PhotoSettings(flash=0, exposure_mode="manual", exposure_value=700)
    (longer,) = LightSearch().candidates(manual, GRAY, 0)
    assert (longer.exposure_mode, longer.exposure_value) == ("manual", 1200)
    assert LightSearch().candidates(longer, GRAY, 0) == []


def reading(digit, guidance=""):
    return Reading("a", "a", 10, 10, 100.0, digit, None, False, guidance)


def test_a_wheel_between_two_digits_needs_no_other_light():
    def estimate(*regions, value=None):
        return Estimate("c", 1, "unreadable", "", value, regions)

    assert not may_help(estimate(reading(1), reading(None, WHEEL_MOVING)))
    assert may_help(estimate(reading(None, WHEEL_MOVING), reading(None, "Check contrast.")))
    assert may_help(estimate())
    assert not may_help(estimate(reading(1), value="1"))


def darkened(image: Image.Image, light: float) -> Image.Image:
    pixels = np.asarray(image).astype(float) * light
    pixels += np.random.default_rng(3).normal(0, 1, pixels.shape)
    return decode_jpeg(encode_jpeg(Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))))


def test_dark_photo_is_brightened_before_it_is_read():
    photo = camera_photo(meter_face())
    regions = tuple(suggest_regions(photo)[0])

    def value(image):
        when = datetime.now(UTC)
        frame = Frame("", "", 1, regions, image, photo, (), when, None, None, auto_register=True)
        return analyze(frame).candidate_value

    expected = value(photo)
    assert expected is not None
    assert value(darkened(photo, 0.2)) == expected


def test_bright_and_black_photos_are_not_changed():
    black = Image.new("RGB", (80, 60), (6, 6, 6))
    assert brightened(GRAY) is GRAY
    assert brightened(black) is black
    assert brightened(Image.new("RGB", (80, 60), (20, 20, 20))).getpixel((0, 0)) == (130, 130, 130)


def test_an_upgrade_treats_only_unchanged_light_as_automatic(tmp_path):
    path = tmp_path / "meter.sqlite3"
    store = Store(path)
    for name, settings in (("default", FULL), ("chosen", PhotoSettings(flash=60))):
        store.execute("INSERT INTO devices VALUES(?,?,NULL,'b','now')", (name, name))
        store.execute("INSERT INTO photo_settings VALUES(?,?)", (name, settings.model_dump_json()))
    store.execute("DELETE FROM schema_migrations WHERE version=17")
    store.execute("DROP TABLE automatic_light")
    store.close()
    for _ in range(2):
        store = Store(path)
        assert [row["device_id"] for row in store.rows("SELECT * FROM automatic_light")] == [
            "default"
        ]
        store.close()


@pytest.mark.parametrize("chosen", [False, True])
def test_unreadable_scheduled_photos_are_repeated_with_other_light(tmp_path, monkeypatch, chosen):
    readable = camera_photo(meter_face())
    blank = Image.new("RGB", readable.size, (120, 120, 120))
    flashes = []
    pending = []
    helpful = True

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is not None:
            flashes.append(flash)
        image = readable if flash < 80 and helpful else blank
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    async def latest(host, key, name, mac, parameters, known_id):
        return pending.pop() if pending and parameters["period"] else None

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(light_search, "MIN_GAP", 0)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        meter_id = meter.rsplit("/", 1)[-1]
        capture = app.state.save_photo(meter_id, encode_jpeg(readable), readable, "snapshot")
        found = client.post(meter + "/area-suggestions", json={"capture_id": capture["id"]}).json()
        profile = {
            "expected_revision": 0,
            "reference_capture_id": capture["id"],
            "regions": found["regions"],
        }
        client.post(meter + "/profiles", json=profile).raise_for_status()
        checked = app.state.save_photo(meter_id, encode_jpeg(readable), readable, "snapshot")
        value = app.state.capture_row(checked["id"])["candidate_value"]
        assert value
        client.post(meter + "/baseline-events", json={"value": value}).raise_for_status()
        client.put("/api/v1/storage", json={"keep_per_meter": 10}).raise_for_status()
        photos = device + "/photo-settings"
        initial = client.get(photos).json()
        if chosen:
            initial["flash"] = 90
            client.put(photos, json=initial).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()

        def items():
            return client.get(meter + "/captures").json()["items"]

        def busy():
            return any(not task.done() for task in app.state.light_tasks.values())

        def unreadable_frame(number, stored, attempts):
            time.sleep(1.1)  # Photos are ordered by full seconds.
            before = len(items())
            flashes.clear()
            jpeg = encode_jpeg(blank)
            frame_id = f"deadbeef-{number:08d}"
            pending.append(native_camera.CachedFrame(frame_id, datetime.now(UTC), jpeg))
            client.patch(meter, json={"interval_seconds": 300}).raise_for_status()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and (
                len(items()) < before + stored
                or any(photo["analysis"] is None for photo in items()[:stored])
                or len(flashes) < attempts
                or busy()
            ):
                time.sleep(0.05)
            time.sleep(0.2)
            assert not busy()
            assert len(items()) == before + stored
            assert len(flashes) == attempts

        for number in range(3):
            assert client.get(photos).json() == initial
            unreadable_frame(number, stored=2, attempts=1)
            assert flashes == [initial["flash"] * 2 // 5]
        history = client.get(meter + "/baseline-history").json()["items"]
        assert [(group["latest"]["value"], group["count"]) for group in history] == [(value, 4)]
        # Light chosen by a person helps the reading, but the choice itself stays.
        kept = client.get(photos).json()["flash"]
        assert kept == (90 if chosen else 40)

        # Attempts that show nothing are neither stored nor repeated right away.
        helpful = False
        unreadable_frame(8, stored=1, attempts=2)
        unreadable_frame(9, stored=1, attempts=0)
        assert client.get(photos).json()["flash"] == kept
