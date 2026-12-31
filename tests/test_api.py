import io
from pathlib import Path

from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app.main import Settings
from backend.app.main import create_app as production_app
from tests.camera_fixtures import create_app


def image_bytes(color=(130, 120, 110), size=(64, 32)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


def test_orientation_can_be_saved_before_reading_areas(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device = client.post(
            "/api/v1/devices",
            json={
                "name": "Camera",
                "snapshot_url": "http://192.168.10.1/image.jpg",
                "board": "external-camera",
            },
        ).json()
        meter = client.post(
            "/api/v1/meters",
            json={
                "name": "Water",
                "device_id": device["id"],
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 60,
            },
        ).json()
        path = f"/api/v1/meters/{meter['id']}"
        cap = client.post(path + "/fixture-image", content=image_bytes()).json()
        from test_proposals import _wheel_bank

        sideways = io.BytesIO()
        _wheel_bank(False).transpose(Image.Transpose.ROTATE_90).save(sideways, "JPEG")
        side = client.post(path + "/fixture-image", content=sideways.getvalue()).json()
        detect = path + "/area-suggestions?auto_orient=true"
        oriented = client.post(detect, json={"capture_id": side["id"]}).json()
        assert oriented["orientation"]["rotation"] == 90
        assert len(oriented["regions"]) == 5
        body = {
            "expected_revision": 0,
            "reference_capture_id": cap["id"],
            "regions": [],
            "rotation": 90,
            "flip_horizontal": True,
        }
        response = client.post(path + "/profiles", json=body)
        assert response.status_code == 201, response.json()
        saved = response.json()
        assert saved["revision"] == 1 and saved["regions"] == []
        assert saved["rotation"] == 90 and saved["flip_horizontal"]
        # A saved orientation from another photo is corrected, a fitting one is kept.
        turned = {"capture_id": side["id"], "rotation": 0, "flip_horizontal": True}
        assert client.post(detect, json=turned).json()["orientation"]["rotation"] == 90
        fitting = {"capture_id": side["id"], "rotation": 92}
        assert "orientation" not in client.post(detect, json=fitting).json()
        assert client.get(path + "/profile").json() == saved
        assert client.post(path + "/profiles", json=body).status_code == 409
        photo = client.get(f"/api/v1/captures/{cap['id']}/image")
        assert Image.open(io.BytesIO(photo.content)).size == (32, 64)
        assert client.post(path + "/preview", json={"capture_id": cap["id"]}).status_code == 404
        next_photo = client.post(path + "/fixture-image", content=image_bytes()).json()
        assert next_photo["analysis"] is None
        suggestions = client.post(
            path + "/area-suggestions", json={"capture_id": next_photo["id"], "rotation": 90}
        )
        assert suggestions.status_code == 200
        body["expected_revision"] = 1
        body["regions"] = [
            {
                "id": "digits",
                "label": "Digits",
                "x": 1,
                "y": 1,
                "width": 20,
                "height": 10,
                "kind": "digit",
                "decimal_place": 0,
            }
        ]
        body["confirmed_initial_reading"] = "0"
        response = client.post(path + "/profiles", json=body)
        assert response.status_code == 201, response.json()
        assert response.json()["revision"] == 2
        body["expected_revision"] = 2
        body["regions"] = []
        assert client.post(path + "/profiles", json=body).status_code == 422
        assert client.get(path + "/profile").json() == response.json()
        assert client.post(path + "/preview", json={"capture_id": cap["id"]}).status_code == 200
        first = client.get(path + "/baseline-events").json()
        assert first["total"] == 1
        event = first["items"][0]
        assert (event["value"], event["created_at"], event["capture_id"]) == (
            "0",
            cap["created_at"],
            cap["id"],
        )
        body["regions"] = response.json()["regions"]
        body["confirmed_initial_reading"] = "5"
        assert client.post(path + "/profiles", json=body).status_code == 201
        assert client.get(path + "/baseline-events").json() == first


def test_auth_upload_profile_preview_and_manual_baseline(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/api/v1/system").status_code == 401
        headers = {"Authorization": "Bearer secret"}
        device = client.post(
            "/api/v1/devices",
            headers=headers,
            json={
                "name": "bench",
                "snapshot_url": "http://192.168.10.1/image.jpg",
                "board": "esp32cam-ai-thinker",
            },
        ).json()
        meter = client.post(
            "/api/v1/meters",
            headers=headers,
            json={
                "name": "water",
                "device_id": device["id"],
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 60,
            },
        ).json()
        cap = client.post(
            f"/api/v1/meters/{meter['id']}/fixture-image",
            headers=headers,
            content=image_bytes(),
        ).json()
        profile = client.post(
            f"/api/v1/meters/{meter['id']}/profiles",
            headers=headers,
            json={
                "expected_revision": 0,
                "rotation": 90,
                "flip_horizontal": True,
                "flip_vertical": True,
                "reference_capture_id": cap["id"],
                "regions": [
                    {
                        "id": "digits",
                        "label": "Digits",
                        "x": 2,
                        "y": 43,
                        "width": 20,
                        "height": 10,
                        "kind": "digit",
                        "decimal_place": 0,
                    }
                ],
            },
        ).json()
        proposal_url = f"/api/v1/meters/{meter['id']}/area-suggestions"
        request = {"capture_id": cap["id"], "rotation": 90, "flip_horizontal": True}
        assert client.post(proposal_url, json=request).status_code == 401
        result = client.post(proposal_url, headers=headers, json=request)
        assert result.status_code == 200 and result.json() == {
            "regions": [],
            "uncertain_places": [],
            "readable": False,
        }
        assert (
            client.get(f"/api/v1/meters/{meter['id']}/profile", headers=headers).json() == profile
        )
        assert profile["revision"] == 1 and profile["rotation"] == 90
        assert profile["flip_horizontal"] and profile["flip_vertical"]
        gallery = client.get(f"/api/v1/captures/{cap['id']}/image", headers=headers)
        assert Image.open(io.BytesIO(gallery.content)).size == (32, 64)
        rotated = client.get(f"/api/v1/captures/{cap['id']}/image?rotation=90", headers=headers)
        assert rotated.status_code == 200
        assert Image.open(io.BytesIO(rotated.content)).size == (32, 64)
        preview = client.post(
            f"/api/v1/meters/{meter['id']}/preview", headers=headers, json={"capture_id": cap["id"]}
        ).json()
        assert preview["status"] == "unreadable"
        assert preview["regions"][0]["digit"] is None
        assert preview["profile_revision"] == 1
        assert preview["candidate_value"] is None
        assert preview["regions"][0]["id"] == "digits"
        assert preview["regions"][0]["label"] == "Digits"
        draft = client.post(
            f"/api/v1/meters/{meter['id']}/preview-draft",
            headers=headers,
            json={
                "capture_id": cap["id"],
                "rotation": 90,
                "flip_horizontal": True,
                "flip_vertical": True,
                "regions": profile["regions"],
            },
        )
        assert draft.status_code == 200
        assert draft.json()["regions"] == preview["regions"]
        digital = Image.new("RGB", (100, 160), "white")
        pen = ImageDraw.Draw(digital)
        pen.rectangle((72, 22, 88, 72), fill="black")
        pen.rectangle((72, 90, 88, 138), fill="black")
        jpeg = io.BytesIO()
        digital.save(jpeg, "JPEG")
        draft_capture = client.post(
            f"/api/v1/meters/{meter['id']}/fixture-image",
            headers=headers,
            content=jpeg.getvalue(),
        ).json()
        live = client.post(
            f"/api/v1/meters/{meter['id']}/preview-draft",
            headers=headers,
            json={
                "capture_id": draft_capture["id"],
                "regions": [
                    {
                        **profile["regions"][0],
                        "kind": "segments",
                        "x": 0,
                        "y": 0,
                        "width": 100,
                        "height": 160,
                    }
                ],
            },
        )
        assert live.status_code == 200
        assert live.json()["regions"][0]["digit"] == 1
        assert live.json()["candidate_value"] == "1"
        stored_profile = client.get(f"/api/v1/meters/{meter['id']}/profile", headers=headers).json()
        assert stored_profile["regions"] == profile["regions"]
        assert stored_profile["revision"] == profile["revision"]
        assert preview["regions"][0]["width"] == 20
        assert preview["regions"][0]["height"] == 10
        assert abs(preview["regions"][0]["mean_brightness"] - 120) < 15
        assert {
            "id": "digits",
            "label": "Digits",
            "width": 20,
            "height": 10,
        } == {
            k: v
            for k, v in preview["regions"][0].items()
            if k in ("id", "label", "width", "height")
        }
        assert (
            client.post(
                f"/api/v1/meters/{meter['id']}/profiles",
                headers=headers,
                json={
                    "expected_revision": 0,
                    "reference_capture_id": cap["id"],
                    "regions": profile["regions"],
                    "rotation": profile["rotation"],
                },
            ).status_code
            == 409
        )
        baseline = client.post(
            f"/api/v1/meters/{meter['id']}/baseline-events",
            headers=headers,
            json={"value": "1.230", "reason": "Human verified"},
        ).json()
        assert baseline["value"] == "1.230"
        assert client.get(
            f"/api/v1/captures/{cap['id']}/image", headers=headers
        ).content.startswith(b"\xff\xd8")


def test_validates_camera_allowlist_and_removes_image_upload(tmp_path):
    app = production_app(
        Settings(data_dir=tmp_path, api_token="x", camera_networks=[], worker_enabled=False)
    )
    with TestClient(app) as client:
        h = {"Authorization": "Bearer x"}
        assert (
            client.post(
                "/api/v1/devices",
                headers=h,
                json={
                    "name": "bad",
                    "snapshot_url": "http://example.com/image.jpg",
                    "board": "esp32cam-ai-thinker",
                },
            ).status_code
            == 422
        )
        device = client.post(
            "/api/v1/devices",
            headers=h,
            json={
                "name": "cam",
                "snapshot_url": "http://192.168.1.20/capture",
                "board": "esp32cam-ai-thinker",
            },
        ).json()
        meter = client.post(
            "/api/v1/meters",
            headers=h,
            json={
                "name": "meter",
                "device_id": device["id"],
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 30,
            },
        ).json()
        assert client.post(
            f"/api/v1/meters/{meter['id']}/images",
            headers=h,
            content=image_bytes(),
        ).status_code in (404, 405)
        job = client.post(f"/api/v1/meters/{meter['id']}/capture", headers=h).json()
        assert job["state"] == "queued"


def test_openapi_is_authenticated_and_has_concrete_response_models(tmp_path):
    app = production_app(Settings(data_dir=tmp_path, api_token="x", worker_enabled=False))
    with TestClient(app) as client:
        assert client.get("/api/v1/openapi.json").status_code == 401
        schema = client.get("/api/v1/openapi.json", headers={"Authorization": "Bearer x"}).json()
        assert "/api/v1/meters/{meter_id}/images" not in schema["paths"]
        assert "/api/v1/meters/{meter_id}/fixture-image" not in schema["paths"]
        response_schema = schema["paths"]["/api/v1/devices"]["post"]["responses"]["201"]
        assert response_schema["content"]["application/json"]["schema"]["$ref"].endswith(
            "/DeviceOut"
        )
        assert (
            client.get("/api/v1/system", headers={"Authorization": "Bearer x"}).json()["version"]
            == (Path(__file__).resolve().parents[1] / "VERSION").read_text().strip()
        )


def test_snapshot_allowlist_rejects_non_rfc1918_private_addresses(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="x", worker_enabled=False))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/devices",
            headers={"Authorization": "Bearer x"},
            json={
                "name": "loopback",
                "snapshot_url": "http://127.0.0.1/capture",
                "board": "esp32cam-ai-thinker",
            },
        )
        assert response.status_code == 422


def test_camera_deletion_discards_drafts_and_keeps_shared_images(tmp_path):
    headers = {"Authorization": "Bearer secret"}
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app) as client:

        def setup(name, draft=False):
            response = client.post(
                "/api/v1/setup",
                headers=headers,
                json={
                    "name": name,
                    "draft": draft,
                    "quantity": "water",
                    "device": {"board": "esp32cam-ai-thinker", "snapshot_url": None},
                },
            )
            assert response.status_code == 201
            return response.json()

        abandoned = setup("Abandoned", draft=True)
        target = f"/api/v1/devices/{abandoned['device_id']}"
        keys = tmp_path / "device-keys" / f"{abandoned['device_id']}.json"
        keys.write_text("{}")
        assert (
            client.delete(target, params={"draft_only": True}, headers=headers).status_code == 204
        )
        assert not keys.exists()
        assert (
            client.get(f"/api/v1/meters/{abandoned['id']}/captures", headers=headers).status_code
            == 404
        )

        old = setup("Prior meter", draft=True)
        kept = setup("Other meter")
        target = f"/api/v1/devices/{old['device_id']}"
        assert client.post(f"{target}/finish-setup", headers=headers).status_code == 204
        assert (
            client.delete(target, params={"draft_only": True}, headers=headers).status_code == 409
        )
        captures = []
        for meter in (old, kept):
            response = client.post(
                f"/api/v1/meters/{meter['id']}/fixture-image",
                headers=headers,
                content=image_bytes(),
            )
            assert response.status_code == 201
            captures.append(response.json())
        assert len(list((tmp_path / "artifacts").glob("*.jpg"))) == 1
        assert client.delete(target, headers=headers).status_code == 204
        first, second = [f"/api/v1/captures/{photo['id']}/image" for photo in captures]
        assert client.get(first, headers=headers).status_code == 404
        assert client.get(second, headers=headers).status_code == 200
        assert (
            client.delete(f"/api/v1/devices/{kept['device_id']}", headers=headers).status_code
            == 204
        )
        assert not list((tmp_path / "artifacts").glob("*.jpg"))


def test_replace_meter_camera_preserves_history_and_requires_fresh_calibration(tmp_path):
    from backend.app.store import Store

    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:

        def camera(name, address):
            return client.post(
                "/api/v1/devices",
                json={
                    "name": name,
                    "board": "external-camera",
                    "snapshot_url": address,
                },
            ).json()["id"]

        old_id = camera("Old camera", "http://192.168.10.1/jpeg")
        target_id = camera("Replacement", "http://192.168.10.2/jpeg")
        meter = client.post(
            "/api/v1/meters",
            json={
                "name": "Water",
                "device_id": old_id,
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 60,
            },
        ).json()
        meter_id = meter["id"]
        path = f"/api/v1/meters/{meter_id}"
        old_capture = client.post(path + "/fixture-image", content=image_bytes()).json()
        profile = {
            "expected_revision": 0,
            "reference_capture_id": old_capture["id"],
            "regions": [
                {
                    "id": "digits",
                    "label": "Digits",
                    "x": 1,
                    "y": 1,
                    "width": 20,
                    "height": 10,
                    "kind": "digit",
                    "decimal_place": 0,
                }
            ],
        }
        assert client.post(path + "/profiles", json=profile).json()["revision"] == 1
        baseline = client.post(
            path + "/baseline-events", json={"value": "123", "reason": "Manual"}
        ).json()
        assert client.patch(path, json={"enabled": True}).json()["enabled"]
        job = client.post(path + "/capture", headers={"Idempotency-Key": "old-camera"}).json()
        request = {"expected_device_id": old_id, "device_id": target_id}
        assert client.post(path + "/camera", json=request).status_code == 409
        new_camera = {"name": "New", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        assert (
            client.post(
                path + "/camera",
                json={
                    "expected_device_id": old_id,
                    "device": new_camera,
                },
            ).status_code
            == 409
        )
        assert len(client.get("/api/v1/devices").json()["items"]) == 2
        store = Store(tmp_path / "meter.sqlite3")
        try:
            store.execute("UPDATE jobs SET state='succeeded' WHERE id=?", (job["id"],))
            store.execute(
                "INSERT INTO autonomous_capture_state VALUES(?,?)", (meter_id, "old-frame")
            )
            view = {"revision": 1, "width": 320, "height": 240, "zoom": 1.5, "x": 0, "y": 0}
            client.put(path + "/automatic-view", json=view).raise_for_status()
            assert client.get("/api/v1/meters").json()["items"][0]["automatic_view"] == view
            response = client.post(path + "/camera", json=request)
            assert response.status_code == 200, response.json()
            replaced = response.json()
            assert replaced["automatic_view"] is None
            assert not store.one("SELECT 1 FROM automatic_views")
            assert replaced["id"] == meter_id and replaced["device_id"] == target_id
            assert replaced["baseline_id"] == baseline["id"] and replaced["baseline_value"] == "123"
            assert replaced["interval_seconds"] == 60 and replaced["name"] == meter["name"]
            assert replaced["camera_calibration_required"] and not replaced["enabled"]
            assert replaced["profile_revision"] == 0 and replaced["last_capture_id"] is None
            assert replaced["last_job_state"] is None
            assert (
                store.one("SELECT 1 FROM autonomous_capture_state WHERE meter_id=?", (meter_id,))
                is None
            )
            assert client.get(path + "/profile").status_code == 404
            assert client.patch(path, json={"enabled": True}).status_code == 409
            assert client.post(path + "/profiles", json=profile).status_code == 409
            assert client.post(path + "/camera", json=request).status_code == 409
            assert (
                client.post(
                    path + "/capture", headers={"Idempotency-Key": "old-camera"}
                ).status_code
                == 409
            )
            devices = {d["id"]: d for d in client.get("/api/v1/devices").json()["items"]}
            assert devices[old_id]["assigned_meter_count"] == 0
            assert devices[target_id]["assigned_meter_count"] == 1
            assert client.delete(f"/api/v1/devices/{old_id}").status_code == 204
            history = client.get(path + "/baseline-events").json()["items"]
            assert history[0]["id"] == baseline["id"]
            assert client.get(path + "/captures").json()["items"][0]["current_camera"] is False
            new_capture = client.post(
                path + "/fixture-image", content=image_bytes(color=(45, 50, 60))
            ).json()
            assert new_capture["current_camera"] is True
            profile["reference_capture_id"] = new_capture["id"]
            orientation = client.post(path + "/profiles", json={**profile, "regions": []})
            assert orientation.status_code == 201
            assert orientation.json()["revision"] == 2
            assert client.get("/api/v1/meters").json()["items"][0]["camera_calibration_required"]
            assert client.patch(path, json={"enabled": True}).status_code == 409
            profile["expected_revision"] = 2
            assert client.post(path + "/profiles", json=profile).json()["revision"] == 3
            updated = client.patch(path, json={"enabled": True}).json()
            assert updated["enabled"] and not updated["camera_calibration_required"]
            assert (
                client.post(path + "/preview", json={"capture_id": old_capture["id"]}).status_code
                == 409
            )
            assert (
                client.post(
                    path + "/camera",
                    json={
                        "expected_device_id": target_id,
                        "device": new_camera,
                    },
                ).status_code
                == 200
            )
            final = next(
                m for m in client.get("/api/v1/meters").json()["items"] if m["id"] == meter_id
            )
            assert final["camera_calibration_required"] and not final["enabled"]
            assert final["device_id"] not in {old_id, target_id}
        finally:
            store.close()


def test_create_meter_can_require_an_unassigned_camera(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device = client.post(
            "/api/v1/devices",
            json={
                "name": "Camera",
                "board": "esp32cam-ai-thinker",
                "snapshot_url": None,
            },
        ).json()
        body = {
            "name": "Water",
            "device_id": device["id"],
            "quantity": "water",
            "unit": "m³",
            "interval_seconds": 60,
            "require_unassigned": True,
        }
        assert client.post("/api/v1/meters", json=body).status_code == 201
        assert client.post("/api/v1/meters", json=body).status_code == 409
        del body["require_unassigned"]
        assert client.post("/api/v1/meters", json=body).status_code == 201
        assert client.get("/api/v1/devices").json()["items"][0]["assigned_meter_count"] == 2


def test_generic_meters_accept_custom_units_in_setup_and_creation(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        setup_body = {
            "quantity": "generic",
            "device": {"board": "esp32cam-ai-thinker", "snapshot_url": None},
        }
        default = client.post("/api/v1/setup", json=setup_body)
        assert default.status_code == 201
        assert default.json()["name"] == "Meter"
        assert default.json()["unit"] == "L"
        localized = client.post("/api/v1/setup", json={**setup_body, "language": "de"})
        assert localized.status_code == 201
        assert localized.json()["name"] == "Zähler"
        custom = client.post("/api/v1/setup", json={**setup_body, "unit": "kg/h"})
        assert custom.status_code == 201
        assert custom.json()["unit"] == "kg/h"
        assert custom.json()["quantity"] == "generic"
        assert custom.json()["name"] == "Meter 2"

        create_body = {
            "name": "Custom counter",
            "device_id": custom.json()["device_id"],
            "quantity": "generic",
            "unit": "Stück",
            "interval_seconds": 60,
        }
        another = client.post("/api/v1/meters", json=create_body)
        assert another.status_code == 201
        assert another.json()["unit"] == "Stück"
        assert another.json()["quantity"] == "generic"

        for body, route in [(setup_body, "/api/v1/setup"), (create_body, "/api/v1/meters")]:
            unitless = client.post(route, json={**body, "unit": ""})
            assert unitless.status_code == 201
            assert unitless.json()["unit"] == ""
            assert (
                client.post(route, json={**body, "quantity": "water", "unit": ""}).status_code
                == 422
            )

        for invalid_unit in (" ", "x" * 33, "kg\n", "k\u0000g", "k\u0085g"):
            assert (
                client.post("/api/v1/setup", json={**setup_body, "unit": invalid_unit}).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/meters", json={**create_body, "unit": invalid_unit}
                ).status_code
                == 422
            )

        for quantity in ("water", "energy", "gas"):
            assert (
                client.post(
                    "/api/v1/setup", json={**setup_body, "quantity": quantity, "unit": "kg"}
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/meters", json={**create_body, "quantity": quantity, "unit": "kg"}
                ).status_code
                == 422
            )


def test_unconnected_camera_cannot_add_readings_or_calibrate(tmp_path):
    from backend.app.store import Store

    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    external = {"name": "Camera", "board": "external-camera", "snapshot_url": None}
    setup = {"name": "Water", "quantity": "water", "device": external}
    with TestClient(create_app(settings), headers=headers) as client:
        for path, data in [("/api/v1/devices", external), ("/api/v1/setup", setup)]:
            response = client.post(path, json=data)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "snapshot_required"
        meter = client.post(
            "/api/v1/setup",
            json={
                **setup,
                "device": {**external, "snapshot_url": "http://192.168.10.1/image.jpg"},
            },
        ).json()
        path = f"/api/v1/meters/{meter['id']}"
        cap = client.post(path + "/fixture-image", content=image_bytes()).json()
        client.post(
            path + "/baseline-events", json={"value": "3", "reason": "Manual"}
        ).raise_for_status()

    # Simulate the legacy photo-only camera record from older installations.
    store = Store(tmp_path / "meter.sqlite3")
    store.execute("UPDATE devices SET snapshot_url=NULL WHERE id=?", (meter["device_id"],))
    store.close()
    with TestClient(production_app(settings), headers=headers) as client:
        for suffix in ("/images", "/fixture-image"):
            assert client.post(path + suffix, content=image_bytes()).status_code in (404, 405)
        response = client.post(
            "/api/v1/meters",
            json={
                "name": "Another",
                "quantity": "water",
                "unit": "m³",
                "device_id": meter["device_id"],
                "interval_seconds": 300,
            },
        )
        assert response.status_code == 409
        profile = {
            "expected_revision": 0,
            "reference_capture_id": cap["id"],
            "regions": [
                {
                    "id": "digit",
                    "label": "Digit",
                    "kind": "digit",
                    "decimal_place": 0,
                    "x": 1,
                    "y": 1,
                    "width": 20,
                    "height": 20,
                }
            ],
        }
        for suffix, data in [
            ("/profiles", profile),
            ("/baseline-events", {"value": "4", "reason": "Manual"}),
        ]:
            response = client.post(path + suffix, json=data)
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "snapshot_required"
        history = client.get(path + "/baseline-events").json()["items"]
        assert [event["value"] for event in history] == ["3"]
        assert client.get(path + "/captures").json()["items"][0]["id"] == cap["id"]


def test_deleting_one_meter_keeps_camera_other_meter_and_shared_photo(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="test", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        setup = client.post(
            "/api/v1/setup",
            json={
                "name": "First",
                "quantity": "water",
                "device": {"board": "esp32cam-ai-thinker", "snapshot_url": None},
            },
        )
        setup.raise_for_status()
        meter = setup.json()
        second = client.post(
            "/api/v1/meters",
            json={
                "name": "Second",
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 300,
                "device_id": meter["device_id"],
            },
        )
        second.raise_for_status()
        paths = []
        for meter_id in (meter["id"], second.json()["id"]):
            capture = client.post(f"/api/v1/meters/{meter_id}/fixture-image", content=image_bytes())
            capture.raise_for_status()
            paths.append("/api/v1/captures/" + capture.json()["id"] + "/image")
        target = "/api/v1/meters/" + meter["id"]
        assert client.delete(target).status_code == 204
        assert client.delete(target).status_code == 404
        assert client.get(paths[0]).status_code == 404
        assert client.get(paths[1]).status_code == 200
        device = client.get("/api/v1/devices").json()["items"][0]
        assert device["id"] == meter["device_id"] and device["assigned_meter_count"] == 1
        assert client.delete("/api/v1/meters/" + second.json()["id"]).status_code == 204
        assert client.get("/api/v1/devices").json()["items"][0]["assigned_meter_count"] == 0
        assert not list((tmp_path / "artifacts").glob("*.jpg"))


def test_browsers_check_the_page_again_after_an_update(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))

    @app.get("/page")
    def page():
        return HTMLResponse("<html></html>")

    app.router.routes.insert(0, app.router.routes.pop())
    with TestClient(app) as client:
        assert client.get("/page").headers["Cache-Control"] == "no-cache"
        assert client.get("/api/v1/health").headers["Cache-Control"] == "private, no-store"


def test_files_of_a_previous_interface_load_the_current_one(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app) as client:
        script = client.get("/assets/Setup-previous.js")
        assert script.status_code == 200
        assert script.headers["Content-Type"].startswith("text/javascript")
        assert script.headers["Cache-Control"] == "no-store"
        assert "location.reload()" in script.text
        assert client.get("/assets/Setup-previous.css").status_code == 200
        assert client.get("/assets/missing.png").status_code == 404
        assert client.get("/missing.js").status_code == 404


def test_one_unclear_digit_needs_a_confirmation(tmp_path):
    from backend.app.imaging import encode_jpeg
    from tests.test_layout import camera_photo, meter_face

    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        camera = {
            "name": "Hall",
            "board": "external-camera",
            "snapshot_url": "http://192.168.10.1/image.jpg",
        }
        meter = client.post(
            "/api/v1/setup", json={"name": "Water", "quantity": "water", "device": camera}
        ).json()
        meter = "/api/v1/meters/" + meter["id"]
        capture = client.post(
            meter + "/fixture-image",
            content=encode_jpeg(camera_photo(meter_face())),
        ).json()["id"]
        found = client.post(meter + "/area-suggestions", json={"capture_id": capture}).json()
        # Moving a digit to an empty place of the photo makes it unreadable.
        for region in found["regions"][:2]:
            region.update(x=20 if region is found["regions"][0] else 90, y=20)

        def save(regions, accepted):
            body = {
                "expected_revision": 0,
                "reference_capture_id": capture,
                "regions": regions,
                "accepted_unclear": accepted,
            }
            return client.post(meter + "/profiles", json=body).status_code

        first, second, *others = found["regions"]
        both = [first["id"], second["id"]]
        assert save(found["regions"], both) == 422
        assert save([first, *others], []) == 422
        assert save([first], [first["id"]]) == 422
        assert save([first, *others], [first["id"]]) == 201


def test_the_shown_part_of_a_photo_is_saved_without_a_new_profile(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        camera = {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        meter = client.post(
            "/api/v1/setup", json={"name": "Water", "quantity": "water", "device": camera}
        ).json()
        path = f"/api/v1/meters/{meter['id']}/photo-view"

        def shown():
            return client.get("/api/v1/meters").json()["items"][0]

        assert shown()["photo_view"] is None
        view = {"zoom": 2.5, "x": -30, "y": 12}
        assert client.put(path, json={"photo_view": view}).status_code == 200
        assert shown()["photo_view"] == view
        assert shown()["profile_revision"] == meter["profile_revision"]
        assert client.put(path, json={"photo_view": {**view, "zoom": 9}}).status_code == 422
        # Without a choice the photo is fitted to the meter again.
        assert client.put(path, json={"photo_view": None}).status_code == 200
        assert shown()["photo_view"] is None
        client.put(path, json={"photo_view": view})
        assert client.delete(f"/api/v1/meters/{meter['id']}").status_code == 204
