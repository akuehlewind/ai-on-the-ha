"""Run only in an isolated test container with Mosquitto and its CLI installed."""

import json
import os
import signal
import socket
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.app.main import Settings, create_app


def main(port=1883):
    os.environ.update(METER_HA_ADDON="0")
    with TemporaryDirectory() as root:
        settings = Settings(data_dir=Path(root), api_token="test-token", worker_enabled=True)
        headers = {"Authorization": "Bearer test-token"}
        with TestClient(create_app(settings), headers=headers) as client:
            connection = {
                "enabled": True,
                "host": "127.0.0.1",
                "port": port,
                "username": "",
                "tls": False,
            }
            assert client.post("/api/v1/settings/mqtt/test", json=connection).json()["ok"]
            client.put("/api/v1/settings/mqtt", json=connection).raise_for_status()
            response = client.post(
                "/api/v1/setup",
                json={
                    "name": "Test",
                    "quantity": "water",
                    "device": {
                        "name": "Hall",
                        "snapshot_url": None,
                        "board": "esp32cam-ai-thinker",
                    },
                },
            )
            response.raise_for_status()
            ident = response.json()["id"]
            path = "/api/v1/meters/" + ident
            client.post(
                path + "/baseline-events", json={"value": "7.250", "reason": "Test reading"}
            ).raise_for_status()

            def retained(topic):
                from paho.mqtt.subscribe import simple

                message = simple(topic, hostname="127.0.0.1", port=port, qos=1)
                return json.loads(message.payload)

            discovery = retained(f"homeassistant/sensor/ai_on_the_ha_{ident}/config")
            assert discovery["name"] == "Test"
            assert discovery["unit_of_measurement"] == "m³"
            assert retained(discovery["state_topic"])["value"] == "7.250"
            print("Discovery and confirmed state verified by a new subscriber.")


if __name__ == "__main__":
    with subprocess.Popen(["mosquitto", "-p", "1883"]) as broker:
        try:
            for _ in range(50):
                if broker.poll() is not None:
                    raise RuntimeError("Broker failed to start")
                try:
                    with socket.create_connection(("127.0.0.1", 1883), timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            signal.alarm(45)
            main()
            signal.alarm(0)
        finally:
            broker.terminate()
