"""Capture a single JPEG from an ESPHome device over its encrypted API."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from aioesphomeapi.api_pb2 import CameraImageResponse
from aioesphomeapi.core import InvalidEncryptionKeyAPIError
from packaging.version import InvalidVersion, Version

from firmware.generator import (
    AUTONOMOUS_CAPTURE_VERSION,
    LIT_CAPTURE_ACTION,
    SETTLED_CAPTURE_VERSION,
)

from .imaging import MAX_IMAGE_BYTES

PORT = 6053
CAMERA_TIMEOUT = 98.0
IDENTITY_TIMEOUT = 10.0
NETWORK_REPORT_TIMEOUT = 10.0
LIGHT_CAPTURE_WINDOW = 4.8
LIGHT_SETTLE_TIME = 0.6
PHOTO_TRANSFER_TIMEOUT = 90.0
PHOTO_FIRST_PACKET_TIMEOUT = 25.0
PHOTO_IDLE_TIMEOUT = 38.0
CACHE_CAPACITY = 256 * 1024
CACHE_CHUNK_SIZE = 2304


def supports_autonomous_capture(version: str | None) -> bool:
    if not version:
        return False
    try:
        return Version(version) >= Version(AUTONOMOUS_CAPTURE_VERSION)
    except InvalidVersion:
        return False


async def discover(name: str) -> list[str]:
    """Resolve just the generated device name, without probing a subnet."""
    from aioesphomeapi.core import APIConnectionError
    from aioesphomeapi.host_resolver import async_resolve_host

    try:
        async with asyncio.timeout(6):
            addresses = await async_resolve_host([name + ".local"], PORT, timeout=5)
        return [entry.sockaddr.address for entry in addresses]
    except (OSError, TimeoutError, APIConnectionError):
        return []


class CameraError(RuntimeError):
    """A camera request could not be completed safely."""


class CameraUnavailable(CameraError):
    """The encrypted camera connection could not be established."""


class CameraIdentityError(CameraError):
    """The device at this address belongs to a different setup."""


class CameraAuthenticationError(CameraError):
    """The device rejected the saved encryption key."""


class LightCaptureError(CameraError):
    """The camera connected, but it could not control the illumination."""


class CaptureDeadline(CameraError):
    """The overall request deadline expired."""


class PhotoTimeout(CameraError):
    """The encrypted device was verified but no complete JPEG arrived."""


class PhotoDisconnected(PhotoTimeout):
    """The verified camera closed its connection before sending a complete JPEG."""


class InvalidCameraImage(CameraError):
    """The device sent data, but the JPEG could not be decoded."""


class LitPhotoTimeout(PhotoTimeout):
    """The JPEG did not arrive within the camera's illumination window."""


@dataclass(frozen=True)
class CameraFrame:
    jpeg: bytes
    version: str
    mac: str


@dataclass(frozen=True)
class CachedFrame:
    id: str
    captured_at: datetime
    jpeg: bytes


async def device_action(client, service, parameters):
    try:
        response = await client.execute_service(
            service, parameters, return_response=True, timeout=12
        )
    except TimeoutError as exc:
        raise PhotoTimeout("Camera action timed out") from exc
    if not response or not response.success:
        raise CameraError("Camera rejected the action")
    try:
        data = json.loads(response.response_data or b"{}")
    except ValueError as exc:
        raise CameraError("Camera sent an invalid action response") from exc
    if not isinstance(data, dict):
        raise CameraError("Camera sent an invalid action response")
    return data


async def latest_capture(
    host: str,
    key: str,
    name: str,
    mac: str,
    parameters: dict[str, int],
    known_id: str | None,
) -> CachedFrame | None:
    from aioesphomeapi import APIClient

    client = APIClient(host, PORT, noise_psk=key, client_info="ai-on-the-ha", provide_time=False)
    try:
        async with asyncio.timeout(CAMERA_TIMEOUT):
            info = await _camera_info(client, name, timeout=10)
            if info.mac_address != mac:
                raise CameraIdentityError("Camera identity changed")
            _, services = await client.list_entities_services()
            actions = {service.name: service for service in services}
            await device_action(client, actions["configure_capture"], parameters)
            if not parameters["period"]:
                return None
            metadata = await device_action(client, actions["latest_capture"], {})
            frame_id = metadata.get("id")
            if not frame_id or frame_id == known_id:
                return None
            size, age = metadata.get("size"), metadata.get("age_ms")
            if (
                not isinstance(frame_id, str)
                or not re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{8}", frame_id)
                or type(size) is not int
                or not 4 <= size <= CACHE_CAPACITY
                or type(age) is not int
                or not 0 <= age <= 31_536_000_000
            ):
                raise CameraError("Camera sent invalid frame metadata")
            captured_at = datetime.now(UTC) - timedelta(milliseconds=age)
            image = bytearray()
            for offset in range(0, size, CACHE_CHUNK_SIZE):
                request = {"frame_id": frame_id, "offset": offset}
                try:
                    chunk = await device_action(client, actions["read_capture_chunk"], request)
                except PhotoTimeout:
                    chunk = await device_action(client, actions["read_capture_chunk"], request)
                data = chunk.get("data")
                if data == "":
                    # The next exposure replaced the frame during this download.
                    return None
                expected = min(CACHE_CHUNK_SIZE, size - offset)
                if not isinstance(data, str) or len(data) != 4 * ((expected + 2) // 3):
                    raise InvalidCameraImage("Invalid cached JPEG chunk")
                try:
                    decoded = base64.b64decode(data, validate=True)
                except ValueError as exc:
                    raise InvalidCameraImage("Invalid cached JPEG chunk") from exc
                if len(decoded) != expected:
                    raise InvalidCameraImage("Invalid cached JPEG chunk size")
                image.extend(decoded)
            return CachedFrame(frame_id, captured_at, bytes(image))
    finally:
        with suppress(Exception):
            await client.disconnect(force=True)


def snapshot(
    host: str,
    key: str,
    expected_name: str,
    flash: int = 0,
    *,
    parameters: dict[str, int] | None = None,
    expected_mac: str | None = None,
) -> CameraFrame:
    """Connect to an ESPHome API endpoint and return one bounded JPEG."""
    try:
        psk = base64.b64decode(key, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise CameraError("Invalid ESPHome encryption key") from exc
    if len(psk) != 32:
        raise CameraError("Invalid ESPHome encryption key")
    try:
        return asyncio.run(
            asyncio.wait_for(
                _snapshot(host, key, expected_name, flash, parameters, expected_mac), CAMERA_TIMEOUT
            )
        )
    except CameraError:
        raise
    except TimeoutError as exc:
        raise CaptureDeadline("Timed out waiting for ESPHome camera") from exc
    except Exception as exc:
        raise CameraError("Could not capture image from ESPHome device") from exc


async def _camera_info(client: Any, expected_name: str, timeout: float):
    try:
        async with asyncio.timeout(timeout):
            await client.connect(login=True)
            info = await client.device_info()
    except InvalidEncryptionKeyAPIError as exc:
        if exc.received_name and exc.received_name != expected_name:
            raise CameraIdentityError("ESPHome device name does not match") from exc
        raise CameraAuthenticationError("Camera rejected the saved encryption key") from exc
    except Exception as exc:
        raise CameraUnavailable("The encrypted camera connection did not respond") from exc
    if info.name != expected_name:
        raise CameraIdentityError("ESPHome device name does not match")
    if info.project_name != "local.meter-camera" or not info.mac_address:
        raise CameraIdentityError("Camera firmware identity unavailable")
    return info


async def probe(host: str, key: str, expected_name: str) -> str:
    """Verify the device over ESPHome and return its MAC without accessing the camera."""
    from aioesphomeapi import APIClient

    client = APIClient(host, PORT, noise_psk=key, client_info="ai-on-the-ha", provide_time=False)
    try:
        info = await _camera_info(client, expected_name, timeout=IDENTITY_TIMEOUT)
        return info.mac_address
    finally:
        with suppress(Exception):
            await client.disconnect(force=True)


@dataclass(frozen=True)
class CameraNetwork:
    ssid: str | None
    built: datetime | None


async def network(host: str, key: str, expected_name: str) -> CameraNetwork:
    """Ask for the Wi-Fi name and the build time. All firmware lists its Wi-Fi in the log."""
    from aioesphomeapi import APIClient, LogLevel

    client = APIClient(host, PORT, noise_psk=key, client_info="ai-on-the-ha", provide_time=False)
    found: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    def on_log(message: Any) -> None:
        text = re.sub(rb"\x1b\[[0-9;]*m", b"", bytes(message.message)).decode(errors="replace")
        # The fallback network of the camera is listed as "AP SSID".
        match = re.search(r"^(?:\[[^\n]*\]:)?\s*SSID: '(.*)'\s*$", text, re.MULTILINE)
        if match and not found.done():
            found.set_result(match[1])

    try:
        info = await _camera_info(client, expected_name, timeout=IDENTITY_TIMEOUT)
        try:
            built = datetime.strptime(info.compilation_time, "%Y-%m-%d %H:%M:%S %z")
        except ValueError:
            built = None
        client.subscribe_logs(on_log, log_level=LogLevel.LOG_LEVEL_CONFIG, dump_config=True)
        try:
            ssid = await asyncio.wait_for(found, NETWORK_REPORT_TIMEOUT)
        except TimeoutError:
            ssid = None
        return CameraNetwork(ssid or None, built)
    finally:
        with suppress(Exception):
            await client.disconnect(force=True)


async def _snapshot(
    host: str,
    key: str,
    expected_name: str,
    flash: int = 0,
    parameters: dict[str, int] | None = None,
    expected_mac: str | None = None,
) -> CameraFrame:
    from aioesphomeapi import APIClient, CameraState

    client = APIClient(host, PORT, noise_psk=key, client_info="ai-on-the-ha", provide_time=False)
    complete = asyncio.Event()
    first_chunk = asyncio.Event()
    activity = asyncio.Event()
    disconnected = asyncio.Event()
    verified = False
    settles_on_device = False
    image: bytes | None = None
    too_large = False
    requested = False
    light = None
    capture_action = None

    loop = asyncio.get_running_loop()
    started = loop.time()
    verified_at = requested_at = first_packet_at = None
    bytes_received = 0

    def on_message(message: Any) -> None:
        nonlocal image, too_large
        if (
            not requested
            or not isinstance(message, CameraState)
            or complete.is_set()
            or not message.data
        ):
            return
        data = bytes(message.data)
        activity.set()
        if len(data) > MAX_IMAGE_BYTES:
            too_large = True
            complete.set()
            return
        image = data
        complete.set()

    def on_camera_chunk(message: CameraImageResponse) -> None:
        nonlocal first_packet_at, bytes_received
        if requested and message.data:
            if first_packet_at is None:
                first_packet_at = loop.time()
            bytes_received += len(message.data)
            first_chunk.set()
            activity.set()

    def on_disconnect(_event) -> None:
        disconnected.set()

    remove_disconnect_callback = client.add_connection_closed_callback(on_disconnect)

    async def wait_for_camera_event(event: asyncio.Event) -> None:
        if event.is_set():
            return
        if disconnected.is_set():
            raise PhotoDisconnected("Camera connection closed before a complete JPEG arrived")
        received = asyncio.create_task(event.wait())
        closed = asyncio.create_task(disconnected.wait())
        try:
            await asyncio.wait((received, closed), return_when=asyncio.FIRST_COMPLETED)
        finally:
            received.cancel()
            closed.cancel()
            await asyncio.gather(received, closed, return_exceptions=True)
        if not event.is_set():
            raise PhotoDisconnected("Camera connection closed before a complete JPEG arrived")

    async def wait_for_jpeg():
        # A lossy link can still complete when JPEG packets continue to arrive.
        async with asyncio.timeout(PHOTO_TRANSFER_TIMEOUT):
            while not complete.is_set():
                timeout = PHOTO_IDLE_TIMEOUT if first_chunk.is_set() else PHOTO_FIRST_PACKET_TIMEOUT
                await asyncio.wait_for(wait_for_camera_event(activity), timeout)
                activity.clear()

    try:
        info = await _camera_info(client, expected_name, timeout=IDENTITY_TIMEOUT)
        if expected_mac and info.mac_address != expected_mac:
            raise CameraIdentityError("Camera identity changed")
        verified = True
        verified_at = loop.time()
        if flash or parameters is not None:
            from aioesphomeapi import ColorMode, LightInfo

            entities, actions = await client.list_entities_services()
            capture_action = next(
                (action for action in actions if action.name == LIT_CAPTURE_ACTION), None
            )
            if parameters is not None:
                configure = next(
                    (action for action in actions if action.name == "configure_capture"), None
                )
                if configure is not None:
                    await device_action(client, configure, parameters)
        if flash and capture_action is None:
            lamps = [e for e in entities if isinstance(e, LightInfo)]
            if len(lamps) != 1:
                raise LightCaptureError("Camera light not found")
            lamp = lamps[0]
            dimmable = ColorMode.BRIGHTNESS in lamp.supported_color_modes
            if flash != 100 and not dimmable:
                raise LightCaptureError("Camera light cannot be dimmed")
            light = lamp.key
            try:
                client.light_command(
                    light, state=True, brightness=flash / 100 if dimmable else None
                )
            except Exception as exc:
                raise LightCaptureError("Could not switch on the camera light") from exc
            light_until = asyncio.get_running_loop().time() + LIGHT_CAPTURE_WINDOW
            try:
                settles_on_device = Version(info.project_version) >= Version(
                    SETTLED_CAPTURE_VERSION
                )
            except InvalidVersion:
                settles_on_device = False
            if not settles_on_device:
                await asyncio.sleep(LIGHT_SETTLE_TIME)
        # CameraState is emitted only after the full JPEG has been reassembled.
        client._get_connection().add_message_callback(on_camera_chunk, (CameraImageResponse,))
        client.subscribe_states(on_message)
        requested = True
        requested_at = loop.time()
        if flash and capture_action is not None:
            await client.execute_service(capture_action, {"flash_percent": flash})
        else:
            client.request_single_image()
        try:
            if flash and capture_action is not None:
                await wait_for_jpeg()
            elif flash and settles_on_device:
                # A first packet proves the fresh frame was captured before the watchdog deadline.
                async with asyncio.timeout_at(light_until):
                    await wait_for_camera_event(first_chunk)
                # Current firmware releases the LED after exposure on the camera itself.
                # Avoid writing commands into the connection while it transfers the JPEG.
                await wait_for_jpeg()
            elif flash:
                # Earlier builds can deliver a pre-light frame. Both requests share the watchdog.
                async with asyncio.timeout_at(light_until):
                    await wait_for_camera_event(complete)
                    if not too_large:
                        complete.clear()
                        image = None
                        client.request_single_image()
                        await wait_for_camera_event(complete)
            else:
                await wait_for_jpeg()
        except TimeoutError as exc:
            if flash and capture_action is None and not first_chunk.is_set():
                raise LitPhotoTimeout("No lit photo arrived before the light switched off") from exc
            raise PhotoTimeout("Camera connected but no complete photo arrived") from exc
        if too_large:
            raise CameraError("Camera image exceeds the 8 MiB limit")
        if not image:
            raise CameraError("Camera returned an empty image")
        return CameraFrame(image, info.project_version, info.mac_address)
    except CameraError:
        raise
    except Exception as exc:
        if verified and disconnected.is_set() and not complete.is_set():
            raise PhotoDisconnected(
                "Camera connection closed before a complete JPEG arrived"
            ) from exc
        raise
    finally:
        elapsed = loop.time() - started
        if not complete.is_set() or elapsed >= 5:

            def seconds(at: float | None) -> str:
                return "-" if at is None else f"{at - started:.2f}"

            logging.getLogger("uvicorn.error").info(
                "Camera photo: verified_s=%s requested_s=%s first_packet_s=%s "
                "elapsed_s=%.2f jpeg_bytes=%d complete=%s disconnected=%s",
                seconds(verified_at),
                seconds(requested_at),
                seconds(first_packet_at),
                elapsed,
                bytes_received,
                bool(image),
                disconnected.is_set(),
            )
        remove_disconnect_callback()
        if light is not None:
            # The board also switches off independently after five seconds.
            with suppress(Exception):
                client.light_command(light, state=False)
                await asyncio.sleep(0.05)
        with suppress(Exception):
            await client.disconnect(force=True)
