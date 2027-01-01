"""A camera that was turned after the reading areas were saved."""

from dataclasses import asdict, replace
from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.config import Settings
from backend.app.imaging import orient
from backend.recognition.proposals import suggest_regions
from backend.simulator.instruments import INSTRUMENTS
from backend.simulator.photo import NORMAL
from tests.camera_fixtures import create_app

METER = INSTRUMENTS["water-dials"]
WHEELS = INSTRUMENTS["water-wheels"]


def photo(turn, instrument=METER):
    return instrument.photograph(instrument.value, replace(NORMAL, turn=turn, seed=turn % 50))


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="test", worker_enabled=False)
    with TestClient(create_app(settings), headers={"Authorization": "Bearer test"}) as client:
        yield client


def upload(client, path, image):
    data = BytesIO()
    image.save(data, "JPEG", quality=92)
    response = client.post(path + "/fixture-image", content=data.getvalue())
    response.raise_for_status()
    return response.json()


def set_up(client, instrument, reference, regions, **orientation):
    device = {
        "name": "Camera",
        "board": "esp32cam-ai-thinker",
        "snapshot_url": "http://192.168.10.1/image.jpg",
    }
    body = {"device": device, "quantity": "water", "name": "Meter"}
    meter = client.post("/api/v1/setup", json=body).raise_for_status().json()["id"]
    path = f"/api/v1/meters/{meter}"
    first = upload(client, path, reference)
    body = {"expected_revision": 0, "reference_capture_id": first["id"], **orientation}
    saved = client.post(
        path + "/profiles", json={**body, "regions": [asdict(region) for region in regions]}
    )
    assert saved.is_success, saved.text
    return meter, path


def placement(client, meter, capture, **params):
    return client.get(
        f"/api/v1/captures/{capture}/alignment-transform",
        params={"meter_id": meter, "revision": 1, **params},
    )


def carried(place, region):
    x, y = region.x + region.width / 2, region.y + region.height / 2
    return np.array(place["matrix"]) @ (x, y, 1)


@pytest.mark.parametrize("turn", [180, 90, -90, 25])
def test_photo_and_areas_follow_a_turned_camera(client, turn):
    regions, _ = suggest_regions(photo(0))
    meter, path = set_up(client, METER, photo(0), regions, auto_register=True)
    taken = upload(client, path, photo(turn))
    assert taken["candidate_value"] == "1234.5678"
    place = placement(client, meter, taken["id"]).json()
    assert abs((place["rotation"] + turn + 180) % 360 - 180) <= 1
    # Nothing needs to be saved.
    assert not placement(client, meter, taken["id"], search=True).json()["review"]
    # Without an explicit orientation, every view shows the photo upright.
    image = Image.open(
        BytesIO(client.get(f"/api/v1/captures/{taken['id']}/image").content)
    ).convert("L")
    assert image.size == (place["width"], place["height"])
    assert image.size == orient(photo(turn), place["rotation"]).size
    fresh, _ = suggest_regions(image.convert("RGB"))
    assert len(fresh) == len(regions)
    for old, new in zip(regions, fresh, strict=True):
        center = (new.x + new.width / 2, new.y + new.height / 2)
        assert np.abs(carried(place, old) - center).max() < 8
    thumbnail = client.get(f"/api/v1/captures/{taken['id']}/thumbnail").content
    width, height = Image.open(BytesIO(thumbnail)).size
    assert width / height == pytest.approx(place["width"] / place["height"], abs=0.02)


def test_mirrored_and_turned_reference(client):
    """The saved orientation stays the basis, also with a mirrored image."""
    source = orient(photo(0), 30, True)
    upright = orient(source, 30, True)
    regions, _ = suggest_regions(upright)
    orientation = {"rotation": 30, "flip_horizontal": True, "auto_register": True}
    meter, path = set_up(client, METER, source, regions, **orientation)
    # Turning the camera also turns the raw photo.
    taken = upload(client, path, source.transpose(Image.Transpose.ROTATE_180))
    place = placement(client, meter, taken["id"]).json()
    assert place["turn"] in (180, -180)
    assert place["rotation"] == -150
    image = Image.open(BytesIO(client.get(f"/api/v1/captures/{taken['id']}/image").content))
    assert image.size == (place["width"], place["height"])
    difference = np.asarray(image.convert("L"), float) - np.asarray(upright.convert("L"), float)
    assert np.abs(difference).mean() < 3


def test_areas_placed_by_hand_are_only_searched_on_request(client):
    regions, _ = suggest_regions(photo(0, WHEELS))
    meter, path = set_up(client, WHEELS, photo(0, WHEELS), regions)
    taken = upload(client, path, photo(180, WHEELS))
    assert taken["candidate_value"] is None
    assert not placement(client, meter, taken["id"]).json()["review"]
    found = placement(client, meter, taken["id"], search=True).json()
    assert found["review"] and abs(found["rotation"]) >= 179
    same = upload(client, path, photo(1, WHEELS))
    assert not placement(client, meter, same["id"], search=True).json()["review"]


def test_fixed_landmarks_do_not_prevent_the_search(client):
    regions, _ = suggest_regions(photo(0, WHEELS))
    marks = [
        replace(regions[0], id=name, label=name, kind="anchor", x=x, y=y, width=50, height=50)
        for name, x, y in (("a", 370, 110), ("b", 600, 190))
    ]
    meter, path = set_up(client, WHEELS, photo(0, WHEELS), [*regions, *marks])
    taken = upload(client, path, photo(180, WHEELS))
    assert placement(client, meter, taken["id"]).status_code == 422
    assert placement(client, meter, taken["id"], search=True).json()["review"]


def test_another_picture_stays_as_it_is(client):
    regions, _ = suggest_regions(photo(0))
    meter, path = set_up(client, METER, photo(0), regions, auto_register=True)
    taken = upload(client, path, Image.new("RGB", (800, 600), "gray"))
    assert taken["candidate_value"] is None
    for search in (False, True):
        assert placement(client, meter, taken["id"], search=search).status_code == 422
    image = client.get(f"/api/v1/captures/{taken['id']}/image").content
    assert Image.open(BytesIO(image)).size == (800, 600)


def section(client):
    return client.get("/api/v1/meters").json()["items"][0]["automatic_view"]


def test_the_angle_and_the_section_survive_a_restart(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="test", worker_enabled=False)
    headers = {"Authorization": "Bearer test"}
    regions, _ = suggest_regions(photo(0))
    view = {"revision": 1, "width": 800, "height": 600, "zoom": 1.2, "x": 3, "y": -4}
    with TestClient(create_app(settings), headers=headers) as client:
        meter, path = set_up(client, METER, photo(0), regions, auto_register=True)
        client.put(path + "/automatic-view", json={**view, "revision": 2}).raise_for_status()
        assert section(client) is None
        client.put(path + "/automatic-view", json=view).raise_for_status()
        turned = upload(client, path, photo(25))
        assert placement(client, meter, turned["id"]).json()["turn"] == -25
    with TestClient(create_app(settings), headers=headers) as client:
        assert section(client) == view
        # Two degrees are within what a measurement can be off.
        nearly = upload(client, path, photo(27))
        assert placement(client, meter, nearly["id"]).json()["turn"] == -25
        # Nearly upside down is shown as upside down, without dark corners.
        moved = upload(client, path, photo(178))
        place = placement(client, meter, moved["id"]).json()
        assert (abs(place["turn"]), place["width"], place["height"]) == (180, 800, 600)


def test_values_of_each_area_in_a_photo(client):
    """The meter page shows them in the photo. Looking at them never changes a result."""
    regions, _ = suggest_regions(photo(0))
    meter, path = set_up(client, METER, photo(0), regions, auto_register=True)
    places = {region.id: region.decimal_place for region in regions}

    def values(capture, revision=1):
        params = {"meter_id": meter, "revision": revision}
        return client.get(f"/api/v1/captures/{capture}/digits", params=params)

    taken = upload(client, path, photo(180))
    digits = values(taken["id"]).json()["digits"]
    assert sum(digit * 10.0 ** places[area] for area, digit in digits.items()) == pytest.approx(
        1234.5678
    )
    # A dial without a visible pointer leaves the other areas readable.
    covered = photo(0)
    dial = next(region for region in regions if region.kind == "dial")
    covered.paste((225, 225, 220), (dial.x, dial.y, dial.x + dial.width, dial.y + dial.height))
    unclear = upload(client, path, covered)
    assert unclear["candidate_value"] is None
    assert values(unclear["id"]).json()["digits"] == {**digits, dial.id: None}
    captures = client.get(path + "/captures").json()["items"]
    assert captures[0] == unclear
    # A photo in which the meter is not found has no values.
    assert values(upload(client, path, Image.new("RGB", covered.size))["id"]).json() == {
        "digits": {}
    }
    assert values(taken["id"], revision=2).status_code == 409
