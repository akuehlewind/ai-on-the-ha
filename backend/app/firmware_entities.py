"""Camera firmware as update entities in Home Assistant, through MQTT Discovery."""

import json
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from . import mqtt

logger = logging.getLogger(__name__)

RELEASE_URL = "https://github.com/akuehlewind/ai-on-the-ha/releases"
STATUS_TOPIC = "ai_on_the_ha/firmware/status"
INSTALL = "install"


@dataclass(frozen=True)
class CameraFirmware:
    id: str
    name: str
    installed: str
    latest: str
    # Home Assistant only offers to install an update that the app can start by itself.
    installable: bool
    updating: bool = False
    percent: int | None = None


def _topic(ident: str, name: str) -> str:
    return f"ai_on_the_ha/firmware/{ident}/{name}"


def _discovery_topic(ident: str) -> str:
    return f"homeassistant/update/ai_on_the_ha_camera_{ident}/config"


def messages(camera: CameraFirmware) -> dict[str, str]:
    """Return the retained messages that describe this camera, by topic."""
    config = {
        "unique_id": f"ai_on_the_ha_camera_{camera.id}_firmware",
        # Home Assistant names the entity after its device class, in the user's language.
        "device_class": "firmware",
        "state_topic": _topic(camera.id, "state"),
        "availability_topic": STATUS_TOPIC,
        # The list of updates in Home Assistant otherwise shows only the camera name.
        "title": "AI on the HA",
        "release_url": RELEASE_URL,
        "device": {
            "identifiers": [f"ai_on_the_ha_camera_{camera.id}"],
            "name": camera.name,
            "manufacturer": "AI on the HA",
            "sw_version": camera.installed,
        },
    }
    if camera.installable:
        config["command_topic"] = _topic(camera.id, INSTALL)
        config["payload_install"] = INSTALL
    state = {
        "installed_version": camera.installed,
        "latest_version": camera.latest,
        "in_progress": camera.updating,
        "update_percentage": camera.percent if camera.updating else None,
    }
    return {
        _discovery_topic(camera.id): json.dumps(config),
        _topic(camera.id, "state"): json.dumps(state),
    }


class FirmwareEntities:
    """Keep the update entities current and pass on requests to install an update.

    The connection stays open, because Home Assistant can request an installation at any time.
    """

    def __init__(self, path: Path, install: Callable[[str], None]):
        self.path = path
        self.install = install
        self.lock = Lock()
        self.client: Any = None
        self.settings: dict[str, Any] = {}
        self.connected = False
        self.sent: dict[str, str] = {}

    def published(self) -> set[str]:
        """Return the cameras that may have an entity, also from before a restart."""
        try:
            return set(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, TypeError, ValueError):
            return set()

    def remember(self, idents: set[str]) -> None:
        with tempfile.NamedTemporaryFile(
            dir=self.path.parent, mode="w", encoding="utf-8", delete=False
        ) as stream:
            json.dump(sorted(idents), stream)
        os.replace(stream.name, self.path)

    def connect(self, settings: dict[str, Any]) -> None:
        """Use this broker. Without one, close the connection."""
        if settings == self.settings:
            return
        self.close()
        self.settings = settings
        if not mqtt.configured(settings):
            return
        client = mqtt._client(settings)
        # The broker reports the app as offline when the connection is lost.
        client.will_set(STATUS_TOPIC, "offline", qos=1, retain=True)
        client.on_connect = self.on_connect
        client.on_disconnect = self.on_disconnect
        client.on_message = self.on_message
        client.reconnect_delay_set(1, 60)
        client.connect_async(settings["host"], settings["port"], keepalive=60)
        client.loop_start()
        self.client = client

    def close(self) -> None:
        client, self.client = self.client, None
        if client is None:
            return
        try:
            if self.connected:
                client.publish(STATUS_TOPIC, "offline", qos=1, retain=True).wait_for_publish(2)
            client.disconnect()
        except (OSError, RuntimeError, ValueError):
            pass
        finally:
            client.loop_stop()
            self.connected = False
            self.settings = {}

    def on_connect(self, client, _userdata, _flags, reason, _properties) -> None:
        if reason.is_failure:
            logger.warning("The MQTT broker refused the connection for firmware updates")
            return
        client.subscribe(_topic("+", INSTALL), qos=1)
        client.publish(STATUS_TOPIC, "online", qos=1, retain=True)
        with self.lock:
            # The broker may have lost its retained messages.
            self.sent.clear()
            self.connected = True

    def on_disconnect(self, *_args) -> None:
        self.connected = False

    def on_message(self, _client, _userdata, message) -> None:
        # A stored request is outdated and must never start an update.
        if message.retain or message.payload != INSTALL.encode():
            return
        self.install(message.topic.split("/")[2])

    def update(self, cameras: list[CameraFirmware]) -> None:
        """Publish what changed. While the broker is away, the next call tries again."""
        if not self.connected:
            return
        published = self.published()
        current = {camera.id for camera in cameras}
        if current - published:
            # Remember a camera first, so that its entity can always be removed.
            self.remember(current | published)
        wanted = {}
        for ident in published - current:
            wanted |= {_discovery_topic(ident): "", _topic(ident, "state"): ""}
        for camera in cameras:
            wanted |= messages(camera)
        with self.lock:
            for topic, payload in wanted.items():
                if self.sent.get(topic) != payload:
                    info = self.client.publish(topic, payload, qos=1, retain=True)
                    if not payload:
                        info.wait_for_publish(2)
                        if not info.is_published():
                            return
                    self.sent[topic] = payload
        if published - current:
            self.remember(current)
