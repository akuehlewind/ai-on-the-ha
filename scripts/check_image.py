"""Run from stdin inside the built Linux image with networking disabled."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx


@contextmanager
def session(root):
    env = {**os.environ, "METER_DATA_DIR": root, "METER_HA_ADDON": "0", "METER_API_TOKEN": ""}
    server = subprocess.Popen([sys.executable, "scripts/server.py", "--port", "18888"], env=env)
    try:
        with httpx.Client(base_url="http://127.0.0.1:18888", trust_env=False) as client:
            for _ in range(160):
                if server.poll() is not None:
                    raise RuntimeError("Server exited during startup")
                try:
                    if client.get("/health").is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.25)
            else:
                raise TimeoutError("Server did not start")
            assert client.get("/api/v1/system").status_code == 401
            client.headers["Authorization"] = (
                "Bearer " + (Path(root) / "api-token").read_text().strip()
            )
            assert client.get("/api/v1/system").json()["features"]["firmware_build"]
            assert "assets/" in client.get("/").text
            yield client
    finally:
        server.terminate()
        server.wait(timeout=15)


with TemporaryDirectory() as root:
    with session(root) as client:
        response = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {"name": "Hall", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
            },
        )
        response.raise_for_status()
        ident = response.json()["id"]
        client.post(
            f"/api/v1/meters/{ident}/baseline-events",
            json={"value": "12.340", "reason": "Test reading"},
        ).raise_for_status()
    with session(root) as client:
        (meter,) = client.get("/api/v1/meters").json()["items"]
        assert meter["id"] == ident and meter["baseline_value"] == "12.340"
        print("Startup, auth, UI assets and restart with a confirmed reading passed.")
