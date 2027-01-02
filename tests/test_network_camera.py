"""Fetch photos from a network camera over a real HTTP connection."""

import io
import sqlite3
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.main import Settings, create_app


def jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 32), (130, 120, 110)).save(out, "JPEG")
    return out.getvalue()


class CameraHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/login.jpg":
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic")
            self.end_headers()
            return
        self.send_response(200)
        if self.path == "/stream":
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            part = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg() + b"\r\n"
            try:
                while True:
                    self.wfile.write(part * 500)
            except OSError:
                return
        self.send_header("Content-Type", "image/jpeg")
        self.end_headers()
        self.wfile.write(jpeg())


@contextmanager
def network_camera(handler=CameraHandler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize(
    ("path", "error"),
    [
        ("/snapshot.jpg", None),
        ("/login.jpg", "snapshot_failed"),
        ("/stream", "image_too_large"),
    ],
)
def test_photo_from_a_network_camera(tmp_path, path, error):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["127.0.0.1/32"])
    with (
        network_camera() as address,
        TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client,
    ):
        response = client.post(
            "/api/v1/setup",
            json={
                "name": "Water",
                "quantity": "water",
                "device": {
                    "name": "Hall",
                    "board": "external-camera",
                    "snapshot_url": "http://192.168.10.1" + path,
                },
            },
        )
        assert response.status_code == 201, response.json()
        # The API only accepts private network addresses, the test camera runs on loopback.
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            db.execute("UPDATE devices SET snapshot_url=?", (address + path,))
        db.close()
        current = client.post(f"/api/v1/devices/{response.json()['device_id']}/current-photo")
        if error:
            assert current.status_code == 502
            assert current.json()["error"]["code"] == error
        else:
            assert current.content == jpeg()
        job = client.post(f"/api/v1/meters/{response.json()['id']}/capture").json()
        deadline = time.monotonic() + 20
        while job["state"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.05)
            job = client.get("/api/v1/jobs/" + job["id"]).json()
        assert job["error_code"] == error
        if error:
            assert job["state"] == "failed"
            return
        assert job["state"] == "succeeded"
        photo = client.get(f"/api/v1/captures/{job['capture_id']}/image")
        assert photo.content == jpeg()


def test_current_photo_needs_permission_for_an_unknown_address(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["127.0.0.1/32"])
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        device = {
            "name": "Hall",
            "board": "external-camera",
            "snapshot_url": "http://192.168.10.1/snapshot.jpg",
        }
        meter = client.post(
            "/api/v1/setup", json={"name": "Water", "quantity": "water", "device": device}
        ).json()
        current = client.post(f"/api/v1/devices/{meter['device_id']}/current-photo")
        assert current.status_code == 502
        assert current.json()["error"]["code"] == "camera_network_denied"


def test_a_hanging_camera_does_not_delay_the_photo_of_another_one(tmp_path):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["127.0.0.1/32"])
    requested, release = threading.Event(), threading.Event()

    class HangingCamera(CameraHandler):
        def do_GET(self):
            if self.path == "/hanging.jpg":
                requested.set()
                release.wait(20)
            super().do_GET()

    with (
        network_camera(HangingCamera) as address,
        TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client,
    ):
        meters = {}
        for path in ("/hanging.jpg", "/snapshot.jpg"):
            device = {
                "name": path,
                "board": "external-camera",
                "snapshot_url": "http://192.168.10.1" + path,
            }
            response = client.post(
                "/api/v1/setup", json={"name": path, "quantity": "water", "device": device}
            )
            assert response.status_code == 201, response.json()
            meters[path] = response.json()["id"]
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            db.execute("UPDATE devices SET snapshot_url=? || name", (address,))
        db.close()

        def finished(job, seconds):
            deadline = time.monotonic() + seconds
            while job["state"] in {"queued", "running"} and time.monotonic() < deadline:
                time.sleep(0.05)
                job = client.get("/api/v1/jobs/" + job["id"]).json()
            return job

        try:
            hanging = client.post(f"/api/v1/meters/{meters['/hanging.jpg']}/capture").json()
            assert requested.wait(5)
            second = client.post(f"/api/v1/meters/{meters['/hanging.jpg']}/capture").json()
            other = client.post(f"/api/v1/meters/{meters['/snapshot.jpg']}/capture").json()
            assert finished(other, 5)["state"] == "succeeded"
            assert client.get("/api/v1/jobs/" + hanging["id"]).json()["state"] == "running"
            # Photos of the same camera still follow one after the other.
            assert client.get("/api/v1/jobs/" + second["id"]).json()["state"] == "queued"
        finally:
            release.set()
        assert finished(hanging, 10)["state"] == "succeeded"
        assert finished(second, 10)["state"] == "succeeded"
