"""Photos and results that people collect for a few days and send to somebody who helps them."""

import json
import time
import zipfile
from dataclasses import asdict
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import photo_collection
from backend.app.config import Settings
from backend.app.photo_collection import DAY, DAYS, PhotoCollection
from backend.app.store import Store
from backend.recognition.proposals import suggest_regions
from backend.simulator.instruments import INSTRUMENTS
from tests.camera_fixtures import create_app

METER = INSTRUMENTS["water-dials"]
URL = "/api/v1/photo-collection"


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=tmp_path, api_token="test", worker_enabled=False))


@pytest.fixture
def client(app):
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        yield client


def upload(client, path, image):
    data = BytesIO()
    image.save(data, "JPEG", quality=92)
    response = client.post(path + "/fixture-image", content=data.getvalue())
    return response.raise_for_status().json()


def add_meter(client):
    device = {
        "name": "Cellar of a person",
        "board": "esp32cam-ai-thinker",
        "snapshot_url": "http://192.168.10.1/image.jpg",
    }
    body = {"device": device, "quantity": "water", "name": "Flat of a person"}
    meter = client.post("/api/v1/setup", json=body).raise_for_status().json()
    path = f"/api/v1/meters/{meter['id']}"
    photo = METER.photograph(METER.value)
    first = upload(client, path, photo)
    regions = [{**asdict(r), "label": "Name of a person"} for r in suggest_regions(photo)[0]]
    client.post(
        path + "/profiles",
        json={"expected_revision": 0, "reference_capture_id": first["id"], "regions": regions},
    ).raise_for_status()
    return meter, path, photo


def download(client):
    ticket = client.post(URL + "/download").raise_for_status().json()["ticket"]
    # A link in the browser carries no key.
    response = client.get(f"{URL}/download/{ticket}", headers={"Authorization": ""})
    assert response.headers["content-disposition"].endswith('"meter-diagnostics.zip"')
    return zipfile.ZipFile(BytesIO(response.raise_for_status().content))


def test_the_file_explains_every_photo_without_naming_anybody(client):
    _, path, photo = add_meter(client)
    assert client.get(URL).json()["active"] is False
    upload(client, path, photo)
    assert client.get(URL).json()["photo_count"] == 0

    assert client.put(URL, json={"active": True}).json()["active"] is True
    upload(client, path, photo)
    upload(client, path, Image.new("RGB", photo.size))
    status = client.get(URL).json()
    # The second photo came right after the first one. Only its result is noted.
    assert status["photo_count"] == 1
    assert status["photo_bytes"] > 0
    assert status["full"] is False

    archive = download(client)
    assert archive.testzip() is None
    folder = "meter-1-water/"
    results = [json.loads(line) for line in archive.read(folder + "results.jsonl").splitlines()]
    assert [bool(result["photo"]) for result in results] == [True, False]
    assert results[0]["value"] == str(METER.value)
    assert len(results[0]["areas"]) == len(suggest_regions(photo)[0])
    assert results[1]["value"] is None
    assert results[1]["reason"]
    assert Image.open(BytesIO(archive.read(folder + results[0]["photo"]))).size == photo.size
    about = json.loads(archive.read(folder + "meter.json"))
    assert about["camera"]["board"] == "esp32cam-ai-thinker"
    assert about["areas"][0]["regions"][0]["decimal_place"] is not None
    assert folder + "reference-1.jpg" in archive.namelist()
    assert json.loads(archive.read("diagnostics.json"))["app_version"]
    assert "serial number" in archive.read("README.txt").decode()
    text = b"".join(archive.read(n) for n in archive.namelist() if not n.endswith(".jpg"))
    assert b"person" not in text
    assert b"192.168" not in text


def test_a_download_needs_a_fresh_ticket_and_the_rest_needs_the_key(client, monkeypatch):
    assert client.get(URL + "/download/guess").status_code == 404
    for method, path in (("GET", ""), ("PUT", ""), ("DELETE", ""), ("POST", "/download")):
        answer = client.request(method, URL + path, headers={"Authorization": ""}, json={})
        assert answer.status_code == 401
    ticket = client.post(URL + "/download").json()["ticket"]
    later = time.monotonic() + 301
    monkeypatch.setattr("backend.app.api.monotonic", lambda: later)
    assert client.get(f"{URL}/download/{ticket}").status_code == 404
    client.post(URL + "/download").raise_for_status()


@pytest.mark.parametrize("whole_camera", [False, True])
def test_a_deleted_meter_leaves_no_photos_behind(client, tmp_path, whole_camera):
    meter, path, photo = add_meter(client)
    client.put(URL, json={"active": True})
    upload(client, path, photo)
    folder = tmp_path / "photo-collection" / meter["id"]
    assert folder.is_dir()
    target = f"/api/v1/devices/{meter['device_id']}" if whole_camera else path
    client.delete(target).raise_for_status()
    assert not folder.exists()
    assert client.get(URL).json()["photo_count"] == 0


def test_photos_can_be_deleted_while_the_collection_goes_on(client):
    _, path, photo = add_meter(client)
    client.put(URL, json={"active": True})
    upload(client, path, photo)
    status = client.delete(URL).json()
    assert (status["active"], status["photo_count"], status["photo_bytes"]) == (True, 0, 0)
    upload(client, path, photo)
    assert client.get(URL).json()["photo_count"] == 1


def test_a_failed_collection_does_not_lose_the_photo(client, monkeypatch):
    _, path, photo = add_meter(client)
    client.put(URL, json={"active": True})
    monkeypatch.setattr(PhotoCollection, "add", lambda *_: (_ for _ in ()).throw(OSError("full")))
    assert upload(client, path, photo)["id"]


@pytest.fixture
def collection(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    store.execute("INSERT INTO devices VALUES('d','Camera',NULL,'board','now')")
    store.execute(
        "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) "
        "VALUES('m','Meter','d','water','m³',30)"
    )
    yield PhotoCollection(store, tmp_path / "photo-collection", tmp_path / "artifacts")
    store.close()


def add(collection, accepted=False):
    capture = collection.store.add_capture("m", 1, 1, "x", "snapshot", "x.jpg")
    if accepted:
        event = capture["id"]
        collection.store.execute(
            "INSERT INTO baseline_events VALUES(?,'m','1','r','now')", (event,)
        )
        collection.store.execute("INSERT INTO reading_reviews VALUES(?,?,1,'1')", (event, event))
    collection.add(capture, b"photo", None)


def test_photos_without_a_reading_are_kept_more_often(collection, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(photo_collection.time, "monotonic", lambda: clock[0])
    collection.switch(True)
    counts = []
    for accepted in (True, False):
        before = collection.count
        for _ in range(61):
            add(collection, accepted)
            clock[0] += 60
        counts.append(collection.count - before)
    assert counts == [3, 7]
    lines = (collection.folder / "m" / "results.jsonl").read_text().splitlines()
    assert len(lines) == 122


def test_the_collection_ends_by_itself_and_is_forgotten_later(collection, monkeypatch):
    start = time.time()
    collection.switch(True)
    until = collection.until
    collection.switch(True)
    assert collection.until == until
    add(collection)
    again = PhotoCollection(collection.store, collection.folder, collection.artifacts)
    assert (again.until, again.count, again.bytes) == (until, 1, collection.bytes)

    monkeypatch.setattr(photo_collection.time, "time", lambda: start + DAYS * DAY + 60)
    add(collection)
    status = collection.status()
    assert (status["active"], status["until"], status["photo_count"]) == (False, None, 1)
    assert status["deleted_at"]
    collection.expire()
    assert collection.count == 1
    monkeypatch.setattr(photo_collection.time, "time", lambda: start + 2 * DAYS * DAY + 60)
    collection.expire()
    assert collection.count == 0


def test_switching_off_early_keeps_the_photos_for_the_download(collection):
    collection.switch(True)
    add(collection)
    collection.switch(False)
    collection.expire()
    status = collection.status()
    assert (status["active"], status["photo_count"]) == (False, 1)
    assert photo_collection._stamp(time.time() + 6 * DAY) < status["deleted_at"]


def test_a_full_disk_or_collection_takes_no_more_photos(collection, monkeypatch):
    collection.switch(True)
    monkeypatch.setattr(photo_collection, "MAX_BYTES", 10)
    add(collection)
    add(collection)
    assert collection.status()["full"] is True
    assert len((collection.folder / "m" / "results.jsonl").read_text().splitlines()) == 1


def test_damaged_settings_and_missing_files_are_harmless(collection):
    collection.switch(True)
    add(collection)
    (collection.folder / "state.json").write_text("{")
    again = PhotoCollection(collection.store, collection.folder, collection.artifacts)
    assert again.status()["active"] is False
    # A capture that is already gone, and a photo that disappears during the download.
    collection.add({"id": "gone", "meter_id": "m"}, b"x", None)
    pieces = collection.archive({})
    first = next(pieces)
    for path in (collection.folder / "m").glob("*.jpg"):
        path.unlink()
    archive = zipfile.ZipFile(BytesIO(first + b"".join(pieces)))
    assert archive.testzip() is None
    assert not [name for name in archive.namelist() if name.endswith(".jpg")]
