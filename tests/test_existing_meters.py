"""Pin what water, gas, energy and generic meters do, so that other meter types cannot change it.

The expected results are in fixtures/existing-meters.json. A difference means that meters in use
would behave differently after an update. Record them again only for an intended change:

    python -m tests.test_existing_meters
"""

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import mqtt
from backend.app.analysis_store import AnalysisStore
from backend.app.api import create_app
from backend.app.config import Settings
from backend.app.imaging import orient
from backend.app.publication import Publications
from backend.app.store import Store
from backend.recognition.analysis import Estimate, Frame, analyze
from backend.recognition.layout import detect_orientation
from backend.recognition.proposals import suggest_regions
from tests.test_layout import camera_photo, meter_face
from tests.test_mqtt import _MQTT, _Client

FIXTURES = Path(__file__).with_name("fixtures")
EXPECTED = FIXTURES / "existing-meters.json"
START = datetime(2026, 1, 15, 12, tzinfo=UTC)
METERS = {
    "water": ("m³", ("853.2189", "853.2312", "853.8001")),
    "water-liters": ("L", ("853218", "853231", "853800")),
    "gas": ("m³", ("4210.123", "4210.456", "4211.001")),
    "energy": ("kWh", ("10234.5", "10235.1", "10240.0")),
    # A generic meter may carry a unit that also fits a gauge. It stays a counter.
    "generic": ("bar", ("12", "13", "15")),
}


def photos():
    face = meter_face()
    yield "clear", face
    for turn, light in ((0, 1.0), (90, 0.35), (180, 0.6), (-90, 1.3), (-7, 1.0)):
        yield f"turned {turn}, light {light}", orient(camera_photo(face, light), turn)
    yield "printed", Image.open(FIXTURES / "printed-meter-face.png").convert("RGB")


def recognize(photo):
    upright = detect_orientation(photo)
    shown = orient(photo, *upright) if upright else photo
    areas, uncertain = suggest_regions(shown)
    result = analyze(Frame("m", "c", 1, tuple(areas), shown, shown, (), START, None, None))
    return {
        "orientation": list(upright) if upright else None,
        "areas": [{**asdict(area), "id": ""} for area in areas],
        "uncertain": [area.decimal_place for area in areas if area.id in uncertain],
        "value": result.candidate_value,
        "status": result.status,
        "digits": [region.digit for region in result.regions],
    }


def same_areas(found, expected):
    """Image libraries round differently on other processors, by at most two pixels."""
    assert len(found) == len(expected)
    for area, known in zip(found, expected, strict=True):
        for key, value in known.items():
            if key in ("x", "y", "width", "height", "zero_degrees"):
                assert abs(area[key] - value) <= 2, (key, area, known)
            else:
                assert area[key] == value


def at(minutes):
    return (START + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def scheduled_readings(folder, name, monkeypatch):
    """Run scheduled photos through acceptance, storage and Home Assistant messages."""
    unit, (first, second, third) = METERS[name]
    quantity = name.split("-")[0]
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    monkeypatch.setattr(mqtt, "configured", lambda settings=None: True)
    monkeypatch.setattr(mqtt, "_settings", lambda: {"host": "broker.local", "port": 1883})
    _Client.instances.clear()
    store = Store(folder / f"{name}.sqlite3")
    store.execute("INSERT INTO devices(id,name,board,created_at) VALUES('d','C','b','')")
    store.execute(
        "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds,enabled,"
        "profile_revision) VALUES('m','Meter','d',?,?,300,1,1)",
        (quantity, unit),
    )
    analysis = AnalysisStore(store, folder)
    lower = format(Decimal(first) - 1, "f")
    far = format(Decimal(third) + 100_000, "f")
    results = []
    values = [first, first, first, first, second, None, lower, far, second, third, third]
    for number, value in enumerate(values):
        ident = f"p{number}"
        store.execute(
            "INSERT INTO captures VALUES(?,'m',1,1,'',?,'snapshot','','')", (ident, at(5 * number))
        )
        frame = Frame(
            "m", ident, 1, (), None, None, (), START + timedelta(minutes=5 * number), 0, 0
        )
        status = "needs_review" if value else "unreadable"
        analysis.save(frame, Estimate(ident, 1, status, "", value), accept_snapshot=True)
        saved = store.one(
            "SELECT candidate,status,reason FROM estimates WHERE capture_id=?", (ident,)
        )
        meter = store.one("SELECT baseline_value,baseline_at FROM meters")
        results.append([*saved.values(), *meter.values()])
    stored = store.rows(
        "SELECT b.value,b.reason,b.created_at,x.last_at,x.count,r.capture_id "
        "FROM baseline_events b "
        "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
        "LEFT JOIN reading_reviews r ON r.event_id=b.id ORDER BY b.rowid"
    )
    Publications(store).retry()
    usage = store.rows("SELECT start,amount FROM usage_quarters ORDER BY start")
    store.close()
    return {
        "results": results,
        "stored": [list(row.values()) for row in stored],
        "usage": [list(row.values()) for row in usage],
        "messages": [
            [topic, json.loads(payload), qos, retain]
            for client in _Client.instances
            for topic, payload, qos, retain in client.calls
        ],
    }


VISIBLE = ("quantity", "unit", "name", "max_increase_per_hour", "baseline_value", "flow")


def through_the_api(folder):
    """What the interface gets for meters whose readings a person typed and corrected."""
    app = create_app(Settings(data_dir=folder, api_token="secret", worker_enabled=False))
    seen = {}
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        for name, (unit, (first, second, third)) in METERS.items():
            created = client.post(
                "/api/v1/setup",
                json={
                    "quantity": name.split("-")[0],
                    "unit": unit,
                    "device": {"board": "external-camera", "snapshot_url": "http://192.168.10.9/"},
                },
            )
            assert created.status_code == 201
            meter = "/api/v1/meters/" + created.json()["id"]
            for value in (first, second, third):
                answer = client.post(meter + "/baseline-events", json={"value": value})
                assert answer.status_code == 201
            events = client.get(meter + "/baseline-events").json()["items"]
            event = meter + "/baseline-events/"
            edited = client.patch(event + events[1]["id"], json={"value": first})
            removed = client.delete(event + events[0]["id"])
            negative = client.post(meter + "/baseline-events", json={"value": "-1"})
            usage = client.get(meter + "/usage").json()
            row = client.get("/api/v1/meters?limit=1").json()["items"][0]
            seen[name] = {
                "meter": {key: row[key] for key in VISIBLE},
                "edited": edited.status_code,
                "removed": removed.status_code,
                "negative": negative.status_code,
                "usage": usage["amount"],
                "history": [
                    [group["latest"]["value"], group["count"]]
                    for group in client.get(meter + "/baseline-history").json()["items"]
                ],
            }
    return seen


def expected():
    return json.loads(EXPECTED.read_text(encoding="utf-8"))


def test_photos_of_meters_are_recognized_as_before():
    known = expected()["recognition"]
    for name, photo in photos():
        found = json.loads(json.dumps(recognize(photo)))
        same_areas(found.pop("areas"), known[name].pop("areas"))
        assert found == known[name], name


@pytest.mark.parametrize("name", METERS)
def test_scheduled_readings_are_stored_and_sent_as_before(tmp_path, name, monkeypatch):
    result = json.loads(json.dumps(scheduled_readings(tmp_path, name, monkeypatch)))
    assert result == expected()["scheduled"][name]


def test_the_interface_gets_the_same_answers(tmp_path):
    assert json.loads(json.dumps(through_the_api(tmp_path))) == expected()["api"]


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patch:
        root = Path(folder)
        recorded = {
            "recognition": {name: recognize(photo) for name, photo in photos()},
            "scheduled": {name: scheduled_readings(root, name, patch) for name in METERS},
            "api": through_the_api(root / "api"),
        }
    EXPECTED.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
