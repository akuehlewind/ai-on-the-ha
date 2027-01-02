"""One private ESPHome build at a time. Never log compiler output or credentials."""

import asyncio
import base64
import json
import os
import re
import secrets
import shutil
import signal
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from firmware.compiler import compiler_environment
from firmware.generator import (
    BOARD_PROFILES,
    CAPTURE_HEADER,
    ESPHOME_MIN_VERSION,
    FIRMWARE_VERSION,
    FirmwareSettings,
    render_esphome_yaml,
)

from .build_progress import BuildProgress

_OUTDATED_ESPHOME = re.compile(
    rb"Your ESPHome version is too old\. Please update to at least "
    + re.escape(ESPHOME_MIN_VERSION.encode())
    + rb"\.?"
)


class UncertainNetwork(RuntimeError):
    """The saved Wi-Fi may not be the one the camera uses."""


class OutdatedESPHome(RuntimeError):
    """The compiler rejected this firmware's declared minimum version."""


class NetworkName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ssid: str = Field(min_length=1, max_length=32)

    @field_validator("ssid")
    @classmethod
    def validate_ssid(cls, value: str) -> str:
        if not value.isprintable() or len(value.encode()) > 32:
            raise ValueError("Check Wi-Fi credential length and characters.")
        return value


class Network(NetworkName):
    password: SecretStr = Field(min_length=8, max_length=63)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        text = value.get_secret_value()
        if not text.isprintable() or len(text.encode()) > 63:
            raise ValueError("Check Wi-Fi credential length and characters.")
        return value


def newer_than(installed: str) -> bool:
    try:
        return Version(FIRMWARE_VERSION) > Version(installed)
    except InvalidVersion:
        return False


class BuildStatus(BaseModel):
    state: Literal[
        "idle",
        "building",
        "cancelled",
        "failed",
        "ready",
        "checking",
        "uploading",
        "reconnecting",
        "succeeded",
    ]
    message: str
    version: str
    available: bool
    build_id: str | None
    hostname: str
    host_port: str | None = None
    chip: str = "ESP32"
    flash_mb: int = 4
    image_header: int = 0x1000
    elapsed: int = 0
    remaining: int = 0
    percent: int = 0
    units: int = 0
    cancellable: bool = False


def hostname(device_id: str) -> str:
    return "meter-" + device_id.replace("-", "")[:12]


class Builds:
    def __init__(self, data: Path):
        self.keys = data / "device-keys"
        self.keys.mkdir(mode=0o700, exist_ok=True)
        self.progress: BuildProgress | None = None
        self.duration = 180
        self.sdk_cache = (data / "compiler-cache").resolve()
        self.cli = shutil.which("esphome")
        port = os.getenv("METER_SERIAL_DEVICE", "")
        self.port = port if re.fullmatch(r"/dev/tty(?:USB|ACM)[0-9]{1,3}", port) else None
        self.flasher = "/opt/compiler/bin/python"
        self.states: dict[str, BuildStatus] = {}
        self.images: dict[str, bytes] = {}
        self.task: asyncio.Task | None = None
        self.task_device: str | None = None

    def identity(self, device_id: str, *, create=False) -> dict:
        path = self.keys / (device_id + ".json")
        if create and not path.exists():
            keys = dict(
                api_encryption_key=base64.b64encode(secrets.token_bytes(32)).decode(),
                fallback_password=secrets.token_urlsafe(18),
            )
            with tempfile.NamedTemporaryFile(dir=self.keys, delete=False, mode="w") as f:
                json.dump(keys, f)
            os.replace(f.name, path)
        return json.loads(path.read_text())

    def status(self, device_id: str) -> BuildStatus:
        if self.progress and self.progress.device == device_id:
            return self.states[device_id].model_copy(update=self.progress.status())
        return self.states.get(
            device_id,
            BuildStatus(
                state="idle",
                message="Ready to prepare firmware."
                if self.cli
                else "Install ESPHome on the server to build firmware.",
                version=FIRMWARE_VERSION,
                available=bool(self.cli),
                build_id=None,
                hostname=hostname(device_id),
                host_port=self.port,
            ),
        )

    def start(
        self, device: dict, network: Network, target: tuple[str, Callable[[], str]] | None = None
    ) -> BuildStatus:
        if self.task and not self.task.done():
            raise RuntimeError("Another firmware build is in progress.")
        ident = device["id"]
        self.images.pop(ident, None)
        profile = BOARD_PROFILES[device["board"]]
        current = self.status(ident).model_copy(
            update=dict(
                state="building",
                chip=profile.chip,
                flash_mb=profile.flash_mb,
                image_header=profile.image_header,
                percent=0,
                cancellable=target is None,
                message="Preparing camera software. The first build can take several minutes.",
                build_id=secrets.token_hex(16),
            )
        )
        self.states[ident] = current
        self.task_device = ident
        self.task = asyncio.create_task(self.run(device, network, current, target))
        return current

    async def cancel_compile(self, ident: str, build_id: str) -> BuildStatus:
        current = self.status(ident)
        if current.build_id == build_id and current.state == "cancelled":
            return current
        task = self.task
        if (
            task is None
            or task.done()
            or self.task_device != ident
            or current.build_id != build_id
            or not current.cancellable
        ):
            raise ValueError("This firmware build can no longer be cancelled.")
        cancelled = current.model_copy(
            update={
                "state": "cancelled",
                "message": "Firmware build cancelled.",
                "cancellable": False,
                "elapsed": 0,
                "remaining": 0,
                "percent": 0,
                "units": 0,
            }
        )

        def mark_cancelled(finished):
            latest = self.states.get(ident)
            if finished.cancelled() and latest and latest.build_id == build_id:
                self.states[ident] = cancelled

        if not task.cancelling():
            task.add_done_callback(mark_cancelled)
            task.cancel()
        await asyncio.shield(asyncio.gather(task, return_exceptions=True))
        return cancelled

    async def discard_camera(self, ident: str, *, draft_only: bool) -> None:
        task = self.task
        if task and not task.done() and self.task_device == ident:
            if not draft_only or self.status(ident).state != "building":
                raise ValueError("Wait for the camera's current firmware operation to finish.")
            if not task.cancelling():
                task.cancel()
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    def remove_camera_files(self, ident: str) -> None:
        self.states.pop(ident, None)
        self.images.pop(ident, None)
        (self.keys / (ident + ".json")).unlink(missing_ok=True)

    def expire(self, ident, build_id):
        if self.status(ident).build_id == build_id and self.status(ident).state == "ready":
            self.images.pop(ident, None)
            self.states.pop(ident, None)

    async def run(self, device, network, current, target):
        ident = device["id"]

        def phase(state, message):
            self.states[ident] = current.model_copy(
                update=dict(state=state, message=message, cancellable=False)
            )

        try:
            if target:
                host, probe = target
                phase("checking", "Checking the camera and its installed version.")
                if not newer_than(await asyncio.to_thread(probe)):
                    raise RuntimeError("No compatible upgrade")
                phase("building", current.message)
            keys = self.identity(ident, create=not target)

            with tempfile.TemporaryDirectory(prefix="meter-build-") as work:
                root = Path(work)
                settings = FirmwareSettings(current.hostname, device["board"])
                (root / "camera.yaml").write_text(render_esphome_yaml(settings))
                (root / CAPTURE_HEADER.name).write_bytes(CAPTURE_HEADER.read_bytes())
                (root / "secrets.yaml").write_text(
                    json.dumps(
                        {
                            **keys,
                            "wifi_ssid": network.ssid,
                            "wifi_password": network.password.get_secret_value(),
                        }
                    )
                )
                self.progress = BuildProgress(ident, self.duration)
                try:
                    image = await self.compile(root)
                    self.duration = max(10, round(time.monotonic() - self.progress.start))
                finally:
                    self.progress = None
                if target:
                    phase("checking", "Verifying the target camera before uploading.")
                    if not newer_than(await asyncio.to_thread(probe)):
                        raise RuntimeError("Target changed")
                    (ota,) = root.rglob("firmware.ota.bin")
                    if (
                        not 65536 < ota.stat().st_size <= current.flash_mb * 512 * 1024 - 0x40000
                        or ota.read_bytes()[0] != 233
                    ):
                        raise ValueError("Invalid OTA image")
                    phase("uploading", "Sending the update. Keep the camera powered.")
                    await self.execute(
                        root,
                        "upload",
                        "camera.yaml",
                        "--device",
                        host,
                        "--file",
                        str(ota),
                        "--ota-platform",
                        "esphome",
                        timeout=180,
                    )
                    phase("reconnecting", "Checking the running version and requesting a photo.")
                    async with asyncio.timeout(100):
                        while True:
                            await asyncio.sleep(3)
                            try:
                                version = await asyncio.to_thread(probe)
                            except Exception:
                                continue
                            if version == FIRMWARE_VERSION:
                                phase(
                                    "succeeded",
                                    "Camera reconnected with the new firmware and a valid photo.",
                                )
                                return
            if (
                not 65536 < len(image) <= current.flash_mb * 1024 * 1024
                or image[current.image_header] != 0xE9
            ):
                raise ValueError("Invalid factory image")
            self.images[ident] = image
            self.states[ident] = current.model_copy(
                update=dict(
                    state="ready",
                    percent=100,
                    cancellable=False,
                    message="Private Wi-Fi data inside. Download available for 30 minutes.",
                )
            )
            asyncio.get_running_loop().call_later(1800, self.expire, ident, current.build_id)
        except UncertainNetwork:
            phase(
                "failed",
                "The app is not sure which Wi-Fi this camera uses now. "
                "Try again and enter its Wi-Fi details.",
            )
        except OutdatedESPHome:
            phase(
                "failed",
                "Build failed. The installed ESPHome version is too old. "
                "Update ESPHome on the server and try again.",
            )
        except Exception:
            failed = self.status(ident).state
            if failed == "building":
                phase("failed", "Build failed. Check ESPHome, storage and internet access.")
            else:
                phase(
                    "failed", f"Update stopped during {failed}. Check the camera before retrying."
                )

    async def compile(self, root: Path) -> bytes:
        await self.execute(root, "compile", "camera.yaml", timeout=5400)
        (image,) = root.rglob("firmware.factory.bin")
        return image.read_bytes()

    def host_install(self, ident: str, build_id: str, confirmed_port: str):
        current = self.status(ident)
        if not self.port or confirmed_port != self.port or not Path(self.port).is_char_device():
            raise ValueError("Check the dedicated USB port on the Home Assistant host.")
        if current.state != "ready" or current.build_id != build_id:
            raise ValueError("Build expired or unavailable.")
        if self.task and not self.task.done():
            raise ValueError("Another firmware build is in progress.")
        image = self.images.pop(ident)
        active = current.model_copy(
            update={
                "state": "uploading",
                "message": "Writing camera software. Keep the USB cable connected.",
            }
        )
        self.states[ident] = active
        self.task_device = ident
        self.task = asyncio.create_task(self.write_host(ident, active, image))
        return active

    async def write_host(self, ident, status, image):
        try:
            with tempfile.TemporaryDirectory(prefix="meter-install-") as work:
                root = Path(work)
                (root / "camera.bin").write_bytes(image)
                await self.execute(
                    root,
                    "-m",
                    "esptool",
                    "--chip",
                    status.chip.lower().replace("-", ""),
                    "--port",
                    self.port,
                    "--baud",
                    "115200",
                    "write-flash",
                    "--erase-all",
                    "0x0",
                    "camera.bin",
                    timeout=300,
                    command=self.flasher,
                )
            result = {
                "state": "succeeded",
                "message": "USB write completed. Connect the camera to verify its first photo.",
            }
        except Exception:
            result = {
                "state": "failed",
                "message": "USB write failed. Check the cable and camera boot mode.",
            }
        self.states[ident] = status.model_copy(update=result)

    async def execute(self, root: Path, *args: str, timeout: int, command: str | None = None):
        # Keep network credentials out of argv and the server's environment out of the compiler.
        env = {
            k: os.environ[k]
            for k in ("PATH", "HOME", "LANG", "TMPDIR", "SSL_CERT_FILE")
            if k in os.environ
        }
        compiling = args[:1] == ("compile",)
        if compiling:
            env.update(compiler_environment(self.sdk_cache))
        progress = self.progress if compiling else None
        outdated = False

        def observe(line: bytes) -> None:
            nonlocal outdated
            if progress:
                progress.observe(line)
            # ESPHome may colorize validation errors. Match only its fixed
            # minimum-version diagnostic, never store or expose compiler text.
            if not outdated:
                outdated = bool(
                    _OUTDATED_ESPHOME.fullmatch(re.sub(rb"\x1b\[[0-9;]*m", b"", line).strip())
                )

        launch = asyncio.create_task(
            asyncio.create_subprocess_exec(
                command or self.cli,
                *args,
                cwd=root,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE if compiling else asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        )
        process = None
        try:
            process = await asyncio.shield(launch)
            async with asyncio.timeout(timeout):
                if compiling and process.stdout:
                    pending = b""
                    while chunk := await process.stdout.read(4096):
                        *lines, pending = (pending + chunk.replace(b"\r", b"\n")).split(b"\n")
                        pending = pending[-4096:]
                        for line in lines:
                            observe(line)
                    observe(pending)
                if await process.wait():
                    if outdated:
                        raise OutdatedESPHome()
                    raise RuntimeError("Build failed")
        finally:
            if process is None:
                (result,) = await asyncio.gather(launch, return_exceptions=True)
                if isinstance(result, asyncio.subprocess.Process):
                    process = result
            if process is not None and process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.communicate()

    async def close(self):
        if self.task:
            if not self.task.cancelling():
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.images.clear()
        self.states.clear()
