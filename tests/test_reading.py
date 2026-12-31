from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from backend.app.main import Settings
from tests.camera_fixtures import create_app


def register(client, quantity="water", unit="m³"):
    meter = client.post(
        "/api/v1/setup",
        json={
            "name": "Main",
            "quantity": quantity,
            "unit": unit,
            "device": {
                "name": "Hall",
                "snapshot_url": "http://192.168.10.1/image.jpg",
                "board": "esp32cam-ai-thinker",
            },
        },
    ).json()
    return "/api/v1/meters/" + meter["id"]


def upload(client, path, text):
    image = Image.new("RGB", (80, 56), "white")
    for i, digit in enumerate(text):
        ImageDraw.Draw(image).text(
            (12 + 40 * i, 7), digit, fill="black", font=ImageFont.load_default(size=38)
        )
    stream = BytesIO()
    image.save(stream, "JPEG", quality=95)
    return client.post(path + "/fixture-image", content=stream.getvalue()).json()["id"]


def test_teaching_is_local_to_meter_and_profile_and_survives_restart(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    with TestClient(create_app(settings), headers=headers) as client:
        path = register(client)
        first = upload(client, path, "27")
        profile = {
            "reference_capture_id": first,
            "expected_revision": 0,
            "regions": [
                dict(
                    id=name,
                    label=name,
                    x=40 * i,
                    y=0,
                    width=40,
                    height=56,
                    kind="digit",
                    decimal_place=-i,
                )
                for i, name in enumerate(("units", "tenths"))
            ],
        }
        assert client.post(path + "/profiles", json=profile).json()["revision"] == 1
        example = {"capture_id": first, "revision": 1, "region_id": "units", "digit": 2}
        foreign = upload(client, register(client), "72")
        assert (
            client.put(path + "/examples", json={**example, "capture_id": foreign}).status_code
            == 422
        )
        assert client.post(path + "/preview", json={"capture_id": foreign}).status_code == 422
        assert client.put(path + "/examples", json=example).status_code == 204
        assert (
            client.put(
                path + "/examples", json={**example, "region_id": "tenths", "digit": 7}
            ).status_code
            == 204
        )
        result = client.post(path + "/preview", json={"capture_id": first}).json()
        assert result["candidate_value"] == "2.7"
        assert [r["example"] for r in result["regions"]] == [2, 7]
    with TestClient(create_app(settings), headers=headers) as client:
        second = upload(client, path, "72")

        def check():
            return client.post(path + "/preview", json={"capture_id": second}).json()

        result = check()
        assert result["status"] == "needs_review"
        assert result["candidate_value"] == "7.2"
        assert all(r["example"] is None for r in result["regions"])
        assert client.get(path + "/baseline-events").json()["items"] == []
        assert client.put(path + "/examples", json={**example, "digit": None}).status_code == 204
        assert check()["learned_digits"] == [7]
        assert (
            client.post(path + "/profiles", json={**profile, "expected_revision": 1}).json()[
                "revision"
            ]
            == 2
        )
        assert client.put(path + "/examples", json=example).status_code == 409
        assert check()["learned_digits"] == []
        assert check()["candidate_value"] == "7.2"


def test_mixed_display_and_dial_require_unique_consecutive_places(tmp_path):
    image = Image.new("RGB", (261, 161), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((72, 22, 86, 66), fill="black")
    draw.rectangle((72, 94, 86, 138), fill="black")
    draw.line((180, 80, 249, 80), fill=(220, 20, 25), width=5)
    stream = BytesIO()
    image.save(stream, "JPEG", quality=95)
    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        path = register(client)
        capture = client.post(path + "/fixture-image", content=stream.getvalue()).json()["id"]
        for revision, place in enumerate((-1, 0, -2)):
            regions = [
                dict(
                    id="cell",
                    label="Cell",
                    kind="segments",
                    x=0,
                    y=0,
                    width=100,
                    height=160,
                    decimal_place=0,
                ),
                dict(
                    id="dial",
                    label="Dial",
                    kind="dial",
                    x=100,
                    y=0,
                    width=161,
                    height=161,
                    decimal_place=place,
                ),
            ]
            response = client.post(
                path + "/profiles",
                json={
                    "reference_capture_id": capture,
                    "expected_revision": revision,
                    "regions": regions,
                },
            )
            response.raise_for_status()
            result = client.post(path + "/preview", json={"capture_id": capture}).json()
            assert [r["digit"] for r in result["regions"]] == [1, 2]
            assert result["candidate_value"] == ("1.2" if place == -1 else None)
            assert not any(r["can_label"] for r in result["regions"])


def test_automatic_estimates_and_review_audit(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    with TestClient(create_app(settings), headers=headers) as client:
        path = register(client)
        first = upload(client, path, "27")
        profile = {
            "reference_capture_id": first,
            "expected_revision": 0,
            "regions": [
                dict(
                    id="units",
                    label="Units",
                    x=0,
                    y=0,
                    width=40,
                    height=56,
                    kind="digit",
                    decimal_place=0,
                )
            ],
        }
        client.post(path + "/profiles", json=profile).raise_for_status()
        client.put(
            path + "/examples",
            json={"capture_id": first, "region_id": "units", "revision": 1, "digit": 2},
        ).raise_for_status()
        second = upload(client, path, "28")
        history = client.get(path + "/captures").json()["items"]
        assert history[0]["id"] == second
        assert history[0]["candidate_value"] == "2"
        assert history[0]["analysis"] == "needs_review"
        assert client.get(path + "/baseline-events").json()["items"] == []
        source = {"capture_id": second, "candidate": "2", "revision": 1}
        confirmation = {"review": source, "value": "3", "reason": "Corrected from photo"}
        assert (
            client.post(register(client) + "/baseline-events", json=confirmation).status_code == 409
        )
        stale = {**confirmation, "review": {**source, "candidate": "4"}}
        assert client.post(path + "/baseline-events", json=stale).status_code == 409
        assert not client.get(path + "/baseline-events").json()["items"]
        client.post(path + "/baseline-events", json=confirmation).raise_for_status()
        assert client.post(path + "/baseline-events", json=confirmation).status_code == 409
    with TestClient(create_app(settings), headers=headers) as client:
        audited = client.get(path + "/baseline-events").json()["items"]
        assert len(audited) == 1 and audited[0]["candidate"] == "2"
        assert audited[0]["capture_id"] == second and audited[0]["value"] == "3"
        checked = client.get(path + "/captures").json()["items"][0]
        assert checked["analysis"] == "confirmed" and checked["confirmed_value"] == "3"
        assert client.get("/api/v1/storage").json()["capture_count"] == 2


@pytest.mark.parametrize(
    ("quantity", "unit"), [("water", "m³"), ("generic", "cycles"), ("generic", "")]
)
def test_scheduled_readings_keep_the_last_valid_value_and_exclude_corrections(
    tmp_path, quantity, unit
):
    import hashlib
    from datetime import UTC, datetime, timedelta

    from backend.app.analysis_store import AnalysisStore
    from backend.app.store import Store

    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    with TestClient(create_app(settings), headers=headers) as client:
        path = register(client, quantity, unit)
        meter_id = path.rsplit("/", 1)[-1]
        reference = upload(client, path, "27")
        client.post(
            path + "/profiles",
            json={
                "reference_capture_id": reference,
                "expected_revision": 0,
                "regions": [
                    dict(
                        id="units",
                        label="Units",
                        x=0,
                        y=0,
                        width=40,
                        height=56,
                        kind="digit",
                        decimal_place=0,
                    )
                ],
            },
        ).raise_for_status()
        client.put(
            path + "/examples",
            json={"capture_id": reference, "region_id": "units", "revision": 1, "digit": 2},
        ).raise_for_status()
        next_photo = upload(client, path, "72")
        client.put(
            path + "/examples",
            json={"capture_id": next_photo, "region_id": "units", "revision": 1, "digit": 7},
        ).raise_for_status()
        assert client.patch(path, json={"max_increase_per_hour": "0"}).status_code == 422
        assert (
            client.patch(path, json={"max_increase_per_hour": "10"}).json()["max_increase_per_hour"]
            == "10"
        )

        store = Store(tmp_path / "meter.sqlite3")
        try:
            analysis = AnalysisStore(store, tmp_path / "artifacts")
            start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
            # Shortly after midnight, the valid change belongs to the day before.
            usage = f"{path}/usage?on={(start + timedelta(minutes=60)).date()}"

            def read_snapshot(photo_id, minutes):
                jpeg = client.get("/api/v1/captures/" + photo_id + "/image").content
                digest = hashlib.sha256(jpeg).hexdigest()
                cap = store.add_capture(meter_id, 80, 56, digest, "snapshot", digest + ".jpg")
                # As the app stores it. Quarters of an hour are found by comparing text.
                stamp = f"{start + timedelta(minutes=minutes):%Y-%m-%dT%H:%M:%SZ}"
                store.execute("UPDATE captures SET created_at=? WHERE id=?", (stamp, cap["id"]))
                analysis.evaluate_snapshot(meter_id, cap["id"])
                return next(
                    item
                    for item in client.get(path + "/captures").json()["items"]
                    if item["id"] == cap["id"]
                )

            # Nothing is known yet, so three photos have to agree.
            for minutes in (-10, -5):
                assert read_snapshot(reference, minutes)["analysis"] == "invalid"
            assert read_snapshot(reference, 0)["confirmed_value"] == "2"
            rejected = read_snapshot(next_photo, 1)
            assert rejected["analysis"] == "invalid"
            assert rejected["confirmed_value"] is None
            client.post(path + "/preview", json={"capture_id": rejected["id"]}).raise_for_status()
            assert (
                next(
                    item
                    for item in client.get(path + "/captures").json()["items"]
                    if item["id"] == rejected["id"]
                )["analysis"]
                == "invalid"
            )
            assert client.get("/api/v1/meters").json()["items"][0]["baseline_value"] == "2"

            assert read_snapshot(reference, 2)["confirmed_value"] == "2"
            # Such a large step is only believed after three photos.
            for minutes in (50, 55):
                assert read_snapshot(next_photo, minutes)["analysis"] == "invalid"
            assert read_snapshot(next_photo, 60)["confirmed_value"] == "7"
            assert read_snapshot(reference, 61)["analysis"] == "invalid"
            before = client.get("/api/v1/meters").json()["items"][0]
            assert before["unit"] == unit
            assert before["baseline_value"] == "7"
            assert before["latest_analysis"] == "invalid"
            assert client.get(usage).json()["amount"] == "5"
            correction = {"value": "9", "reason": "Correction", "reset_series": True}
            assert client.post(path + "/baseline-events", json=correction).status_code == 409
            client.post(
                path + "/baseline-events",
                json={**correction, "expected_baseline_id": before["baseline_id"]},
            ).raise_for_status()
            assert client.get(usage).json()["amount"] == "5"
            assert client.get("/api/v1/meters").json()["items"][0]["baseline_value"] == "9"
            listing = client.get(path + "/baseline-events?limit=1&offset=1").json()
            assert listing["total"] == 3
            old = listing["items"][0]
            assert old["value"] == "7"
            foreign = register(client)
            assert client.delete(foreign + "/baseline-events/" + old["id"]).status_code == 404
            target = path + "/baseline-events/" + old["id"]
            edit = client.patch(target, json={"value": "8"})
            assert edit.json()["candidate"] == "7"
            assert client.get(usage).json()["amount"] == "6"
            assert (
                next(
                    meter
                    for meter in client.get("/api/v1/meters").json()["items"]
                    if meter["id"] == meter_id
                )["baseline_value"]
                == "9"
            )

            latest = client.get(path + "/baseline-events?limit=1").json()["items"][0]
            assert client.delete(path + "/baseline-events/" + latest["id"]).status_code == 204
            assert (
                next(
                    meter
                    for meter in client.get("/api/v1/meters").json()["items"]
                    if meter["id"] == meter_id
                )["baseline_value"]
                == "8"
            )
            assert client.delete(target).status_code == 204
            photo = next(
                capture
                for capture in client.get(path + "/captures").json()["items"]
                if capture["id"] == old["capture_id"]
            )
            assert photo["confirmed_value"] is None
            assert (
                next(
                    meter
                    for meter in client.get("/api/v1/meters").json()["items"]
                    if meter["id"] == meter_id
                )["baseline_value"]
                == "2"
            )
        finally:
            store.db.close()
