from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from random import Random

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app.main import Settings
from backend.recognition.alignment import AlignmentError, Area, align
from backend.recognition.analysis import Frame, analyze, plausibility
from tests.camera_fixtures import create_app

A = Area("a", "A", 15, 15, 20, 20, "anchor", 0)
B = replace(A, id="b", label="B", x=145)
D = Area("d", "D", 64, 40, 40, 56, "digit", 0)
AREAS = (A, B, D)


def scene():
    image = Image.new("L", (180, 110), 255)
    for n, a in enumerate((A, B)):
        image.paste(Image.frombytes("L", (20, 20), Random(n).randbytes(400)), a.box())
    ImageDraw.Draw(image).rectangle((77, 50, 87, 87), fill=0)
    return image


def move(image, x, y):
    output = Image.new("L", image.size, 255)
    output.paste(image, (x, y))
    return output


@pytest.mark.parametrize("x,y", [(0, 0), (-12, 12), (12, -12), (4, 7)])
def test_translation(x, y):
    ref = scene()
    assert align(ref, move(ref, x, y), AREAS) == (x, y)


def test_refuse_bad_geometry_flat_marks_and_rotation():
    ref = scene()
    for areas in [
        (A, D),
        (A, B),
        (A, B, replace(D, x=20, y=23)),
        (A, replace(B, x=37), D),
        (replace(A, width=10), B, D),
        (A, B, replace(D, x=-1)),
        (replace(A, y=60), B, D),
    ]:
        with pytest.raises(AlignmentError):
            align(ref, ref, areas)
    for photo in [ref.rotate(5), move(ref, 13, 0), ref.resize((120, 100))]:
        with pytest.raises(AlignmentError):
            align(ref, photo, AREAS)
    skew = ref.copy()
    skew.paste(ref.crop(B.box()), B.box(5, 0))
    with pytest.raises(AlignmentError, match="rotation"):
        align(ref, skew, AREAS)
    with pytest.raises(AlignmentError, match="outside"):
        align(ref, move(ref, -5, 0), (A, B, replace(D, x=0)))


def test_ambiguous_repeat_and_edge():
    ref = scene()
    ref.paste("black", (0, 15, 35, 25))
    ref.paste("white", (0, 25, 35, 35))
    with pytest.raises(AlignmentError, match="ambiguous"):
        align(ref, ref, (replace(A, x=0), B, D))


def test_decimal_sequence_warnings():
    ref = scene()
    now = datetime.now(UTC)
    frame = Frame("m", "c", 1, AREAS, ref, ref, (), now, Decimal("1.234567"), now)
    assert plausibility(frame, Decimal("1.234566")) == ("out_of_order", "counter_decreased")
    assert plausibility(replace(frame, captured_at=now + timedelta(days=2)), Decimal(2)) == (
        "gap_requires_confirmation",
    )
    assert plausibility(replace(frame, captured_at=now + timedelta(days=1)), Decimal(2)) == ()
    with pytest.raises(ValueError, match="Unsupported"):
        analyze(replace(frame, areas=(replace(D, kind="other"),)))


def test_uploaded_photo_preview_teaching_and_crops_share_alignment(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        device = {
            "name": "Test",
            "board": "esp32cam-ai-thinker",
            "snapshot_url": "http://192.168.10.1/image.jpg",
        }
        meter = client.post(
            "/api/v1/setup", json={"device": device, "quantity": "water", "name": "Meter"}
        ).json()
        path = "/api/v1/meters/" + meter["id"]

        def upload(photo):
            buf = BytesIO()
            photo.save(buf, "JPEG", quality=98)
            return client.post(path + "/fixture-image", content=buf.getvalue()).json()

        reference = upload(scene())
        profile = dict(
            expected_revision=0,
            reference_capture_id=reference["id"],
            regions=[asdict(a) for a in AREAS],
        )
        assert (
            client.post(
                path + "/profiles", json={**profile, "regions": profile["regions"][:2]}
            ).status_code
            == 422
        )
        client.post(path + "/profiles", json=profile).raise_for_status()
        first = upload(move(scene(), -6, 5))
        example = dict(capture_id=first["id"], region_id="d", revision=1, digit=1)
        client.put(path + "/examples", json=example).raise_for_status()
        next_photo = upload(move(scene(), 10, -7))
        assert next_photo["candidate_value"] == "1"
        request = {"capture_id": next_photo["id"]}
        preview = client.post(path + "/preview", json=request).json()
        assert (preview["dx"], preview["dy"]) == (10, -7)
        assert preview["warnings"] == ["baseline_required"]
        params = {"meter_id": meter["id"], "revision": 1}
        image_path = "/api/v1/captures/" + next_photo["id"] + "/aligned-image"
        transform_path = image_path.replace("aligned-image", "alignment-transform")
        transform = client.get(transform_path, params=params)
        transform.raise_for_status()
        assert transform.json() == {
            "rotation": 0,
            "turn": 0,
            "width": 180,
            "height": 110,
            "saved_width": 180,
            "saved_height": 110,
            "matrix": [[1, 0, 10], [0, 1, -7]],
            "review": False,
        }
        assert client.get(transform_path, params={**params, "revision": 2}).status_code == 409
        result = client.get(image_path, params=params)
        result.raise_for_status()
        aligned = Image.open(BytesIO(result.content)).convert("L")
        assert aligned.size == scene().size
        assert aligned.getpixel((79, 74)) < 30 and aligned.getpixel((92, 74)) > 220
        assert client.get(image_path, params={**params, "revision": 2}).status_code == 409
        crop = client.get(path + "/regions/d/image", params=request)
        assert Image.open(BytesIO(crop.content)).size == (40, 56)
        assert client.get(path + "/regions/other/image", params=request).status_code == 404
        assert client.get("/api/v1/captures/" + first["id"] + "/thumbnail").is_success
        failed = upload(move(scene(), 16, 0))
        assert failed["analysis"] == "unreadable" and failed["candidate_value"] is None
        bad = {"capture_id": failed["id"]}
        assert (
            client.get(
                "/api/v1/captures/" + failed["id"] + "/aligned-image", params=params
            ).status_code
            == 422
        )
        assert client.get(transform_path, params=params).is_success
        assert (
            client.get(
                transform_path.replace(next_photo["id"], failed["id"]), params=params
            ).status_code
            == 422
        )
        assert client.get(path + "/regions/d/image", params=bad).status_code == 422
        assert client.put(path + "/examples", json={**example, **bad}).status_code == 422
        assert upload(scene().resize((90, 55)))["analysis"] == "incompatible"
        assert not client.get(path + "/baseline-events").json()["items"]


def test_low_resolution_and_uncertain_segments_are_rejected():
    from backend.recognition.dial import read_dial
    from backend.recognition.segments import read_segments
    from backend.recognition.templates import signature

    tiny = Image.new("L", (1, 10))
    assert signature(tiny) is None
    assert read_dial(tiny, 0, True) is None
    assert read_segments(tiny) is None
    assert read_dial(Image.new("RGB", (150, 30)), 0, True) is None
    uncertain = Image.new("L", (100, 100), 255)
    uncertain.paste(175, (30, 8, 70, 16))
    assert read_segments(uncertain) is None


def test_analysis_repository_rejects_stale_results_and_missing_inputs(tmp_path):
    from backend.app.analysis_store import AnalysisError, AnalysisStore
    from backend.app.store import Store
    from backend.recognition.analysis import analyze

    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        device = {
            "name": "Test",
            "board": "esp32cam-ai-thinker",
            "snapshot_url": "http://192.168.10.1/image.jpg",
        }
        meter = client.post(
            "/api/v1/setup", json={"device": device, "quantity": "water", "name": "Meter"}
        ).json()
        path = "/api/v1/meters/" + meter["id"]
        buf = BytesIO()
        scene().save(buf, "JPEG")
        cap = client.post(path + "/fixture-image", content=buf.getvalue()).json()
        assert client.post(path + "/preview", json={"capture_id": cap["id"]}).status_code == 404
        profile = dict(expected_revision=0, reference_capture_id=cap["id"], regions=[asdict(D)])
        client.post(path + "/profiles", json=profile).raise_for_status()
        store = Store(tmp_path / "meter.sqlite3")
        try:
            adapter = AnalysisStore(store, tmp_path / "artifacts")
            for mid, cid in [("missing", cap["id"]), (meter["id"], "missing")]:
                with pytest.raises(AnalysisError, match="not found"):
                    adapter.load(mid, cid)
            frame = adapter.load(meter["id"], cap["id"])
            result = analyze(frame)
            example = dict(capture_id=cap["id"], region_id="d", revision=1, digit=1)
            client.put(path + "/examples", json=example).raise_for_status()
            with pytest.raises(AnalysisError, match="changed"):
                adapter.save(frame, result)
            artifact = tmp_path / "artifacts" / (cap["sha256"] + ".jpg")
            artifact.write_bytes(b"corrupt")
            with pytest.raises(AnalysisError, match="damaged"):
                adapter.load(meter["id"], cap["id"])
            artifact.unlink()
            with pytest.raises(AnalysisError, match="missing"):
                adapter.load(meter["id"], cap["id"])
        finally:
            store.db.close()


def test_automatic_alignment_measures_changed_digits_after_camera_moves():
    from backend.recognition.alignment import registered_photo
    from backend.recognition.dial import read_dial
    from backend.recognition.templates import read_printed_digit
    from tests.test_dial import dial
    from tests.test_templates import glyph

    rng = Random(42)
    reference = Image.new("RGB", (500, 430), "white")
    pen = ImageDraw.Draw(reference)
    for _ in range(310):
        pen.text((rng.randrange(499), rng.randrange(429)), chr(rng.randrange(66, 91)), fill="gray")
    wheel = Area("wheel", "wheel", 160, 70, 40, 56, "digit", 0)
    pointer = Area("pointer", "pointer", 200, 180, 161, 161, "dial", -1)
    reference.paste(glyph("5"), wheel.box())
    reference.paste(dial(113), pointer.box())
    photo = reference.copy()
    photo.paste(glyph("2"), wheel.box())
    photo.paste(dial(228), pointer.box())
    photo = photo.rotate(8, translate=(24, -19), resample=Image.Resampling.BICUBIC)
    registered = registered_photo(reference, photo, (wheel, pointer))
    assert read_printed_digit(registered.crop(wheel.box())) == 2
    assert read_dial(registered.crop(pointer.box()), 0, True) == 6
    with pytest.raises(AlignmentError):
        registered_photo(reference, Image.new("RGB", reference.size), (wheel, pointer))
    # Cropping away a region, changing scale beyond the supported range, or
    # matching only a tiny patch must not approve an image.
    with pytest.raises(AlignmentError, match="outside"):
        registered_photo(reference, reference.rotate(0, translate=(-230, 0)), (wheel, pointer))
    large = reference.resize((1000, 860)).crop((250, 215, 750, 645))
    with pytest.raises(AlignmentError):
        registered_photo(reference, large, (wheel, pointer))
    small = Image.new("RGB", reference.size, "white")
    small.paste(reference.crop((10, 10, 75, 75)), (10, 10))
    with pytest.raises(AlignmentError):
        registered_photo(small, small.copy(), (wheel, pointer))


def test_registered_wheels_follow_fixed_marks_without_changing_their_areas():
    import numpy as np

    from backend.recognition.alignment import registered_photo, registration_transform

    ref = Image.frombytes("L", (320, 240), Random(19).randbytes(320 * 240))
    area = replace(D, x=125, y=86)
    shifted = move(ref, 14, -8)
    matrix = registration_transform(ref, shifted, (area,), force=True)
    assert matrix is not None
    assert matrix @ [125, 86, 1] == pytest.approx([139, 78], abs=0.3)
    result = registered_photo(ref, shifted, (area,), force=True).convert("L")
    assert (
        np.corrcoef(
            np.asarray(result.crop(area.box())).ravel(), np.asarray(ref.crop(area.box())).ravel()
        )[0, 1]
        > 0.95
    )
    with pytest.raises(AlignmentError):
        registered_photo(ref, Image.new("L", ref.size), (area,), force=True)
