"""Authenticated FastAPI surface for the local calibration workbench."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import secrets
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import ImageStat
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.staticfiles import StaticFiles

from backend.recognition.alignment import (
    AlignmentError,
    Area,
    align,
    registered_photo,
)
from backend.recognition.analysis import Frame, analyze, light_may_help
from backend.recognition.layout import detect_orientation
from backend.recognition.outline import find_outline
from backend.recognition.proposals import suggest_regions
from backend.recognition.templates import signature
from backend.simulator.instruments import INSTRUMENTS, Instrument
from firmware.generator import BOARD_PROFILES

from . import camera_networks, diagnostics, native_camera, readings, retention, virtual_cameras
from .analyses import Analyses, Priority, Replaced
from .analysis_store import AnalysisError, AnalysisStore, reading_limit
from .builds import (
    FIRMWARE_VERSION,
    Builds,
    BuildStatus,
    Network,
    UncertainNetwork,
    hostname,
    newer_than,
)
from .config import Settings
from .firmware_entities import CameraFirmware, FirmwareEntities
from .flow import Flow, current_flow, measurable
from .flow_course import FlowCourse, flow_course
from .gauge_api import UNITS as GAUGE_UNITS
from .gauge_api import check_value, gauge_routes
from .gauges import GaugeStore
from .imaging import ImageError, crop, decode_jpeg, encode_jpeg, orient
from .light_search import LightSearch
from .mqtt import configured as mqtt_configured
from .mqtt_settings import BrokerInput, BrokerSettings, BrokerStatus, BrokerTest
from .photo_collection import PhotoCollection
from .photo_settings import PhotoSettings
from .publication import Publications
from .store import Store, now
from .units import MeterUnit
from .updates import (
    SHARED_NETWORK,
    Credentials,
    GlobalPreferences,
    GlobalUpdateInfo,
    Plan,
    Preferences,
    UpdateInfo,
    supports_dimming,
)
from .usage import Usage, UsagePeriod, calendar_boundaries, summarize
from .virtual_camera_api import virtual_camera_routes
from .virtual_cameras import VirtualCameras

VERSION_FILE = Path(__file__).resolve().parents[2] / "VERSION"
APP_VERSION = (
    VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else "0.1.0-alpha.1"
)
logger = logging.getLogger(__name__)
CAMERA_REACHABILITY_INTERVAL = 15.0
CAMERA_REACHABILITY_TIMEOUT = 15.0
NETWORK_CHECK_INTERVAL = 3600.0
NETWORK_CHECK_TIMEOUT = 10.0
# Building starts right after the Wi-Fi details were saved.
SAME_BUILD = timedelta(minutes=30)
CAMERA_COLLECTION_INTERVAL = 15.0
# Covers a slow photo, the next poll and the transfer.
PHOTO_OVERDUE_GRACE = timedelta(seconds=90)


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Board = Literal["esp32cam-ai-thinker", "xiao-esp32s3-sense", "external-camera", "virtual-camera"]


class CameraSource(InputModel):
    snapshot_url: str | None
    board: Board
    # What a virtual camera looks at.
    instrument: str | None = None

    @model_validator(mode="after")
    def matching_instrument(self):
        if self.board != virtual_cameras.BOARD:
            if self.instrument is not None:
                raise ValueError("Only a virtual camera has an instrument.")
        elif self.instrument not in INSTRUMENTS:
            raise ValueError("Choose one of the instruments for a virtual camera.")
        elif self.snapshot_url is not None:
            raise ValueError("A virtual camera has no address.")
        return self

    @field_validator("snapshot_url")
    @classmethod
    def private_literal(cls, value: str | None) -> str | None:
        if value is None:
            return value
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError(
                "snapshot_url must be an HTTP private IPv4 URL without credentials or fragment"
            )
        try:
            addr = ipaddress.ip_address(parsed.hostname)
            parsed.port
        except ValueError as exc:
            raise ValueError("snapshot_url must use a literal private IPv4 address") from exc
        rfc1918 = (
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )
        if not isinstance(addr, ipaddress.IPv4Address) or not any(addr in net for net in rfc1918):
            raise ValueError("snapshot_url must use a literal private IPv4 address")
        return value


class DeviceCreate(CameraSource):
    name: str = Field(min_length=1, max_length=120)


class DeviceName(InputModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")


class SetupCamera(CameraSource):
    name: str | None = Field(default=None, min_length=1, max_length=120)


Quantity = Literal["water", "gas", "energy", "gauge", "generic"]
# These can have any other unit as well.
FREE_UNITS = ("gauge", "generic")


def units_for(quantity: Quantity) -> tuple[str, ...]:
    return {
        "energy": ("kWh", "Wh"),
        "water": ("m³", "L"),
        "gas": ("m³",),
        "gauge": GAUGE_UNITS,
        "generic": ("L",),
    }[quantity]


class SavedNetwork(InputModel):
    device_id: str


class SavedNetworkOption(BaseModel):
    device_id: str
    ssid: str
    camera_name: str | None = None


class SetupRequest(InputModel):
    draft: bool = False
    unit: MeterUnit | None = None
    device: SetupCamera
    name: str | None = Field(default=None, min_length=1, max_length=120)
    language: Literal["en", "de"] = "en"
    quantity: Quantity


class MeterCreate(InputModel):
    name: str = Field(min_length=1, max_length=120)
    device_id: str
    quantity: Quantity
    unit: MeterUnit
    interval_seconds: int = Field(ge=30, le=31_536_000)
    require_unassigned: bool = False


class MeterCameraReplacement(InputModel):
    device_id: str | None = None
    device: DeviceCreate | None = None
    expected_device_id: str

    @model_validator(mode="after")
    def one_replacement(self):
        if bool(self.device_id) == bool(self.device):
            raise ValueError("Choose one registered or new replacement camera.")
        return self


class MeterPatch(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    interval_seconds: int | None = Field(default=None, ge=30, le=31_536_000)
    enabled: bool | None = None
    max_increase_per_hour: str | None = Field(
        default=None, pattern=r"^(?:0|[1-9]\d{0,9})(?:\.\d{1,6})?$"
    )

    @field_validator("max_increase_per_hour")
    @classmethod
    def positive_limit(cls, value: str | None) -> str | None:
        if value is not None and Decimal(value) <= 0:
            raise ValueError("The maximum consumption per hour must be positive.")
        return value


class Region(InputModel):
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=120)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    kind: Literal["digit", "dial", "segments", "anchor"]
    zero_degrees: int = Field(default=0, ge=0, le=359)
    clockwise: bool = True
    decimal_place: int = Field(ge=-6, le=9)


class PhotoOrientation(InputModel):
    rotation: int = Field(default=0, ge=-180, le=180)
    flip_horizontal: bool = False
    flip_vertical: bool = False


class ProfileCreate(PhotoOrientation):
    confirmed_initial_reading: str | None = Field(
        default=None, pattern=r"^(?:0|[1-9]\d{0,9})(?:\.\d{1,6})?$"
    )
    auto_register: bool = False
    expected_revision: int = Field(ge=0)
    reference_capture_id: str
    regions: list[Region] = Field(max_length=16)
    # Save the light of this trial photo as well and use the photo as the reference.
    trial_id: str | None = None
    # Areas without a clear digit that a person accepted. The meter is only checked with a list.
    accepted_unclear: list[str] | None = Field(default=None, max_length=16)


class PreviewRequest(InputModel):
    capture_id: str


class SuggestionRequest(PhotoOrientation):
    capture_id: str
    # Look at this unsaved trial photo of the same camera instead.
    trial_id: str | None = None


class AreaSuggestions(BaseModel):
    orientation: PhotoOrientation | None = None
    regions: list[Region]
    uncertain_places: list[str]
    # Whether every area shows a clear digit in this photo.
    readable: bool = False


class DraftPreview(SuggestionRequest):
    regions: list[Region] = Field(min_length=1, max_length=16)


class PhotoSection(BaseModel):
    x: int
    y: int
    width: int
    height: int


class PhotoView(InputModel):
    """How much of the photo is shown. The distance from its center counts in its pixels."""

    zoom: float = Field(ge=1, le=6)
    x: int = Field(ge=-10_000, le=10_000)
    y: int = Field(ge=-10_000, le=10_000)


class PhotoViewChoice(InputModel):
    # Without a choice, the whole meter is shown as large as possible.
    photo_view: PhotoView | None


class AutomaticView(PhotoView):
    """The part of the photo that shows the whole meter, as it was found last."""

    revision: int
    # Size of the photo in the orientation in which it is shown.
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class MeterOutline(BaseModel):
    outline: PhotoSection | None


class TrialAcceptance(DraftPreview):
    trial_id: str
    accepted_unclear: list[str] = Field(default=[], max_length=16)


@dataclass(frozen=True)
class TrialPhoto:
    id: str
    settings: PhotoSettings
    jpeg: bytes


class ExampleRequest(PreviewRequest):
    revision: int = Field(ge=1)
    region_id: str = Field(min_length=1, max_length=64)
    digit: int | None = Field(strict=True, ge=0, le=9)


class ReviewSource(PreviewRequest):
    revision: int = Field(ge=1)
    candidate: str = Field(max_length=17)


class BaselineRequest(InputModel):
    review: ReviewSource | None = None
    reset_series: bool = False
    expected_baseline_id: str | None = None
    value: str = Field(pattern=r"^-?(?:0|[1-9]\d{0,9})(?:\.\d{1,6})?$")
    reason: str = Field(default="", max_length=500)


class BaselineEdit(InputModel):
    value: str = Field(pattern=r"^-?(?:0|[1-9]\d{0,9})(?:\.\d{1,6})?$")


class HostInstall(InputModel):
    confirm_port: str = Field(max_length=32)
    confirm_erase: Literal[True]


class StorageInput(InputModel):
    keep_per_meter: Literal[1, 3, 10]


class StorageOut(BaseModel):
    editable: bool
    capture_count: int
    artifact_bytes: int
    keep_per_meter: int


class PhotoCollectionInput(InputModel):
    active: bool


class PhotoCollectionOut(BaseModel):
    active: bool
    until: str | None
    deleted_at: str | None
    photo_count: int
    photo_bytes: int
    full: bool


class PhotoCollectionDownload(BaseModel):
    ticket: str


class CameraAddress(InputModel):
    host: str

    @field_validator("host")
    @classmethod
    def validate_private_host(cls, value):
        ipaddress.IPv4Address(value)
        DeviceCreate.private_literal("http://" + value)
        return value


class CameraPairRequest(CameraAddress):
    replace_device_id: str | None = None


class CameraAlreadyAssigned(native_camera.CameraError):
    def __init__(self, device_id: str, device_name: str):
        super().__init__("The camera is already assigned to another meter setup.")
        self.device_id = device_id
        self.device_name = device_name


class DeviceOut(BaseModel):
    # What a virtual camera looks at.
    instrument: str | None = None
    assigned_meter_count: int = 0
    setup_draft: bool = False
    native_host: str | None = None
    firmware_version: str | None = None
    update_available: bool = False
    dimmable: bool = False
    autonomous_capture: bool = False
    checked_at: str | None = None
    id: str
    name: str
    snapshot_url: str | None
    board: str
    created_at: str


Reachability = Literal["online", "address_reachable", "offline", "mismatch", "unknown"]


class DeliveryOut(BaseModel):
    event_id: str
    state: Literal["pending", "sent", "failed"]
    attempts: int
    updated_at: str


class MeterScale(BaseModel):
    low: float
    high: float


class MeterOut(BaseModel):
    # The meter of a virtual camera. Its readings only reach Home Assistant if "published".
    test: Literal["silent", "published"] | None = None
    last_delivery: DeliveryOut | None = None
    baseline_id: str | None = None
    flow: Flow | None = None
    # The flow can be unknown for a while although the meter can show one.
    measures_flow: bool = False
    publication: Literal["pending", "sent", "failed"] | None = None
    last_job_state: str | None = None
    last_job_error: str | None = None
    capture_count: int = 0
    photo_overdue: bool = False
    # The meter came much closer to the edge of the photo within a day.
    camera_slipping: bool = False
    camera_calibration_required: bool = False
    latest_analysis: str | None = None
    latest_analysis_reason: str | None = None
    max_increase_per_hour: str
    photo_view: PhotoView | None = None
    automatic_view: AutomaticView | None = None
    # Both ends of the scale of a gauge.
    scale: MeterScale | None = None
    id: str
    name: str
    device_id: str
    quantity: str
    unit: str
    interval_seconds: int
    enabled: bool
    profile_revision: int
    baseline_value: str | None
    baseline_at: str | None
    last_capture_id: str | None
    last_capture_at: str | None


class CaptureOut(BaseModel):
    current_camera: bool = True
    candidate_value: str | None = None
    analysis: (
        Literal["needs_review", "unreadable", "confirmed", "incompatible", "invalid"] | None
    ) = None
    analysis_reason: str | None = None
    analysis_revision: int | None = None
    confirmed_value: str | None = None
    id: str
    meter_id: str
    width: int
    height: int
    sha256: str
    created_at: str
    source: Literal["upload", "snapshot"]
    freshness: Literal["unverified"]


class CameraTestOut(BaseModel):
    capture: CaptureOut
    exposure: Literal["dark", "bright", "low_contrast", "normal"]
    firmware_version: str


class JobOut(BaseModel):
    id: str
    meter_id: str
    state: Literal["queued", "running", "succeeded", "failed"]
    error_code: str | None
    capture_id: str | None
    created_at: str


class RegionOut(Region):
    kind: Literal["digit", "dial", "segments", "anchor", "gauge"]


class PhotoPlacement(BaseModel):
    """Where the saved areas lie in a photo."""

    # The orientation that shows the meter as upright as in the reference photo.
    rotation: int
    # Degrees between this and the saved orientation, clockwise as seen in the photo.
    turn: int
    # Size of the photo in this orientation.
    width: int
    height: int
    # Its size in the saved orientation.
    saved_width: int
    saved_height: int
    # From coordinates of the reference photo to coordinates of this photo.
    matrix: tuple[tuple[float, float, float], tuple[float, float, float]]
    # A person placed the areas and should save where they belong after the camera moved.
    review: bool


class PhotoDigits(BaseModel):
    """The digit of each reading area in a photo, or nothing where it is unclear."""

    digits: dict[str, int | None]


class ProfileOut(BaseModel):
    auto_register: bool = False
    rotation: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False
    reference: CaptureOut
    revision: int
    reference_capture_id: str
    regions: list[RegionOut]


class BrightnessRegionOut(BaseModel):
    id: str
    label: str
    width: int
    height: int
    mean_brightness: float
    digit: int | None
    example: int | None
    can_label: bool
    guidance: str


class PreviewOut(BaseModel):
    warnings: list[str]
    dx: int
    dy: int
    status: Literal["needs_review", "unreadable"]
    capture_id: str
    learned_digits: list[int]
    reason: str
    profile_revision: int
    regions: list[BrightnessRegionOut]
    candidate_value: str | None


class BaselineOut(BaseModel):
    capture_id: str | None = None
    candidate: str | None = None
    id: str
    meter_id: str
    value: str
    reason: str
    created_at: str


class CaptureList(BaseModel):
    items: list[CaptureOut]


class DeviceList(BaseModel):
    items: list[DeviceOut]


class MeterList(BaseModel):
    items: list[MeterOut]


class BaselineList(BaseModel):
    items: list[BaselineOut]
    total: int


class BaselineGroup(BaseModel):
    earliest: BaselineOut
    latest: BaselineOut
    earliest_at: str
    count: int
    notes: list[str]


class BaselineGroupList(BaseModel):
    items: list[BaselineGroup]
    total: int


class SystemOut(BaseModel):
    version: str
    recognition_available: bool
    camera_networks_configured: bool
    features: dict[str, bool]


# Browsers can keep a page from before an app update. Its files are gone, so opening a part of
# the interface would fail. This stands in for the missing file and loads the current page.
RELOAD_SCRIPT = """\
const last = Number(sessionStorage.getItem("interface-reload"));
if (Date.now() - last < 60000) throw new Error("This page is outdated. Reload it.");
sessionStorage.setItem("interface-reload", String(Date.now()));
await fetch(location.href, { cache: "reload" }).catch(() => {});
location.reload();
await new Promise(() => {});
export default null;
"""


CAPTURE_ERRORS = (
    (native_camera.CameraUnavailable, "camera_unreachable"),
    (native_camera.CameraIdentityError, "camera_identity_mismatch"),
    (native_camera.CameraAuthenticationError, "camera_key_rejected"),
    (native_camera.InvalidCameraImage, "camera_invalid_jpeg"),
    (native_camera.LightCaptureError, "light_capture_failed"),
    (native_camera.LitPhotoTimeout, "lit_photo_timeout"),
    (native_camera.PhotoDisconnected, "photo_disconnected"),
    (native_camera.CaptureDeadline, "capture_deadline"),
    (native_camera.PhotoTimeout, "photo_timeout"),
)


def capture_error_code(exc: Exception) -> str:
    """Name the reason of a failed photo for the interface."""
    for kind, code in CAPTURE_ERRORS:
        if isinstance(exc, kind):
            return code
    known = {"camera_network_denied", "image_too_large"}
    return str(exc) if str(exc) in known else "snapshot_failed"


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    local_pairing = config.local_camera and not config.ingress and not config.camera_networks
    builds = Builds(config.data_dir)
    credentials = Credentials(builds.keys)
    detected_networks: list[str] = []
    camera_capture_locks = defaultdict(Lock)
    # Background access pauses while a photo waits for its camera.
    waiting_photos: Counter[str] = Counter()
    waiting_photos_lock = Lock()
    reachability_tasks: dict[str, asyncio.Task] = {}
    collection_transfers: dict[str, asyncio.Task] = {}
    idle_synced: dict[str, tuple] = {}
    # When the app started to expect photos from a camera at the current interval.
    expected_photos: dict[str, tuple[tuple[str, int], datetime]] = {}
    overdue_photos: set[str] = set()
    light_searches: dict[str, LightSearch] = defaultdict(LightSearch)
    light_tasks: dict[str, asyncio.Task] = {}
    if not config.ingress:
        builds.port = None
    store = Store(config.data_dir / "meter.sqlite3")

    def individual_networks():
        for device in store.rows("SELECT id FROM devices ORDER BY created_at,rowid"):
            try:
                yield device["id"], credentials.read(device["id"])
            except (OSError, ValueError):
                continue

    def shared_network():
        try:
            return credentials.read(SHARED_NETWORK)
        except (OSError, ValueError):
            return None

    def saved_network(device_id: str) -> Network | None:
        try:
            return credentials.read(device_id)
        except (OSError, ValueError):
            return None

    def network_known(device_id: str) -> bool | None:
        row = store.one("SELECT known FROM camera_networks WHERE device_id=?", (device_id,))
        return bool(row["known"]) if row else None

    def remember_network(device_id: str, network: Network | None) -> None:
        """Keep the network in the firmware of this camera, or note that it is not saved."""
        if network:
            credentials.write(device_id, network)
        store.execute(
            "INSERT INTO camera_networks VALUES(?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET known=excluded.known",
            (device_id, network is not None),
        )
        if not network:
            credentials.path(device_id).unlink(missing_ok=True)

    def update_network(device_id: str) -> Network | None:
        """The network for an update. A wrong one would cut the camera off."""
        known = network_known(device_id)
        if known is None:
            return shared_network() or saved_network(device_id)
        return saved_network(device_id) if known else None

    def updates_automatically(device_id: str) -> bool:
        if store.one("SELECT 1 FROM automatic_updates_off WHERE device_id=?", (device_id,)):
            return False
        if not native_host(device_id):
            return False
        # Without a choice by the user, only a network that is certain is good enough.
        chosen = store.one(
            "SELECT 1 FROM update_plans WHERE device_id=? AND time IS NOT NULL", (device_id,)
        )
        return bool((chosen or network_known(device_id)) and update_network(device_id))

    def confirm_network(device_id: str, seen: native_camera.CameraNetwork) -> None:
        """Earlier versions did not notice when a camera got another network over USB."""
        if not seen.ssid or network_known(device_id) is not None:
            return
        network = saved_network(device_id)
        if network:
            # The network was saved right before the firmware was built. Firmware from another
            # time can contain another password.
            saved_at = datetime.fromtimestamp(credentials.path(device_id).stat().st_mtime, UTC)
            same_build = seen.built and timedelta(minutes=-1) < seen.built - saved_at < SAME_BUILD
            if not same_build or network.ssid != seen.ssid:
                network = None
        if not network:
            # Another camera proves the password of its network.
            others = [
                other
                for ident, other in individual_networks()
                if network_known(ident) and native_host(ident) and other.ssid == seen.ssid
            ]
            if others and all(other == others[0] for other in others):
                network = others[0]
        if network:
            remember_network(device_id, network)
            if not shared_network():
                credentials.write(SHARED_NETWORK, network)

    if store.one("SELECT network_migrated AS n FROM update_settings")["n"] < 2:
        # Until now, automatic updates were off unless someone turned them on.
        store.execute(
            "INSERT OR IGNORE INTO automatic_updates_off "
            "SELECT device_id FROM update_plans WHERE time IS NULL"
        )
        store.execute("UPDATE update_settings SET network_migrated=2")
    # Networks of firmware built for USB. The camera has them once it is connected again.
    usb_networks: dict[str, Network | None] = {}

    broker = BrokerSettings(config.data_dir, config.ingress)
    publications = Publications(store, broker=broker)
    artifacts = config.data_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    analyses = Analyses()
    analysis = AnalysisStore(store, artifacts, analyses)
    gauges = GaugeStore(store, artifacts, analyses)
    virtual = VirtualCameras(store)
    collection = PhotoCollection(store, config.data_dir / "photo-collection", artifacts)
    download_tickets: dict[str, float] = {}
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
    stop = asyncio.Event()
    capture_config_changed = asyncio.Event()
    collection_wanted: dict[str, asyncio.Event] = {}
    # Only a few of the photos that wait for their analysis may take up memory meanwhile.
    imports = asyncio.Semaphore(analyses.size + 1)
    capture_loop: asyncio.AbstractEventLoop | None = None
    tasks: list[asyncio.Task[None]] = []
    # Updates requested in Home Assistant. They run one after the other.
    requested_updates: dict[str, None] = {}

    def request_update(device_id: str) -> None:
        if capture_loop:
            capture_loop.call_soon_threadsafe(requested_updates.setdefault, device_id)

    firmware_entities = FirmwareEntities(config.data_dir / "firmware-entities.json", request_update)
    deleting_cameras: set[str] = set()

    def known_networks() -> list[str]:
        # A configured value always replaces the detected networks.
        return config.camera_networks or detected_networks

    def allowed_networks() -> list[str]:
        # Cameras the user allowed one by one are added in both cases.
        return known_networks() + [
            row["host"] for row in store.rows("SELECT host FROM allowed_cameras")
        ]

    async def detect_networks() -> None:
        networks = await asyncio.to_thread(camera_networks.detect)
        # Keep the last known networks while the Supervisor does not answer.
        if networks is not None:
            detected_networks[:] = networks

    async def monitor_networks() -> None:
        while True:
            await asyncio.sleep(600 if detected_networks else 30)
            await detect_networks()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal capture_loop
        capture_loop = asyncio.get_running_loop()
        # Most threads only wait for a camera. The default on a small server is six, so a few
        # cameras that do not answer would hold up everything else.
        capture_loop.set_default_executor(ThreadPoolExecutor(32))
        store.execute(
            "UPDATE jobs SET state='failed',error_code='interrupted_on_restart',"
            "updated_at=? WHERE state='running'",
            (now(),),
        )
        store.execute("UPDATE update_plans SET result='interrupted' WHERE result='running'")
        if config.ingress and not config.camera_networks:
            await detect_networks()
            tasks.append(asyncio.create_task(monitor_networks()))
        tasks.append(asyncio.create_task(monitor_camera_reachability()))
        if config.worker_enabled:
            queued = store.rows("SELECT id FROM jobs WHERE state='queued' ORDER BY created_at")
            for row in queued[:32]:
                queue.put_nowait(row["id"])
            for row in queued[32:]:
                store.execute(
                    "UPDATE jobs SET state='failed',error_code='queue_full_on_restart',"
                    "updated_at=? WHERE id=?",
                    (now(), row["id"]),
                )
            tasks.append(asyncio.create_task(worker()))
            tasks.append(asyncio.create_task(scheduler()))
            tasks.append(asyncio.create_task(collect_autonomous_captures()))
            tasks.append(asyncio.create_task(retry_publications()))
            tasks.append(asyncio.create_task(clean_storage()))
            tasks.append(asyncio.create_task(publish_firmware()))
        yield
        stop.set()
        capture_loop = None
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        await asyncio.to_thread(analyses.close)
        # A running photo cannot be cancelled, but it must not outlive the database.
        await asyncio.gather(*light_tasks.values(), return_exceptions=True)
        await builds.close()
        await asyncio.to_thread(firmware_entities.close)
        store.close()

    app = FastAPI(
        title="AI on the HA",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = config
    app.state.builds = builds

    if config.ingress:

        @app.middleware("http")
        async def restrict_ingress(request: Request, call_next):
            # Trust the socket peer only. The launcher disables forwarded IP rewriting.
            if not request.client or request.client.host != "172.30.32.2":
                return Response(status_code=403)
            if request.method not in {"GET", "HEAD"} and request.headers.get("x-meter-ui") != "1":
                return Response(status_code=403)
            return await call_next(request)

    def auth(authorization: Annotated[str | None, Header()] = None) -> None:
        if config.ingress:
            return
        if (
            not config.api_token
            or not authorization
            or not authorization.startswith("Bearer ")
            or not secrets_equal(authorization[7:], config.api_token)
        ):
            raise HTTPException(
                401,
                detail={"code": "unauthorized", "message": "A valid bearer token is required."},
                headers={"WWW-Authenticate": "Bearer"},
            )

    def item(table: str, ident: str, label: str) -> dict:
        if table == "devices" and ident in deleting_cameras:
            raise HTTPException(409, "Camera deletion is in progress.")
        row = store.one(f"SELECT * FROM {table} WHERE id=?", (ident,))
        if not row:
            raise HTTPException(
                404, detail={"code": "not_found", "message": f"{label} was not found."}
            )
        return row

    def cap_bytes(capture_id: str) -> tuple[dict, bytes]:
        try:
            with store.lock:
                cap = item("captures", capture_id, "Capture")
                if not cap["artifact"]:
                    raise FileNotFoundError("Photo was released")
                data = (artifacts / cap["artifact"]).read_bytes()
        except (OSError, ImageError) as exc:
            raise HTTPException(
                409,
                detail={
                    "code": "artifact_unavailable",
                    "message": "Capture image is missing or invalid.",
                },
            ) from exc
        return cap, data

    def cap_image(capture_id: str):
        cap, data = cap_bytes(capture_id)
        try:
            return cap, decode_jpeg(data)
        except ImageError as exc:
            raise HTTPException(409, "The saved image is damaged.") from exc

    @app.get("/api/v1/diagnostics", dependencies=[Depends(auth)])
    def support_report():
        return JSONResponse(
            diagnostics.report(store, config.data_dir, APP_VERSION),
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="meter-diagnostics.json"',
            },
        )

    @app.get(
        "/api/v1/photo-collection", response_model=PhotoCollectionOut, dependencies=[Depends(auth)]
    )
    def photo_collection():
        return collection.status()

    @app.put(
        "/api/v1/photo-collection", response_model=PhotoCollectionOut, dependencies=[Depends(auth)]
    )
    def switch_photo_collection(body: PhotoCollectionInput):
        collection.switch(body.active)
        return collection.status()

    @app.delete(
        "/api/v1/photo-collection", response_model=PhotoCollectionOut, dependencies=[Depends(auth)]
    )
    def delete_photo_collection():
        collection.remove()
        return collection.status()

    @app.post(
        "/api/v1/photo-collection/download",
        response_model=PhotoCollectionDownload,
        dependencies=[Depends(auth)],
    )
    def prepare_photo_download():
        """A browser can save a large file directly only from a link, which carries no key."""
        moment = monotonic()
        for ticket in [key for key, end in download_tickets.items() if end < moment]:
            download_tickets.pop(ticket, None)
        ticket = secrets.token_urlsafe(24)
        download_tickets[ticket] = moment + 300
        return {"ticket": ticket}

    @app.get("/api/v1/photo-collection/download/{ticket}")
    def download_photos(ticket: str):
        if download_tickets.get(ticket, 0) < monotonic():
            raise HTTPException(404, "This download link has expired. Start the download again.")
        return StreamingResponse(
            collection.archive(diagnostics.report(store, config.data_dir, APP_VERSION)),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="meter-diagnostics.zip"'},
        )

    def storage_keep():
        if config.ingress:
            return config.keep_per_meter if config.keep_per_meter in (1, 3, 10) else 3
        row = store.one("SELECT keep_per_meter FROM storage_settings WHERE id=1")
        return (
            row["keep_per_meter"]
            if row
            else (config.keep_per_meter if config.keep_per_meter in (1, 3, 10) else 3)
        )

    @app.put("/api/v1/storage", response_model=StorageOut, dependencies=[Depends(auth)])
    def update_storage(body: StorageInput):
        if config.ingress:
            raise HTTPException(403, "Managed in Home Assistant add-on settings")
        with store.lock:
            store.execute(
                "INSERT INTO storage_settings VALUES(1,?) ON CONFLICT(id) DO UPDATE "
                "SET keep_per_meter=excluded.keep_per_meter",
                (body.keep_per_meter,),
            )
            retention.prune(store, artifacts, storage_keep())
            return storage()

    @app.get("/api/v1/storage", response_model=StorageOut, dependencies=[Depends(auth)])
    def storage():
        return {
            **retention.usage(store, artifacts),
            "keep_per_meter": storage_keep(),
            "editable": not config.ingress,
        }

    def reconcile_storage():
        with store.lock:
            retention.prune(store, artifacts, storage_keep())
            retention.sweep_orphans(store, artifacts)
        collection.expire()
        readings.forget_old(store, int(datetime_now().timestamp()))

    async def clean_storage():
        while not stop.is_set():
            try:
                await asyncio.to_thread(reconcile_storage)
            except Exception:
                logger.warning("Storage cleanup failed")
            await asyncio.sleep(3600)

    @app.middleware("http")
    async def private_api_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        elif response.status_code == 404 and request.url.path.startswith("/assets/"):
            headers = {"Cache-Control": "no-store"}
            if request.url.path.endswith(".js"):
                return Response(RELOAD_SCRIPT, media_type="text/javascript", headers=headers)
            if request.url.path.endswith(".css"):
                return Response("", media_type="text/css", headers=headers)
        elif response.headers.get("content-type", "").startswith("text/html"):
            # The page names the files of one app version. Check it again after an update.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(AnalysisError)
    async def analysis_error(_: Request, exc: AnalysisError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "request_failed", "message": str(exc.detail)}
        )
        return JSONResponse({"error": detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return JSONResponse(
            {
                "error": {
                    "code": "invalid_request",
                    "message": "Request validation failed.",
                    "fields": [
                        {
                            "field": ".".join(str(x) for x in e["loc"] if x != "body"),
                            "message": e["msg"],
                        }
                        for e in exc.errors()
                    ],
                }
            },
            status_code=422,
        )

    @app.get("/health")
    @app.get("/api/v1/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/v1/openapi.json", dependencies=[Depends(auth)])
    def openapi():
        return app.openapi()

    @app.get("/api/v1/settings/mqtt", response_model=BrokerStatus, dependencies=[Depends(auth)])
    def get_mqtt_settings():
        return broker.status()

    @app.put("/api/v1/settings/mqtt", response_model=BrokerStatus, dependencies=[Depends(auth)])
    def put_mqtt_settings(body: BrokerInput):
        if config.ingress:
            raise HTTPException(403, "MQTT settings are managed by the Home Assistant add-on.")
        if broker.save(body):
            publications.refresh()
        return broker.status()

    @app.post("/api/v1/settings/mqtt/test", response_model=BrokerTest, dependencies=[Depends(auth)])
    def test_mqtt_settings(body: BrokerInput | None = None):
        if config.ingress and body is not None:
            raise HTTPException(403, "MQTT settings are managed by the Home Assistant add-on.")
        return broker.test(body)

    @app.get("/api/v1/system", response_model=SystemOut, dependencies=[Depends(auth)])
    def system():
        return {
            "version": APP_VERSION,
            "recognition_available": True,
            "camera_networks_configured": bool(known_networks()),
            "features": {
                "image_upload": False,
                "calibration": True,
                "automatic_readings": False,
                "snapshot_capture": True,
                "firmware_build": bool(builds.cli),
                "native_camera": True,
                "local_camera_pairing": local_pairing,
                "mqtt": broker.configured(),
            },
        }

    def insert_camera(device_id, name, source: CameraSource):
        created = now()
        board = source.board
        store.db.execute(
            "INSERT INTO devices VALUES(?,?,?,?,?)",
            (device_id, name, source.snapshot_url, board, created),
        )
        if source.instrument:
            virtual.add(device_id, source.instrument)
        profile = BOARD_PROFILES.get(board)
        if source.instrument or profile and profile.led_pin is not None:
            store.db.execute(
                "INSERT INTO photo_settings VALUES(?,?)",
                (device_id, PhotoSettings(flash=100).model_dump_json()),
            )
        store.db.execute("INSERT INTO automatic_light VALUES(?)", (device_id,))

        return created

    @app.post(
        "/api/v1/devices", status_code=201, response_model=DeviceOut, dependencies=[Depends(auth)]
    )
    def create_device(body: DeviceCreate):
        if body.board == "external-camera" and not body.snapshot_url:
            raise HTTPException(
                422, detail={"code": "snapshot_required", "message": "Enter a camera snapshot URL."}
            )
        ident = store.uid()
        with store.lock, store.db:
            created = insert_camera(ident, body.name, body)
        return {
            "id": ident,
            "name": body.name,
            "snapshot_url": body.snapshot_url,
            "board": body.board,
            "instrument": body.instrument,
            "created_at": created,
        }

    def native_host(device_id):
        row = store.one("SELECT host FROM native_cameras WHERE device_id=?", (device_id,))
        return row["host"] if row else None

    def camera_connected(device_id) -> bool:
        device = item("devices", device_id, "Device")
        return bool(
            device["snapshot_url"]
            or device["board"] == virtual_cameras.BOARD
            or native_host(device_id)
        )

    def require_address(device_id) -> None:
        if item("devices", device_id, "Device")["board"] == virtual_cameras.BOARD:
            raise HTTPException(409, "A virtual camera has no address.")

    def check_instrument(instrument: Instrument | None, quantity: str, unit: str) -> None:
        """The meter of a virtual camera measures what its instrument shows."""
        if instrument and (quantity, unit) != (instrument.quantity, instrument.unit):
            raise HTTPException(422, "The meter does not match the instrument of this camera.")

    def allowed(host):
        address = ipaddress.ip_address(host)
        return any(address in ipaddress.ip_network(n, strict=False) for n in allowed_networks())

    @app.get("/api/v1/devices/{device_id}/photo-settings", dependencies=[Depends(auth)])
    def photo_settings(device_id: str) -> PhotoSettings:
        item("devices", device_id, "Device")
        row = store.one("SELECT settings FROM photo_settings WHERE device_id=?", (device_id,))
        return PhotoSettings.model_validate_json(row["settings"]) if row else PhotoSettings()

    @app.put("/api/v1/devices/{device_id}/photo-settings", dependencies=[Depends(auth)])
    def save_photo_settings(device_id: str, body: PhotoSettings) -> PhotoSettings:
        check_photo_settings(device_id, body)
        with store.lock, store.db:
            if photo_settings(device_id) != body:
                # From now on the light is a personal choice that the app must not replace.
                store.db.execute("DELETE FROM automatic_light WHERE device_id=?", (device_id,))
            if body == PhotoSettings(flash=100):
                # The original light hands the choice back to the app.
                store.db.execute("INSERT OR IGNORE INTO automatic_light VALUES(?)", (device_id,))
            write_photo_settings(device_id, body)
        notify_capture_config()
        return body

    def write_photo_settings(device_id: str, settings: PhotoSettings):
        store.db.execute(
            "INSERT OR REPLACE INTO photo_settings VALUES(?,?)",
            (device_id, settings.model_dump_json()),
        )

    def replace_automatic_light(device_id: str, previous: PhotoSettings, better: PhotoSettings):
        """Keep better light unless somebody chose the current one."""
        check_photo_settings(device_id, better)
        with store.lock, store.db:
            if photo_settings(device_id) != previous or not store.one(
                "SELECT 1 FROM automatic_light WHERE device_id=?", (device_id,)
            ):
                return
            write_photo_settings(device_id, better)
        notify_capture_config()

    def check_photo_settings(device_id: str, body: PhotoSettings):
        device = item("devices", device_id, "Device")
        if device["board"] == virtual_cameras.BOARD:
            return
        profile = BOARD_PROFILES.get(device["board"])
        if body.flash and (not profile or profile.led_pin is None):
            raise HTTPException(409, "This board has no flash that the app can control.")
        identity = store.one("SELECT version FROM native_cameras WHERE device_id=?", (device_id,))
        if not identity:
            raise HTTPException(409, "Connect a camera first.")
        if body.flash not in (0, 100) and not supports_dimming(identity["version"]):
            raise HTTPException(409, "Update camera firmware to adjust the flash intensity.")

    # The last unprocessed photo of each camera, to show other picture settings without a new one.
    raw_photos: dict[str, tuple[dict[str, int], float, bytes]] = {}
    # Only the latest trial photo of a camera can be checked and saved.
    trial_photos: dict[str, TrialPhoto] = {}

    @app.post(
        "/api/v1/devices/{device_id}/trial-photo",
        dependencies=[Depends(auth)],
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}}}},
    )
    def trial_photo(
        device_id: str,
        body: PhotoSettings,
        trial_id: Annotated[str | None, Query(max_length=64)] = None,
        rotation: Annotated[int, Query(ge=-180, le=180)] = 0,
        flip_horizontal: bool = False,
        flip_vertical: bool = False,
        fresh: bool = False,
    ):
        """Show the effect of photo settings without saving them or storing the photo.

        The last photo is used again if the camera would expose it the same way, unless a fresh
        one is requested.
        """
        check_photo_settings(device_id, body)
        host = native_host(device_id)
        if host and not (local_pairing or allowed(host)):
            raise HTTPException(409, "Connect a camera first.")
        raw = raw_photos.get(device_id)
        reusable = raw and raw[0] == body.device_parameters(0) and monotonic() - raw[1] < 300
        if raw and reusable and not fresh:
            image = body.enhance(decode_jpeg(raw[2]))
        else:
            try:
                _, image, _ = requested_photo(device_id, host, body)
            except native_camera.CameraError as exc:
                raise failed_photo(exc) from exc
        if trial_id:
            trial_photos[device_id] = TrialPhoto(trial_id, body, encode_jpeg(image))
        return Response(
            encode_jpeg(orient(image, rotation, flip_horizontal, flip_vertical)),
            media_type="image/jpeg",
        )

    def requested_photo(device_id, host, settings: PhotoSettings):
        """Take a photo for somebody who is waiting, and repeat it after a brief interruption."""
        try:
            return camera_image(device_id, host, settings=settings)
        except (native_camera.PhotoDisconnected, native_camera.CameraUnavailable):
            return camera_image(device_id, host, settings=settings)

    def failed_photo(exc: Exception) -> HTTPException:
        return HTTPException(502, {"code": capture_error_code(exc), "message": str(exc)})

    async def network_photo(url: str) -> bytes:
        async with asyncio.timeout(15):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(8.0), follow_redirects=False, trust_env=False
            ) as client:
                async with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    payload = bytearray()
                    async for part in resp.aiter_bytes():
                        payload.extend(part)
                        if len(payload) > 8 * 1024 * 1024:
                            raise RuntimeError("image_too_large")
        return bytes(payload)

    @app.post(
        "/api/v1/devices/{device_id}/current-photo",
        dependencies=[Depends(auth)],
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}}}},
    )
    async def current_photo(
        device_id: str, flash: Annotated[int | None, Query(ge=0, le=100)] = None
    ):
        """Show what the camera sees, unchanged and without storing the photo or reading it.

        Another light than the saved one only applies to this photo.
        """
        device = item("devices", device_id, "Device")
        if not camera_connected(device_id):
            raise HTTPException(409, "Connect a camera first.")
        # The light belongs to the camera. Everything else is added by the app.
        untouched = photo_settings(device_id).model_copy(
            update={"brightness": 100, "contrast": 100, "sharpness": 100}
        )
        if flash is not None:
            untouched = untouched.model_copy(update={"flash": flash})
            check_photo_settings(device_id, untouched)
        host = native_host(device_id)
        url = None if host else device["snapshot_url"]
        address = host or urlsplit(url or "").hostname
        try:
            if address and not (host and local_pairing) and not allowed(address):
                raise RuntimeError("camera_network_denied")
            if url:
                data = await network_photo(url)
                await asyncio.to_thread(decode_jpeg, data)
            else:
                data, _, _ = await asyncio.to_thread(requested_photo, device_id, host, untouched)
        except (
            native_camera.CameraError,
            httpx.HTTPError,
            ImageError,
            RuntimeError,
            TimeoutError,
        ) as exc:
            raise failed_photo(exc) from exc
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    def current_trial(meter_id, trial_id) -> TrialPhoto:
        trial = trial_photos.get(item("meters", meter_id, "Meter")["device_id"])
        if trial is None or trial.id != trial_id:
            raise AnalysisError(409, "trial_outdated", "Take a new trial photo and try again.")
        return trial

    def notify_capture_config():
        # Synchronous FastAPI handlers run outside the scheduler's event loop.
        loop = capture_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(capture_config_changed.set)

    def device_capture_interval(device_id):
        row = store.one(
            "SELECT min(interval_seconds) AS interval_seconds FROM meters "
            "WHERE device_id=? AND enabled=1",
            (device_id,),
        )
        return row["interval_seconds"] or 0

    @contextmanager
    def camera_for_photo(device_id):
        """Interrupt background access and keep it away until the photo is done."""

        def yield_camera():
            for background in (reachability_tasks, collection_transfers):
                task = background.get(device_id)
                if task:
                    task.cancel()

        with waiting_photos_lock:
            waiting_photos[device_id] += 1
        try:
            loop = capture_loop
            if loop and loop.is_running():
                loop.call_soon_threadsafe(yield_camera)
            with camera_capture_locks[device_id]:
                yield
        finally:
            with waiting_photos_lock:
                waiting_photos[device_id] -= 1

    def reserve_for_background(device_id):
        return not waiting_photos[device_id] and camera_capture_locks[device_id].acquire(
            blocking=False
        )

    def camera_updating(device_id):
        return builds.status(device_id).state in ("checking", "uploading", "reconnecting")

    def camera_image(
        device_id, host, pairing=False, verifying=False, replace_device_id=None, settings=None
    ):
        if not verifying and camera_updating(device_id):
            # A photo would compete with the firmware transfer for the camera.
            raise HTTPException(409, "Wait for the camera's current operation to finish.")
        settings = settings or photo_settings(device_id)
        if drawn := virtual.row(device_id):
            data = encode_jpeg(settings.enhance(virtual.photo(drawn, settings)))
            return data, decode_jpeg(data), None
        options = {"flash": settings.flash} if settings.flash and not verifying else {}
        with camera_for_photo(device_id):
            identity = store.one(
                "SELECT version,mac FROM native_cameras WHERE device_id=?", (device_id,)
            )
            if (
                identity
                and native_camera.supports_autonomous_capture(identity["version"])
                and not pairing
            ):
                options = {
                    **options,
                    "parameters": settings.device_parameters(device_capture_interval(device_id)),
                    "expected_mac": identity["mac"],
                }
            key = builds.identity(device_id)["api_encryption_key"]
            name = hostname(device_id)
            started = monotonic()
            try:
                frame = native_camera.snapshot(host, key, name, **options)
            except native_camera.PhotoDisconnected:
                # A quick dropped session can recover within the interactive latency budget.
                if not pairing or monotonic() - started > 2:
                    raise
                frame = native_camera.snapshot(host, key, name, **options)
        data = frame.jpeg
        try:
            original = decode_jpeg(data)
        except ImageError as exc:
            raise native_camera.InvalidCameraImage("The camera sent an invalid JPEG.") from exc
        if not pairing:
            raw_photos[device_id] = settings.device_parameters(0), monotonic(), data
        image = settings.enhance(original)
        if image is not original:
            data = encode_jpeg(image)
            image = decode_jpeg(data)
        with store.lock, store.db:
            item("devices", device_id, "Device")
            existing = store.one(
                "SELECT mac,host FROM native_cameras WHERE device_id=?", (device_id,)
            )
            if not pairing and (not existing or existing["host"] != host):
                raise native_camera.CameraError("Camera address changed")
            if existing and existing["mac"] != frame.mac:
                raise native_camera.CameraIdentityError("Camera identity changed")
            if pairing:
                owner = store.one(
                    "SELECT d.id,d.name FROM native_cameras n JOIN devices d ON d.id=n.device_id "
                    "WHERE n.mac=? AND d.id<>?",
                    (frame.mac, device_id),
                )
                if owner:
                    if replace_device_id != owner["id"]:
                        raise CameraAlreadyAssigned(owner["id"], owner["name"])
                    if builds.status(owner["id"]).state in {
                        "building",
                        "checking",
                        "uploading",
                        "reconnecting",
                    } or store.one(
                        "SELECT 1 FROM jobs j JOIN meters m ON j.meter_id=m.id "
                        "WHERE m.device_id=? AND j.state IN ('queued','running')",
                        (owner["id"],),
                    ):
                        raise HTTPException(
                            409, "Wait for the camera's current operation to finish."
                        )
                    store.db.execute(
                        "UPDATE meters SET enabled=0 WHERE device_id=?", (owner["id"],)
                    )
                    store.db.execute("DELETE FROM native_cameras WHERE device_id=?", (owner["id"],))
            store.db.execute(
                "INSERT INTO native_cameras VALUES(?,?,?,?,?) ON CONFLICT(device_id) "
                "DO UPDATE SET host=excluded.host,version=excluded.version,"
                "checked_at=excluded.checked_at",
                (device_id, host, frame.mac, frame.version, now()),
            )
        if pairing:
            if device_id in usb_networks:
                remember_network(device_id, usb_networks.pop(device_id))
            # The camera is online, so the network saved during its setup works.
            if not shared_network() and (network := saved_network(device_id)):
                credentials.write(SHARED_NETWORK, network)
        notify_capture_config()
        return data, image, frame.version

    def fully_read(meter_id, image, regions):
        frame = Frame("", "", 0, tuple(regions), image, image, (), datetime_now(), None, None)
        result = analysis.calculate(analyze, frame, priority=Priority.PREVIEW, meter_id=meter_id)
        return all(region.digit is not None for region in result.regions)

    def has_reading_areas(meter_id, image):
        upright = find_orientation(meter_id, image)
        turned = orient(image, *upright, False) if upright else image
        return bool(find_regions(meter_id, turned)[0])

    def find_orientation(meter_id, image):
        return analysis.calculate(
            detect_orientation, image, priority=Priority.PREVIEW, meter_id=meter_id
        )

    def find_regions(meter_id, image):
        return analysis.calculate(
            suggest_regions, image, priority=Priority.PREVIEW, meter_id=meter_id
        )

    def shares_camera(meter_id, device_id):
        return bool(
            store.one("SELECT 1 FROM meters WHERE device_id=? AND id<>?", (device_id, meter_id))
        )

    def improve_first_photos(meter, host, photo):
        """Find usable light during setup, unless the controls were already adjusted."""
        device_id = meter["device_id"]
        settings = photo_settings(device_id)
        identity = store.one("SELECT version FROM native_cameras WHERE device_id=?", (device_id,))
        if (
            settings != PhotoSettings(flash=100)
            # Another meter may already be set up in this light.
            or (meter["quantity"] == "gauge" and shares_camera(meter["id"], device_id))
            or profile_has_regions(meter["id"], meter["profile_revision"])
            or not virtual.row(device_id)
            and not (identity and native_camera.supports_autonomous_capture(identity["version"]))
        ):
            return photo
        kept = photo, settings
        for _ in range(2):
            better = settings.corrected_for(photo[1])
            guess = better is None
            if guess:
                if meter["quantity"] == "gauge" or has_reading_areas(meter["id"], photo[1]):
                    break
                better = settings.other_light()
            if better is None:
                break
            try:
                photo = camera_image(device_id, host, settings=better)
            except native_camera.CameraError:
                logger.warning("Light correction stopped, the previous photo is kept")
                break
            settings = better
            # Different light is only an attempt, so it has to show the meter.
            if not guess or has_reading_areas(meter["id"], photo[1]):
                kept = photo, settings
        photo, settings = kept
        if settings != PhotoSettings(flash=100):
            replace_automatic_light(device_id, PhotoSettings(flash=100), settings)
        return photo

    @app.get(
        "/api/v1/wifi-networks", dependencies=[Depends(auth)], response_model_exclude_none=True
    )
    def wifi_networks() -> list[SavedNetworkOption]:
        entries = list(individual_networks())
        if network := shared_network():
            entries.insert(0, (SHARED_NETWORK, network))
        grouped: dict[str, list[tuple[str, Network]]] = {}
        for device_id, network in entries:
            group = grouped.setdefault(network.ssid, [])
            if all(other.password != network.password for _, other in group):
                group.append((device_id, network))
        options = []
        for ssid, group in sorted(grouped.items(), key=lambda entry: entry[0].casefold()):
            for device_id, _ in group:
                name = None
                if len(group) > 1 and device_id != SHARED_NETWORK:
                    name = item("devices", device_id, "Device")["name"]
                options.append(SavedNetworkOption(device_id=device_id, ssid=ssid, camera_name=name))
        return options

    @app.get(
        "/api/v1/devices/{device_id}/firmware",
        response_model=BuildStatus,
        dependencies=[Depends(auth)],
    )
    def build_status(device_id: str):
        device = item("devices", device_id, "Device")
        status = builds.status(device_id)
        if device["board"] not in BOARD_PROFILES:
            return status.model_copy(update={"available": False})
        return status

    @app.post(
        "/api/v1/devices/{device_id}/firmware",
        response_model=BuildStatus,
        status_code=202,
        dependencies=[Depends(auth)],
    )
    async def build_firmware(device_id: str, body: Network | SavedNetwork, remember: bool = False):
        device = item("devices", device_id, "Device")
        if device["board"] not in BOARD_PROFILES:
            raise HTTPException(409, "This camera does not use managed firmware.")
        if not builds.cli:
            raise HTTPException(503, "Install ESPHome on the server first.")
        if isinstance(body, SavedNetwork):
            if body.device_id != SHARED_NETWORK:
                item("devices", body.device_id, "Device")
            remember = True
            try:
                body = credentials.read(body.device_id)
            except (OSError, ValueError) as exc:
                raise HTTPException(
                    409, "Saved Wi-Fi is unavailable. Choose another network."
                ) from exc
        try:
            if builds.task and not builds.task.done():
                raise RuntimeError("Another firmware build is in progress.")
            network = body if remember or body == shared_network() else None
            if not native_host(device_id):
                remember_network(device_id, network)
            elif not (network_known(device_id) and saved_network(device_id) == body):
                # Nobody knows yet whether this firmware gets installed.
                remember_network(device_id, None)
                usb_networks[device_id] = network
            return builds.start(device, body)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    def can_update(host):
        return bool(
            builds.cli
            and host
            and (
                local_pairing
                or ((config.ingress or config.bench_ota or config.local_camera) and allowed(host))
            )
        )

    def update_available(board, host, version) -> bool:
        return bool(board in BOARD_PROFILES and can_update(host) and newer_than(version))

    def camera_firmware() -> list[CameraFirmware]:
        cameras = []
        for row in store.rows(
            "SELECT d.id,d.name,d.board,n.host,n.version,p.result FROM devices d "
            "JOIN native_cameras n ON n.device_id=d.id "
            "LEFT JOIN update_plans p ON p.device_id=d.id"
        ):
            available = update_available(row["board"], row["host"], row["version"])
            running = row["result"] == "running"
            cameras.append(
                CameraFirmware(
                    id=row["id"],
                    name=row["name"],
                    installed=row["version"],
                    latest=FIRMWARE_VERSION if available else row["version"],
                    installable=update_network(row["id"]) is not None,
                    updating=running or row["id"] in requested_updates,
                    percent=(builds.status(row["id"]).percent or None) if running else None,
                )
            )
        return cameras

    def start_requested_update() -> None:
        if not requested_updates or (builds.task and not builds.task.done()):
            return
        device_id = next(iter(requested_updates))
        del requested_updates[device_id]
        try:
            launch_update(device_id, None)
        except HTTPException as exc:
            logger.warning("Update requested in Home Assistant not started: %s", exc.detail)

    async def publish_firmware() -> None:
        checked = -60.0
        while not stop.is_set():
            try:
                start_requested_update()
                if monotonic() - checked >= 30:
                    settings = await asyncio.to_thread(broker.effective)
                    checked = monotonic()
                    # The Supervisor may be unable to name the broker for a moment.
                    if mqtt_configured(settings) or not config.ingress:
                        await asyncio.to_thread(firmware_entities.connect, settings)
                # Without a known network, the app cannot tell whether an update is possible.
                if known_networks() or not config.ingress:
                    await asyncio.to_thread(firmware_entities.update, camera_firmware())
            except Exception as exc:
                logger.warning("Firmware updates not sent: %s", type(exc).__name__)
            await asyncio.sleep(2)

    def global_plan() -> Plan:
        return Plan(**store.one("SELECT time,zone FROM update_settings"))

    @app.get("/api/v1/update-settings", dependencies=[Depends(auth)])
    async def global_update_info() -> GlobalUpdateInfo:
        network = shared_network()
        return GlobalUpdateInfo(
            **global_plan().model_dump(),
            saved=network is not None,
            ssid=network.ssid if network else None,
            legacy_saved=sum(1 for _ in individual_networks()),
        )

    @app.put("/api/v1/update-settings", dependencies=[Depends(auth)])
    async def save_global_updates(body: GlobalPreferences) -> GlobalUpdateInfo:
        if body.forget and body.network:
            raise HTTPException(422, "Choose whether to save or forget Wi-Fi details.")
        plan = global_plan()
        if body.forget:
            credentials.path(SHARED_NETWORK).unlink(missing_ok=True)
            for device in store.rows("SELECT id FROM devices"):
                credentials.path(device["id"]).unlink(missing_ok=True)
            store.execute("UPDATE update_plans SET time=NULL")
            store.execute("DELETE FROM camera_networks")
        elif body.network:
            network = body.network
            if not isinstance(network, Network):
                previous = shared_network()
                if previous is None:
                    raise HTTPException(409, "Enter a Wi-Fi password.")
                network = Network(ssid=network.ssid, password=previous.password)
            credentials.write(SHARED_NETWORK, network)
            # Saving is a decision for all cameras whose own network is not known.
            store.execute("DELETE FROM camera_networks WHERE known=0")
        store.execute(
            "UPDATE update_settings SET time=?,zone=?",
            (
                body.time or plan.time,
                body.zone if "zone" in body.model_fields_set else plan.zone,
            ),
        )
        return await global_update_info()

    @app.get("/api/v1/devices/{device_id}/updates", dependencies=[Depends(auth)])
    async def update_info(device_id: str) -> UpdateInfo:
        item("devices", device_id, "Device")
        row = store.one("SELECT attempted,result FROM update_plans WHERE device_id=?", (device_id,))
        enabled = updates_automatically(device_id)
        plan = global_plan()
        result = row["result"] if row else None
        status = builds.status(device_id)
        return UpdateInfo(
            time=plan.time if enabled else None,
            zone=plan.zone,
            result=result,
            progress=status
            if result == "running" or (result == "failed" and status.state == "failed")
            else None,
            attempted=row["attempted"] if row else None,
            enabled=enabled,
            saved=update_network(device_id) is not None,
            available=can_update(native_host(device_id)),
            target=FIRMWARE_VERSION,
        )

    @app.put("/api/v1/devices/{device_id}/updates", dependencies=[Depends(auth)])
    async def save_updates(device_id: str, body: Preferences) -> UpdateInfo:
        info = await update_info(device_id)
        if body.enabled is not None:
            if body.model_fields_set - {"enabled"}:
                raise HTTPException(422, "Save shared update settings in Settings.")
            if body.enabled and not info.enabled and not (info.available and info.saved):
                raise HTTPException(
                    409,
                    "Enter the Wi-Fi password again in Settings to use this Wi-Fi for all cameras."
                    if info.available and shared_network()
                    else "Save Wi-Fi in Settings before enabling automatic updates.",
                )
            plan = global_plan()
            time = plan.time if body.enabled else None
        else:
            if body.time and (
                body.forget or not info.available or not (body.network or info.saved)
            ):
                raise HTTPException(409, "Save Wi-Fi details before scheduling updates.")
            if body.forget:
                credentials.path(device_id).unlink(missing_ok=True)
            elif body.network:
                if not info.available:
                    raise HTTPException(409, "Wireless update unavailable for this camera.")
                credentials.write(device_id, body.network)
                store.execute("DELETE FROM camera_networks WHERE device_id=?", (device_id,))
            if body.time:
                store.execute("UPDATE update_settings SET time=?,zone=?", (body.time, body.zone))
            plan = global_plan()
            time = body.time
        if time:
            store.execute("DELETE FROM automatic_updates_off WHERE device_id=?", (device_id,))
        elif body.enabled is False or "time" in body.model_fields_set:
            store.execute("INSERT OR IGNORE INTO automatic_updates_off VALUES(?)", (device_id,))
        store.execute(
            "INSERT INTO update_plans(device_id,time,zone) VALUES(?,?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET time=excluded.time,zone=excluded.zone",
            (device_id, time, plan.zone),
        )
        return await update_info(device_id)

    def launch_update(device_id, body, day=None, remember=False):
        device = item("devices", device_id, "Device")
        host = native_host(device_id)
        if device["board"] not in BOARD_PROFILES or not can_update(host):
            raise HTTPException(409, "Wireless update unavailable for this camera.")
        identity = store.one("SELECT version FROM native_cameras WHERE device_id=?", (device_id,))
        if not identity or not newer_than(identity["version"]):
            raise HTTPException(409, "Wireless update unavailable for this camera.")
        remember = remember or body is None
        network = body or update_network(device_id)
        if network is None:
            raise HTTPException(409, "Save Wi-Fi details before scheduling updates.")
        unchanged = network_known(device_id) and saved_network(device_id) == network

        entered = body is not None

        def probe():
            version = camera_image(device_id, host, verifying=True)[2]
            if newer_than(version) and not entered:
                check_network()
            return version

        def check_network():
            """A camera that was moved over USB must not get its old network back."""
            with camera_for_photo(device_id):
                key = builds.identity(device_id)["api_encryption_key"]
                seen = asyncio.run(native_camera.network(host, key, hostname(device_id)))
            confirm_network(device_id, seen)
            if network_known(device_id) and saved_network(device_id) == network:
                certain = seen.ssid in (None, network.ssid)
            else:
                certain = seen.ssid == network.ssid and network == shared_network()
            if not certain:
                remember_network(device_id, None)
                raise UncertainNetwork

        try:
            status = builds.start(device, network, (host, probe))
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        if network_known(device_id) and not unchanged:
            # The camera can have either network until the update has finished.
            remember_network(device_id, None)
        store.execute(
            "INSERT INTO update_plans(device_id,zone,attempted,result) VALUES(?,'UTC',?,'running') "
            "ON CONFLICT(device_id) DO UPDATE SET "
            "attempted=coalesce(excluded.attempted,attempted),result='running'",
            (device_id, day),
        )

        def finished(task):
            if task.cancelled():
                return
            result = "succeeded" if builds.status(device_id).state == "succeeded" else "failed"
            if result == "succeeded":
                usb_networks.pop(device_id, None)
                remember_network(device_id, network if remember else None)
            store.execute("UPDATE update_plans SET result=? WHERE device_id=?", (result, device_id))

        assert builds.task
        builds.task.add_done_callback(finished)
        return status

    @app.post(
        "/api/v1/devices/{device_id}/firmware/update",
        response_model=BuildStatus,
        status_code=202,
        dependencies=[Depends(auth)],
    )
    async def update_camera(device_id: str, body: Network | None = None, remember: bool = False):
        return launch_update(device_id, body, remember=remember)

    def scheduled_updates(instant):
        if builds.task and not builds.task.done():
            return
        plan = global_plan()
        for row in store.rows(
            "SELECT n.device_id,n.host,n.version,p.attempted FROM native_cameras n "
            "LEFT JOIN update_plans p ON p.device_id=n.device_id ORDER BY n.device_id"
        ):
            ident = row["device_id"]
            day = plan.due(instant, row["attempted"])
            if not day or not can_update(row["host"]) or not newer_than(row["version"]):
                continue
            if not updates_automatically(ident):
                continue
            if store.one(
                "SELECT 1 FROM jobs j JOIN meters m ON j.meter_id=m.id WHERE "
                "m.device_id=? AND j.state IN ('queued','running')",
                (ident,),
            ):
                continue
            try:
                launch_update(ident, None, day)
            except HTTPException:
                store.execute(
                    "UPDATE update_plans SET result='failed',attempted=? WHERE device_id=?",
                    (day, ident),
                )
            return

    @app.post(
        "/api/v1/devices/{device_id}/firmware/{build_id}/host-install",
        status_code=202,
        response_model=BuildStatus,
        dependencies=[Depends(auth)],
    )
    async def install_host(device_id: str, build_id: str, body: HostInstall):
        item("devices", device_id, "Device")
        if not config.ingress or not builds.port:
            raise HTTPException(403, "Host USB installation is disabled.")
        try:
            return builds.host_install(device_id, build_id, body.confirm_port)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post(
        "/api/v1/devices/{device_id}/firmware/{build_id}/cancel",
        response_model=BuildStatus,
        dependencies=[Depends(auth)],
    )
    async def cancel_build(device_id: str, build_id: str):
        item("devices", device_id, "Device")
        try:
            return await builds.cancel_compile(device_id, build_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get(
        "/api/v1/devices/{device_id}/firmware/{build_id}/factory", dependencies=[Depends(auth)]
    )
    async def factory(device_id: str, build_id: str):
        status = builds.status(device_id)
        if status.state != "ready" or status.build_id != build_id:
            raise HTTPException(404, "Build expired or unavailable.")
        return Response(
            builds.images[device_id],
            media_type="application/octet-stream",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'attachment; filename="{status.hostname}.factory.bin"',
            },
        )

    @app.get("/api/v1/devices/{device_id}/discover", dependencies=[Depends(auth)])
    async def discover_camera(device_id: str) -> CameraAddress:
        require_address(device_id)
        saved_host = native_host(device_id)
        if saved_host and (local_pairing or allowed(saved_host)):
            cached = reachability_cache.get(device_id)
            if cached and cached[0]["host"] == saved_host and cached[1] == "online":
                return CameraAddress(host=saved_host)
        blocked = None
        for candidate in await native_camera.discover(hostname(device_id)):
            try:
                address = CameraAddress(host=candidate)
            except ValueError:
                continue
            if local_pairing or allowed(address.host):
                return address
            blocked = blocked or address
        if saved_host and (local_pairing or allowed(saved_host)):
            return CameraAddress(host=saved_host)
        if blocked:
            # The camera was not contacted. Connecting asks the user to allow this address.
            return blocked
        raise HTTPException(404, "Camera not found. Check Wi-Fi or enter the address manually.")

    @app.put(
        "/api/v1/devices/{device_id}/allowed-address",
        status_code=204,
        dependencies=[Depends(auth)],
    )
    def allow_camera_address(device_id: str, body: CameraAddress):
        """Allow one private address for this camera, in addition to the known networks."""
        require_address(device_id)
        # Other apps are reachable in the container network. They are not cameras.
        if config.ingress and ipaddress.ip_address(body.host) in camera_networks.CONTAINER_NETWORK:
            raise HTTPException(422, "This address does not belong to a camera.")
        store.execute("INSERT OR REPLACE INTO allowed_cameras VALUES(?,?)", (device_id, body.host))
        return Response(status_code=204)

    def pair_camera(device_id: str, body: CameraPairRequest):
        require_address(device_id)
        if not local_pairing and not allowed(body.host):
            raise HTTPException(
                422,
                {
                    "code": "camera_network_denied",
                    "message": "The app is not allowed to use this camera yet. "
                    "Try again to allow it.",
                },
            )
        try:
            return camera_image(
                device_id, body.host, pairing=True, replace_device_id=body.replace_device_id
            )
        except CameraAlreadyAssigned as exc:
            raise HTTPException(
                409,
                detail={
                    "code": "camera_already_assigned",
                    "message": str(exc),
                    "device_id": exc.device_id,
                    "device_name": exc.device_name,
                },
            ) from exc
        except HTTPException:
            raise
        except native_camera.CameraIdentityError as exc:
            raise HTTPException(409, "This address belongs to a different camera setup.") from exc
        except native_camera.CameraAuthenticationError as exc:
            raise HTTPException(
                409, "The camera rejected the saved key. Install firmware from this setup."
            ) from exc
        except native_camera.CameraUnavailable as exc:
            raise HTTPException(
                502, "The camera did not respond to the encrypted connection."
            ) from exc
        except native_camera.LightCaptureError as exc:
            raise HTTPException(
                502,
                "The camera light could not be controlled. "
                "Check the installed firmware and light settings.",
            ) from exc
        except native_camera.LitPhotoTimeout as exc:
            raise HTTPException(
                504, "The camera did not send a complete photo before its flash switched off."
            ) from exc
        except native_camera.InvalidCameraImage as exc:
            raise HTTPException(502, "The camera connected but sent an invalid JPEG.") from exc
        except native_camera.PhotoDisconnected as exc:
            raise HTTPException(
                504,
                "The camera connection closed before a complete photo arrived. "
                "Check Wi-Fi and retry.",
            ) from exc
        except native_camera.PhotoTimeout as exc:
            raise HTTPException(
                504, "Camera verified but no complete photo arrived. Check Wi-Fi and retry."
            ) from exc
        except FileNotFoundError as exc:
            raise HTTPException(409, "Prepare and install firmware for this camera first.") from exc
        except Exception as exc:
            raise HTTPException(
                502, "Check the camera address, installed firmware and Wi-Fi connection."
            ) from exc

    @app.put(
        "/api/v1/devices/{device_id}/connection", status_code=204, dependencies=[Depends(auth)]
    )
    def connect_native(device_id: str, body: CameraPairRequest):
        pair_camera(device_id, body)
        return Response(status_code=204)

    @app.post(
        "/api/v1/devices/{device_id}/meters/{meter_id}/test-photo",
        status_code=201,
        response_model=CameraTestOut,
        dependencies=[Depends(auth)],
    )
    def test_photo(device_id: str, meter_id: str, body: CameraPairRequest):
        meter = item("meters", meter_id, "Meter")
        if meter["device_id"] != device_id:
            raise HTTPException(409, "Choose a meter linked to this camera.")
        data, image, version = pair_camera(device_id, body)
        # Advisory only. A whole-frame histogram cannot establish digit readability.
        stats = ImageStat.Stat(image.convert("L"))
        if stats.mean[0] < 35:
            exposure = "dark"
        elif stats.mean[0] > 225:
            exposure = "bright"
        elif stats.stddev[0] < 15:
            exposure = "low_contrast"
        else:
            exposure = "normal"
        cap = save_photo(meter_id, data, image, "snapshot", expected_device_id=device_id)
        return {
            "capture": capture_row(cap["id"]),
            "exposure": exposure,
            "firmware_version": version,
        }

    @app.post("/api/v1/meters/{meter_id}/publish", status_code=204, dependencies=[Depends(auth)])
    def publish_baseline(meter_id: str, baseline_id: str | None = None):
        meter = meter_row(meter_id)
        if meter.get("test") == "silent":
            raise HTTPException(409, "Allow Home Assistant for this virtual camera first.")
        if not broker.configured() or not meter.get("baseline_id"):
            raise HTTPException(409, "Configure MQTT and confirm a reading before publishing.")
        try:
            publications.request(meter_id, baseline_id or meter["baseline_id"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        current = publications.latest(meter_id)
        if current["id"] != meter["baseline_id"]:
            raise HTTPException(409, "The confirmed reading changed. Refresh first.")
        if current["state"] != "sent":
            raise HTTPException(502, "Broker unavailable. This reading is queued for retry.")
        return Response(status_code=204)

    async def retry_publications():
        while not stop.is_set():
            try:
                await asyncio.to_thread(publications.retry)
            except Exception:
                logger.warning("Publication retry failed")
            try:
                await asyncio.to_thread(publications.withdraw_outdated)
            except Exception:
                logger.warning("Outdated values could not be withdrawn")
            try:
                await asyncio.to_thread(publications.send_flows)
            except Exception:
                logger.warning("Current flow could not be sent")
            try:
                await asyncio.to_thread(publications.remove_test_sensors)
            except Exception:
                logger.warning("Sensors of a virtual camera could not be removed")
            await asyncio.sleep(10)

    @app.get("/api/v1/devices", response_model=DeviceList, dependencies=[Depends(auth)])
    def devices(limit: int = 100, offset: int = 0):
        bounded(limit, offset)
        rows = store.rows(
            "SELECT id,name,snapshot_url,board,created_at,v.instrument,n.host AS native_host, "
            "n.version AS firmware_version, n.checked_at, "
            "EXISTS(SELECT 1 FROM setup_drafts s WHERE s.device_id=devices.id) AS setup_draft, "
            "(SELECT COUNT(*) FROM meters m WHERE m.device_id=devices.id) AS assigned_meter_count "
            "FROM devices LEFT JOIN native_cameras n ON n.device_id=devices.id "
            "LEFT JOIN virtual_cameras v ON v.device_id=devices.id "
            "ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        for row in rows:
            profile = BOARD_PROFILES.get(row["board"])
            drawn = row["board"] == virtual_cameras.BOARD
            # A virtual camera has the same controls as a camera with current firmware.
            row["autonomous_capture"] = drawn or native_camera.supports_autonomous_capture(
                row["firmware_version"]
            )
            row["dimmable"] = drawn or bool(
                profile
                and profile.led_pin is not None
                and supports_dimming(row["firmware_version"])
            )
            row["update_available"] = update_available(
                row["board"], row["native_host"], row["firmware_version"]
            )
        return {"items": rows}

    probe_slots = asyncio.Semaphore(6)
    reachability_cache: dict[str, tuple[dict, Reachability]] = {}

    async def camera_reachability(row: dict) -> Reachability:
        async with asyncio.timeout(CAMERA_REACHABILITY_TIMEOUT):
            device_id = row["id"]
            if builds.status(device_id).state in {"checking", "uploading", "reconnecting"}:
                return "unknown"
            if row["snapshot_url"] and not row["host"]:
                endpoint = urlsplit(row["snapshot_url"])
                if not allowed(endpoint.hostname):
                    return "unknown"
                try:
                    async with asyncio.timeout(3):
                        _, writer = await asyncio.open_connection(
                            endpoint.hostname, endpoint.port or 80
                        )
                        writer.close()
                except (OSError, TimeoutError):
                    return "offline"
                return "address_reachable"
            if not local_pairing and not allowed_networks():
                return "unknown"
            try:
                key = builds.identity(device_id)["api_encryption_key"]
            except (OSError, ValueError, KeyError):
                return "unknown"
            name = hostname(device_id)
            checked = set()
            mismatch = False

            async def responds(candidate: str) -> bool:
                nonlocal mismatch
                try:
                    host = CameraAddress(host=candidate).host
                except ValueError:
                    return False
                if host in checked or not (local_pairing or allowed(host)):
                    return False
                checked.add(host)
                try:
                    mac = await native_camera.probe(host, key, name)
                except (native_camera.CameraIdentityError, native_camera.CameraAuthenticationError):
                    mismatch = True
                    return False
                except native_camera.CameraError:
                    return False
                if row["mac"] and mac != row["mac"]:
                    mismatch = True
                    return False
                if row["mac"] and row["host"] and row["host"] != host:
                    updated = store.execute(
                        "UPDATE native_cameras SET host=? WHERE device_id=? AND host=? AND mac=?",
                        (host, device_id, row["host"], mac),
                    )
                    if not updated.rowcount:
                        return False
                    row["host"] = host
                return True

            if row["host"] and await responds(row["host"]):
                return "online"
            for candidate in await native_camera.discover(name):
                if await responds(candidate):
                    return "online"
            if mismatch:
                return "mismatch"
            return "offline" if checked or not row["host"] else "unknown"

    def reachability_rows():
        return store.rows(
            "SELECT d.id,d.snapshot_url,n.host,n.mac FROM devices d "
            "LEFT JOIN native_cameras n ON n.device_id=d.id "
            "WHERE d.board<>? ORDER BY d.created_at DESC",
            (virtual_cameras.BOARD,),
        )

    # Cameras from earlier versions whose network could not be confirmed, with the next attempt.
    network_checks: dict[str, float] = {}

    async def look_for_network(row: dict) -> None:
        device_id = row["id"]
        if (
            not row["host"]
            or network_known(device_id) is not None
            or monotonic() < network_checks.get(device_id, 0)
        ):
            return
        key = builds.identity(device_id)["api_encryption_key"]
        answer = None
        # A requested photo cancels this task. The question is then asked again soon.
        try:
            async with asyncio.timeout(NETWORK_CHECK_TIMEOUT):
                answer = await native_camera.network(row["host"], key, hostname(device_id))
        except Exception:
            logger.info("The camera did not report its network", exc_info=True)
        # A camera that does not answer is not asked again right away either.
        network_checks[device_id] = monotonic() + NETWORK_CHECK_INTERVAL
        if answer:
            confirm_network(device_id, answer)

    async def refresh_camera_reachability(row: dict) -> None:
        # Skip checks during a camera operation and retain the previous observation.
        # In particular, avoid competing ESPHome sessions during photo retrieval.
        async with probe_slots:
            if not reserve_for_background(row["id"]):
                return
            try:
                try:
                    status = await camera_reachability(row)
                except TimeoutError:
                    status = "unknown"
                except Exception:
                    logger.warning("Camera reachability check failed", exc_info=True)
                    status = "unknown"
                reachability_cache[row["id"]] = (row, status)
            finally:
                camera_capture_locks[row["id"]].release()
        # Neither this status nor the checks of other cameras wait for this question.
        if status == "online" and reserve_for_background(row["id"]):
            try:
                await look_for_network(row)
            except Exception:
                logger.warning("Camera network check failed", exc_info=True)
            finally:
                camera_capture_locks[row["id"]].release()

    async def monitor_camera_reachability() -> None:
        pending = reachability_tasks
        try:
            while True:
                rows = reachability_rows()
                active = {row["id"] for row in rows}
                for device_id in reachability_cache.keys() - active:
                    del reachability_cache[device_id]
                for device_id in pending.keys() - active:
                    pending[device_id].cancel()
                for device_id in list(pending):
                    if pending[device_id].done():
                        del pending[device_id]
                for row in rows:
                    if row["id"] not in pending:
                        pending[row["id"]] = asyncio.create_task(refresh_camera_reachability(row))
                await asyncio.sleep(CAMERA_REACHABILITY_INTERVAL)
        finally:
            for task in pending.values():
                task.cancel()
            await asyncio.gather(*pending.values(), return_exceptions=True)

    @app.get("/api/v1/devices/reachability", dependencies=[Depends(auth)])
    async def device_reachability(response: Response) -> dict[str, Reachability]:
        response.headers["Cache-Control"] = "private, no-store"
        result: dict[str, Reachability] = {
            row["device_id"]: "online"
            for row in store.rows("SELECT device_id FROM virtual_cameras")
        }
        for row in reachability_rows():
            cached = reachability_cache.get(row["id"])
            result[row["id"]] = cached[1] if cached and cached[0] == row else "unknown"
        return result

    @app.post(
        "/api/v1/meters", status_code=201, response_model=MeterOut, dependencies=[Depends(auth)]
    )
    def create_meter(body: MeterCreate):
        if body.quantity not in FREE_UNITS and body.unit not in units_for(body.quantity):
            raise HTTPException(
                422, detail={"code": "invalid_unit", "message": "Unit does not match quantity."}
            )
        ident = store.uid()
        with store.lock, store.db:
            device = item("devices", body.device_id, "Device")
            if device["board"] == "external-camera" and not device["snapshot_url"]:
                raise HTTPException(
                    409,
                    detail={"code": "snapshot_required", "message": "Connect a camera first."},
                )
            check_instrument(virtual.instrument(body.device_id), body.quantity, body.unit)
            if body.require_unassigned and (
                body.device_id in deleting_cameras
                or store.one("SELECT 1 FROM meters WHERE device_id=?", (body.device_id,))
            ):
                raise HTTPException(409, "The selected camera is unavailable or already assigned.")
            store.db.execute(
                "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) "
                "VALUES(?,?,?,?,?,?)",
                (ident, body.name, body.device_id, body.quantity, body.unit, body.interval_seconds),
            )
            if body.require_unassigned:
                store.db.execute("DELETE FROM setup_drafts WHERE device_id=?", (body.device_id,))
        return meter_row(ident)

    @app.post(
        "/api/v1/setup", status_code=201, response_model=MeterOut, dependencies=[Depends(auth)]
    )
    def setup(body: SetupRequest):
        if body.device.board == "external-camera" and not body.device.snapshot_url:
            raise HTTPException(
                422, detail={"code": "snapshot_required", "message": "Enter a camera snapshot URL."}
            )
        device_id, meter_id = store.uid(), store.uid()
        units = units_for(body.quantity)
        unit = units[0] if body.unit is None else body.unit
        if body.quantity not in FREE_UNITS and unit not in units:
            raise HTTPException(422, "Unit does not match quantity.")
        check_instrument(INSTRUMENTS.get(body.device.instrument or ""), body.quantity, unit)
        with store.lock, store.db:
            taken = {row["name"].casefold() for row in store.rows("SELECT name FROM meters")}
            defaults = {
                "en": {
                    "water": "Water meter",
                    "gas": "Gas meter",
                    "energy": "Electricity meter",
                    "gauge": "Gauge",
                    "generic": "Meter",
                },
                "de": {
                    "water": "Wasserzähler",
                    "gas": "Gaszähler",
                    "energy": "Stromzähler",
                    "gauge": "Zeigerinstrument",
                    "generic": "Zähler",
                },
            }
            base = (body.name or "").strip() or defaults[body.language][body.quantity]
            name = base
            number = 2
            while name.casefold() in taken:
                suffix = f" {number}"
                name = base[: 120 - len(suffix)] + suffix
                number += 1
            camera_name = (body.device.name or "").strip() or name
            insert_camera(device_id, camera_name, body.device)
            store.db.execute(
                "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) "
                "VALUES(?,?,?,?,?,300)",
                (meter_id, name, device_id, body.quantity, unit),
            )
            if body.draft:
                store.db.execute("INSERT INTO setup_drafts VALUES(?)", (device_id,))
        return meter_row(meter_id)

    @app.post(
        "/api/v1/devices/{device_id}/finish-setup", status_code=204, dependencies=[Depends(auth)]
    )
    async def finish_setup(device_id: str):
        item("devices", device_id, "Device")
        store.execute("DELETE FROM setup_drafts WHERE device_id=?", (device_id,))
        return Response(status_code=204)

    @app.patch("/api/v1/devices/{device_id}", status_code=204, dependencies=[Depends(auth)])
    async def rename_device(device_id: str, body: DeviceName):
        item("devices", device_id, "Device")
        store.execute("UPDATE devices SET name=? WHERE id=?", (body.name.strip(), device_id))
        return Response(status_code=204)

    @app.delete("/api/v1/devices/{device_id}", status_code=204, dependencies=[Depends(auth)])
    async def delete_camera(device_id: str, draft_only: bool = False):
        item("devices", device_id, "Device")
        if draft_only and not store.one(
            "SELECT 1 FROM setup_drafts WHERE device_id=?", (device_id,)
        ):
            raise HTTPException(409, "This camera setup has already been saved.")
        deleting_cameras.add(device_id)
        try:
            await builds.discard_camera(device_id, draft_only=draft_only)
            with store.lock:
                names = store.remove_camera(device_id, draft_only=draft_only)
                retention.remove_unused_artifacts(store, artifacts, names)
            builds.remove_camera_files(device_id)
            credentials.path(device_id).unlink(missing_ok=True)
            collection.forget_removed_meters()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        finally:
            deleting_cameras.discard(device_id)
        return Response(status_code=204)

    @app.delete("/api/v1/meters/{meter_id}", status_code=204, dependencies=[Depends(auth)])
    def delete_meter(meter_id: str):
        with store.lock:
            item("meters", meter_id, "Meter")
            try:
                names = store.remove_meter(meter_id)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            retention.remove_unused_artifacts(store, artifacts, names)
        collection.forget_removed_meters()
        return Response(status_code=204)

    def profile_has_regions(meter_id: str, revision: int) -> bool:
        profile = store.one(
            "SELECT regions FROM profiles WHERE meter_id=? AND revision=?", (meter_id, revision)
        )
        return bool(profile and json.loads(profile["regions"]))

    def meter_row(ident: str) -> dict:
        row = item("meters", ident, "Meter")
        row["enabled"] = bool(row["enabled"])
        row["camera_calibration_required"] = bool(
            store.one("SELECT 1 FROM meter_camera_changes WHERE meter_id=?", (ident,))
        ) and not profile_has_regions(ident, row["profile_revision"])
        limit = store.one(
            "SELECT max_increase_per_hour FROM reading_limits WHERE meter_id=?", (ident,)
        )
        row["max_increase_per_hour"] = reading_limit(
            {**row, **(limit or {"max_increase_per_hour": None})}
        )
        latest = publications.latest(ident)
        if latest:
            row["baseline_id"] = latest["id"]
            row["publication"] = latest["state"]
        row["test"] = publications.test_state(ident)
        row["last_delivery"] = publications.last_delivery(ident)
        flow = current_flow(store, ident, datetime_now())
        row["flow"] = flow and flow.model_dump()
        row["measures_flow"] = measurable(store, row)
        if known := gauges.scale(ident, row["profile_revision"]):
            row["scale"] = {"low": known[0].low, "high": known[0].high}
        row["automatic_view"] = store.one(
            "SELECT revision,width,height,zoom,x,y FROM automatic_views "
            "WHERE meter_id=? AND revision=? AND zoom IS NOT NULL",
            (ident, row["profile_revision"]),
        )
        row["photo_view"] = store.one("SELECT zoom,x,y FROM photo_views WHERE meter_id=?", (ident,))
        row["capture_count"] = store.one(
            "SELECT count(*) n FROM captures WHERE meter_id=? AND artifact<>''", (ident,)
        )["n"]
        last = store.one(
            "SELECT j.state,j.error_code FROM jobs j "
            "LEFT JOIN meter_camera_changes c ON c.meter_id=j.meter_id "
            "WHERE j.meter_id=? AND j.rowid>COALESCE(c.previous_job_rowid,0) "
            "ORDER BY j.rowid DESC LIMIT 1",
            (ident,),
        )
        if row["last_capture_id"]:
            latest_photo = capture_row(row["last_capture_id"])
            if latest_photo and latest_photo["analysis_revision"] == row["profile_revision"]:
                row["latest_analysis"] = latest_photo["analysis"]
                row["latest_analysis_reason"] = latest_photo["analysis_reason"]
        row["photo_overdue"] = row["enabled"] and ident in overdue_photos
        row["camera_slipping"] = analysis.movement.slipping(ident, row["profile_revision"])
        if last:
            row["last_job_state"] = last["state"]
            row["last_job_error"] = last["error_code"]
        return row

    @app.get("/api/v1/meters", response_model=MeterList, dependencies=[Depends(auth)])
    def meters(limit: int = 100, offset: int = 0):
        bounded(limit, offset)
        return {
            "items": [
                meter_row(x["id"])
                for x in store.rows(
                    "SELECT id FROM meters ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset)
                )
            ]
        }

    @app.post(
        "/api/v1/meters/{meter_id}/camera", response_model=MeterOut, dependencies=[Depends(auth)]
    )
    async def replace_meter_camera(meter_id: str, body: MeterCameraReplacement):
        meter = item("meters", meter_id, "Meter")
        if meter["device_id"] != body.expected_device_id:
            raise HTTPException(409, "The assigned camera changed. Refresh first.")
        if body.device_id == body.expected_device_id:
            raise HTTPException(409, "Choose a different replacement camera.")
        if body.device_id:
            item("devices", body.device_id, "Device")
        target_id = body.device_id or store.uid()
        locks = []
        try:
            for device_id in sorted((body.expected_device_id, target_id)):
                lock = camera_capture_locks[device_id]
                if not lock.acquire(blocking=False):
                    raise HTTPException(409, "Wait for the camera's current operation to finish.")
                locks.append(lock)
            with store.lock, store.db:
                meter = item("meters", meter_id, "Meter")
                target = (
                    body.device.model_dump()
                    if body.device
                    else item("devices", target_id, "Device")
                )
                if meter["device_id"] != body.expected_device_id:
                    raise HTTPException(409, "The assigned camera changed. Refresh first.")
                if store.one("SELECT 1 FROM meters WHERE device_id=?", (target_id,)):
                    raise HTTPException(409, "The replacement camera is already assigned.")
                if target["board"] == "external-camera" and not target["snapshot_url"]:
                    raise HTTPException(409, "Configure the replacement camera address first.")
                instrument = (
                    INSTRUMENTS.get(target["instrument"] or "")
                    if body.device
                    else virtual.instrument(target_id)
                )
                if bool(instrument) != bool(virtual.instrument(meter["device_id"])):
                    # Made-up consumption must not end up in the history of a real meter.
                    raise HTTPException(
                        409, "A meter cannot switch between a real and a virtual camera."
                    )
                check_instrument(instrument, meter["quantity"], meter["unit"])
                for device_id in (body.expected_device_id, target_id):
                    if device_id in deleting_cameras or builds.status(device_id).state in {
                        "building",
                        "checking",
                        "uploading",
                        "reconnecting",
                    }:
                        raise HTTPException(
                            409, "Wait for the camera's current operation to finish."
                        )
                if store.one(
                    "SELECT 1 FROM jobs WHERE meter_id=? AND state IN ('queued','running')",
                    (meter_id,),
                ) or any(
                    store.one("SELECT 1 FROM captures WHERE id=? AND meter_id=?", (cap, meter_id))
                    for cap in store.inflight_photos
                ):
                    raise HTTPException(409, "Wait for the meter's current photo to finish.")
                if body.device:
                    insert_camera(target_id, body.device.name, body.device)
                store.db.execute(
                    "INSERT INTO meter_camera_changes SELECT ?,"
                    "(SELECT COALESCE(MAX(rowid),0) FROM captures WHERE meter_id=?),"
                    "(SELECT COALESCE(MAX(rowid),0) FROM jobs WHERE meter_id=?) "
                    "ON CONFLICT(meter_id) DO UPDATE SET "
                    "previous_capture_rowid=excluded.previous_capture_rowid,"
                    "previous_job_rowid=excluded.previous_job_rowid",
                    (meter_id, meter_id, meter_id),
                )
                store.db.execute(
                    "UPDATE meters SET device_id=?,enabled=0,profile_revision=0,"
                    "last_capture_id=NULL,last_capture_at=NULL WHERE id=?",
                    (target_id, meter_id),
                )
                store.db.execute("DELETE FROM photo_views WHERE meter_id=?", (meter_id,))
                store.db.execute("DELETE FROM automatic_views WHERE meter_id=?", (meter_id,))
                store.db.execute(
                    "DELETE FROM autonomous_capture_state WHERE meter_id=?", (meter_id,)
                )
                store.db.execute("DELETE FROM setup_drafts WHERE device_id=?", (target_id,))
        finally:
            for lock in locks:
                lock.release()
        notify_capture_config()
        return meter_row(meter_id)

    @app.patch("/api/v1/meters/{meter_id}", response_model=MeterOut, dependencies=[Depends(auth)])
    def patch_meter(meter_id: str, body: MeterPatch):
        changes = body.model_dump(exclude_unset=True)
        limit = changes.pop("max_increase_per_hour", None)
        fields = {k: v for k, v in changes.items() if v is not None}
        with store.lock, store.db:
            row = item("meters", meter_id, "Meter")
            if fields.get("enabled"):
                if not profile_has_regions(meter_id, row["profile_revision"]) and store.one(
                    "SELECT 1 FROM meter_camera_changes WHERE meter_id=?", (meter_id,)
                ):
                    raise HTTPException(
                        409,
                        detail={
                            "code": "calibration_required",
                            "message": (
                                "Calibrate the replacement camera before "
                                "enabling scheduled capture."
                            ),
                        },
                    )
                if not camera_connected(row["device_id"]):
                    raise HTTPException(
                        409,
                        detail={
                            "code": "snapshot_required",
                            "message": "Connect a camera before enabling scheduled capture.",
                        },
                    )
            if fields:
                if fields.get("enabled") is not None:
                    fields["enabled"] = int(fields["enabled"])
                store.db.execute(
                    "UPDATE meters SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?",
                    tuple(fields.values()) + (meter_id,),
                )
            if limit is not None:
                store.db.execute(
                    "INSERT INTO reading_limits VALUES(?,?) ON CONFLICT(meter_id) DO UPDATE "
                    "SET max_increase_per_hour=excluded.max_increase_per_hour",
                    (meter_id, limit),
                )
        if fields.keys() & {"enabled", "interval_seconds"}:
            notify_capture_config()
        return meter_row(meter_id)

    def save_photo(
        meter_id,
        data,
        image,
        source,
        *,
        accept_snapshot=False,
        frame_id=None,
        captured_at=None,
        expected_device_id=None,
    ):
        digest = hashlib.sha256(data).hexdigest()
        artifact = f"{digest}.jpg"
        dest = artifacts / artifact
        with store.lock:
            meter = item("meters", meter_id, "Meter")
            if expected_device_id is not None and meter["device_id"] != expected_device_id:
                raise HTTPException(409, "The assigned camera changed. Capture a new photo.")
            if not dest.exists():
                temp = artifacts / f".{digest}.{os.urandom(4).hex()}.tmp"
                temp.write_bytes(data)
                os.replace(temp, dest)
            cap = store.add_capture(
                meter_id,
                image.width,
                image.height,
                digest,
                source,
                artifact,
                frame_id=frame_id,
                captured_at=captured_at,
            )
            store.inflight_photos.add(cap["id"])
        estimate = None
        try:
            estimate = analyze_saved_photo(meter_id, cap, accept_snapshot)
        finally:
            try:
                collection.add(cap, data, estimate)
            except OSError:
                logger.warning("Collecting a photo failed")
            with store.lock:
                store.inflight_photos.discard(cap["id"])
                try:
                    retention.prune(store, artifacts, storage_keep())
                except OSError:
                    logger.warning("Photo cleanup failed")
        return cap

    def analyze_saved_photo(meter_id, cap, accept_snapshot):
        revision = meter_row(meter_id)["profile_revision"]
        if revision and profile_has_regions(meter_id, revision):
            try:
                if meter_row(meter_id)["quantity"] == "gauge":
                    return gauges.evaluate(
                        meter_id,
                        cap["id"],
                        Priority.SCHEDULED if accept_snapshot else Priority.REQUESTED,
                        accept=accept_snapshot,
                    )
                if accept_snapshot:
                    return analysis.evaluate_snapshot(meter_id, cap["id"])
                return analysis.evaluate(meter_id, cap["id"], Priority.REQUESTED)
            except AnalysisError as exc:
                if exc.code == "dimensions_mismatch":
                    store.execute(
                        "INSERT OR IGNORE INTO estimates VALUES(?,?,NULL,?,?,?)",
                        (
                            cap["id"],
                            revision,
                            "incompatible",
                            "Photo dimensions changed. Check the camera resolution.",
                            now(),
                        ),
                    )
                else:
                    logger.warning("Photo could not be evaluated", extra={"capture_id": cap["id"]})
            except Exception:
                logger.exception("Photo analysis failed", extra={"capture_id": cap["id"]})
        return None

    capture_query = """SELECT c.id,c.meter_id,c.width,c.height,c.sha256,c.created_at,c.source,
        c.rowid>COALESCE(mcc.previous_capture_rowid,0) AS current_camera,
        c.freshness,COALESCE(r.candidate,e.candidate) AS candidate_value,
        CASE WHEN r.event_id IS NOT NULL THEN 'confirmed' ELSE e.status END AS analysis,
        COALESCE(r.revision,e.revision) AS analysis_revision,
        e.reason AS analysis_reason,
        COALESCE(b.value,CASE WHEN e.status='confirmed' THEN e.candidate END) AS confirmed_value
        FROM captures c LEFT JOIN meter_camera_changes mcc ON mcc.meter_id=c.meter_id
        LEFT JOIN estimates e ON c.id=e.capture_id
        LEFT JOIN reading_reviews r ON c.id=r.capture_id
        LEFT JOIN baseline_events b ON b.id=r.event_id """

    def capture_row(ident):
        return store.one(capture_query + " WHERE c.id=?", (ident,))

    app.state.save_photo = save_photo
    app.state.store = store
    app.state.publications = publications
    app.state.light_tasks = light_tasks
    app.state.capture_row = capture_row

    def saved_orientation(meter_id):
        row = store.one(
            "SELECT o.degrees,o.flip_horizontal,o.flip_vertical FROM meters m "
            "JOIN profile_orientation o ON o.meter_id=m.id AND o.revision=m.profile_revision "
            "WHERE m.id=?",
            (meter_id,),
        )
        return (row["degrees"], row["flip_horizontal"], row["flip_vertical"]) if row else (0, 0, 0)

    def shown_orientation(cap):
        """Show a photo upright, also after the camera was turned."""
        rotation, *flips = saved_orientation(cap["meter_id"])
        try:
            meter = item("meters", cap["meter_id"], "Meter")
            place = analysis.placement(meter["id"], cap["id"], meter["profile_revision"])
        except (AnalysisError, AlignmentError):
            return rotation, *flips
        return place.rotation, *flips

    @app.get("/api/v1/captures/{capture_id}/thumbnail", dependencies=[Depends(auth)])
    def capture_thumbnail(capture_id: str):
        cap, image = cap_image(capture_id)
        image = orient(image, *shown_orientation(cap))
        image.thumbnail((600, 300))
        return Response(
            encode_jpeg(image),
            media_type="image/jpeg",
            headers={"Cache-Control": "private, no-store"},
        )

    @app.get("/api/v1/captures/{capture_id}/image", dependencies=[Depends(auth)])
    def capture_image(
        capture_id: str,
        rotation: Annotated[int | None, Query(ge=-180, le=180)] = None,
        flip_horizontal: bool = False,
        flip_vertical: bool = False,
    ):
        cap, data = cap_bytes(capture_id)
        orientation = (
            shown_orientation(cap)
            if rotation is None and not flip_horizontal and not flip_vertical
            else (rotation or 0, flip_horizontal, flip_vertical)
        )
        if any(orientation):
            data = encode_jpeg(orient(decode_jpeg(data), *orientation))
        return Response(
            data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
        )

    @app.get(
        "/api/v1/meters/{meter_id}/captures",
        response_model=CaptureList,
        dependencies=[Depends(auth)],
    )
    def captures(meter_id: str, limit: int = 100, offset: int = 0):
        item("meters", meter_id, "Meter")
        bounded(limit, offset)
        rows = store.rows(
            capture_query + " WHERE c.meter_id=? AND c.artifact<>'' "
            "ORDER BY c.created_at DESC,c.rowid DESC LIMIT ? OFFSET ?",
            (meter_id, limit, offset),
        )
        return {"items": rows}

    @app.post(
        "/api/v1/meters/{meter_id}/capture",
        status_code=202,
        response_model=JobOut,
        dependencies=[Depends(auth)],
    )
    async def capture_job(
        meter_id: str,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ):
        if idempotency_key is not None and (
            not idempotency_key.strip() or len(idempotency_key) > 128
        ):
            raise HTTPException(
                422,
                detail={
                    "code": "invalid_idempotency_key",
                    "message": "Idempotency-Key must be 1 to 128 characters.",
                },
            )
        meter = item("meters", meter_id, "Meter")
        device = item("devices", meter["device_id"], "Device")
        if not camera_connected(device["id"]):
            raise HTTPException(
                409, detail={"code": "snapshot_required", "message": "Connect a camera first."}
            )
        if idempotency_key and store.one(
            "SELECT 1 FROM jobs j JOIN meter_camera_changes c ON c.meter_id=j.meter_id "
            "WHERE j.meter_id=? AND j.idempotency_key=? AND j.rowid<=c.previous_job_rowid",
            (meter_id, idempotency_key),
        ):
            raise HTTPException(409, "The assigned camera changed. Request a new photo.")
        if camera_updating(device["id"]):
            raise HTTPException(409, "Wait for the camera's current operation to finish.")
        job = store.create_job(meter_id, idempotency_key)
        if config.worker_enabled and job.pop("_created", False):
            try:
                queue.put_nowait(job["id"])
            except asyncio.QueueFull:
                store.execute(
                    "UPDATE jobs SET state='failed',error_code='queue_full',"
                    "updated_at=? WHERE id=?",
                    (now(), job["id"]),
                )
                raise HTTPException(
                    503, detail={"code": "queue_full", "message": "Capture queue is full."}
                )
        return store.job(job)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobOut, dependencies=[Depends(auth)])
    def get_job(job_id: str):
        return store.job(item("jobs", job_id, "Job"))

    def require_counter(meter_id: str) -> None:
        """Reading areas for single digits do not fit a gauge."""
        if item("meters", meter_id, "Meter")["quantity"] == "gauge":
            raise AnalysisError(409, "gauge", "This action is not available for a gauge.")

    @app.post(
        "/api/v1/meters/{meter_id}/profiles",
        status_code=201,
        response_model=ProfileOut,
        dependencies=[Depends(auth)],
    )
    def create_profile(meter_id: str, body: ProfileCreate):
        require_counter(meter_id)
        cap = item("captures", body.reference_capture_id, "Capture")
        if cap["meter_id"] != meter_id:
            raise HTTPException(
                422,
                detail={
                    "code": "capture_mismatch",
                    "message": "Reference capture belongs to another meter.",
                },
            )
        ids = [r.id for r in body.regions]
        if len(set(ids)) != len(ids):
            raise HTTPException(
                422, detail={"code": "duplicate_region", "message": "Region IDs must be distinct."}
            )
        trial = current_trial(meter_id, body.trial_id) if body.trial_id else None
        photo = decode_jpeg(trial.jpeg) if trial else cap_image(body.reference_capture_id)[1]
        image = orient(photo, body.rotation, body.flip_horizontal, body.flip_vertical)
        for region in body.regions:
            try:
                crop(image, region.model_dump())
            except ImageError as exc:
                raise HTTPException(
                    422, detail={"code": "region_invalid", "message": str(exc)}
                ) from exc
        try:
            align(image, image, tuple(Area(**r.model_dump()) for r in body.regions))
        except AlignmentError as exc:
            raise AnalysisError(422, "invalid_landmarks", str(exc)) from exc
        if body.accepted_unclear is not None:
            require_readable(meter_id, cap, image, body.regions, body.accepted_unclear)
        reference_id = body.reference_capture_id
        if trial:
            device_id = meter_row(meter_id)["device_id"]
            if meter_row(meter_id)["profile_revision"] == body.expected_revision:
                save_photo_settings(device_id, trial.settings)
                cap = save_photo(
                    meter_id, trial.jpeg, photo, "snapshot", expected_device_id=device_id
                )
                reference_id = cap["id"]
        with store.lock, store.db:
            meter = item("meters", meter_id, "Meter")
            if not camera_connected(meter["device_id"]):
                raise HTTPException(
                    409, detail={"code": "snapshot_required", "message": "Connect a camera first."}
                )
            current = store.db.execute(
                "SELECT profile_revision FROM meters WHERE id=?", (meter_id,)
            ).fetchone()[0]
            if current != body.expected_revision:
                raise HTTPException(
                    409,
                    detail={
                        "code": "revision_conflict",
                        "message": "Profile changed; reload before saving.",
                    },
                )
            if not body.regions and profile_has_regions(meter_id, current):
                raise HTTPException(422, "Keep at least one reading area in a saved profile.")
            if not store.capture_from_current_camera(meter_id, reference_id):
                raise HTTPException(409, "Choose a photo from the replacement camera.")
            revision = (
                store.one(
                    "SELECT COALESCE(MAX(revision),0) AS latest FROM profiles WHERE meter_id=?",
                    (meter_id,),
                )["latest"]
                + 1
            )
            store.db.execute(
                "INSERT INTO profiles VALUES(?,?,?,?,?)",
                (
                    meter_id,
                    revision,
                    reference_id,
                    json.dumps([r.model_dump() for r in body.regions]),
                    now(),
                ),
            )
            store.db.execute(
                "INSERT INTO profile_orientation "
                "(meter_id,revision,degrees,flip_horizontal,flip_vertical,auto_register) "
                "VALUES(?,?,?,?,?,?)",
                (
                    meter_id,
                    revision,
                    body.rotation,
                    body.flip_horizontal,
                    body.flip_vertical,
                    body.auto_register,
                ),
            )
            store.db.execute(
                "UPDATE meters SET profile_revision=? WHERE id=?", (revision, meter_id)
            )
            if body.confirmed_initial_reading is not None and meter["baseline_value"] is None:
                if not any(region.kind != "anchor" for region in body.regions):
                    raise HTTPException(422, "Mark the reading areas before confirming a reading.")
                readings.record_photo(
                    store,
                    meter_id,
                    reference_id,
                    revision,
                    body.confirmed_initial_reading,
                    cap["created_at"],
                    readings.INITIAL,
                )
        return {
            "revision": revision,
            "auto_register": body.auto_register,
            "rotation": body.rotation,
            "flip_horizontal": body.flip_horizontal,
            "flip_vertical": body.flip_vertical,
            "reference_capture_id": reference_id,
            "reference": capture_row(reference_id),
            "regions": [r.model_dump() for r in body.regions],
        }

    @app.get(
        "/api/v1/meters/{meter_id}/profile", response_model=ProfileOut, dependencies=[Depends(auth)]
    )
    def get_profile(meter_id: str):
        item("meters", meter_id, "Meter")
        row = store.one(
            "SELECT p.revision,p.reference_capture_id,p.regions,coalesce(o.degrees,0) AS rotation,"
            "coalesce(o.flip_horizontal,0) AS flip_horizontal,"
            "coalesce(o.flip_vertical,0) AS flip_vertical,"
            "coalesce(o.auto_register,0) AS auto_register "
            "FROM profiles p LEFT JOIN profile_orientation o USING(meter_id,revision) "
            "JOIN meters m ON m.id=p.meter_id AND m.profile_revision=p.revision "
            "WHERE p.meter_id=?",
            (meter_id,),
        )
        if not row:
            raise HTTPException(
                404,
                detail={
                    "code": "profile_not_found",
                    "message": "Meter has no calibration profile.",
                },
            )
        return {
            **row,
            "regions": json.loads(row["regions"]),
            "reference": capture_row(row["reference_capture_id"]),
        }

    def aligned_frame(meter_id, capture_id, revision):
        frame = analysis.load(meter_id, capture_id)
        if frame.revision != revision:
            raise AnalysisError(409, "revision_conflict", "Refresh to see the new reading areas.")
        try:
            offset = align(frame.reference, frame.image, frame.areas)
            image = registered_photo(
                frame.reference, frame.image, frame.areas, force=frame.auto_register
            )
        except AlignmentError as exc:
            raise AnalysisError(422, "alignment_failed", str(exc)) from exc
        return image, offset

    def aligned_crop(meter_id, capture_id, area, revision):
        image, offset = aligned_frame(meter_id, capture_id, revision)
        return image.crop(Area(**area).box(*offset))

    @app.get(
        "/api/v1/captures/{capture_id}/alignment-transform",
        response_model=PhotoPlacement,
        dependencies=[Depends(auth)],
    )
    def alignment_transform(capture_id: str, meter_id: str, revision: int, search: bool = False):
        try:
            return asdict(analysis.placement(meter_id, capture_id, revision, search=search))
        except AlignmentError as exc:
            raise AnalysisError(422, "alignment_failed", str(exc)) from exc

    @app.get(
        "/api/v1/captures/{capture_id}/digits",
        response_model=PhotoDigits,
        dependencies=[Depends(auth)],
    )
    def photo_digits(capture_id: str, meter_id: str, revision: int):
        return {"digits": analysis.digits(meter_id, capture_id, revision)}

    @app.get("/api/v1/captures/{capture_id}/aligned-image", dependencies=[Depends(auth)])
    def aligned_image(capture_id: str, meter_id: str, revision: int):
        image, (dx, dy) = aligned_frame(meter_id, capture_id, revision)
        if dx or dy:
            image = image.crop((dx, dy, image.width + dx, image.height + dy))
        return Response(encode_jpeg(image), media_type="image/jpeg")

    @app.put("/api/v1/meters/{meter_id}/examples", status_code=204, dependencies=[Depends(auth)])
    def teach(meter_id: str, body: ExampleRequest):
        profile = get_profile(meter_id)
        if profile["revision"] != body.revision:
            raise HTTPException(
                409,
                detail={
                    "code": "revision_conflict",
                    "message": "Reading areas changed. Refresh before teaching.",
                },
            )
        area = next(
            (r for r in profile["regions"] if r["id"] == body.region_id and r["kind"] == "digit"),
            None,
        )
        if not area:
            raise HTTPException(
                422, detail={"code": "region_invalid", "message": "Choose a mechanical digit area."}
            )
        roi = aligned_crop(meter_id, body.capture_id, area, body.revision)
        feature = signature(roi) if body.digit is not None else None
        if body.digit is not None and feature is None:
            raise HTTPException(
                422,
                detail={
                    "code": "unreadable",
                    "message": "Choose a clearer example with a single complete digit.",
                },
            )
        key = (meter_id, body.revision, body.capture_id, body.region_id)
        with store.lock, store.db:
            if meter_row(meter_id)["profile_revision"] != body.revision:
                raise HTTPException(
                    409,
                    detail={
                        "code": "revision_conflict",
                        "message": "Refresh to see the new reading areas.",
                    },
                )
            store.db.execute(
                "DELETE FROM digit_examples WHERE meter_id=? AND revision=? "
                "AND capture_id=? AND region_id=?",
                key,
            )
            if feature is not None:
                count = store.db.execute(
                    "SELECT COUNT(*) FROM digit_examples WHERE meter_id=? AND revision=?", key[:2]
                ).fetchone()[0]
                if count >= 200:
                    raise HTTPException(
                        409,
                        detail={
                            "code": "example_limit",
                            "message": "Remove an example before adding another.",
                        },
                    )
                store.db.execute(
                    "INSERT INTO digit_examples VALUES(?,?,?,?,?,?)", (*key, body.digit, feature)
                )
        return Response(status_code=204)

    @app.post(
        "/api/v1/meters/{meter_id}/preview", response_model=PreviewOut, dependencies=[Depends(auth)]
    )
    def preview(meter_id: str, body: PreviewRequest):
        if item("meters", meter_id, "Meter")["quantity"] == "gauge":
            return gauges.evaluate(meter_id, body.capture_id, Priority.PREVIEW)
        return analysis.evaluate(meter_id, body.capture_id, Priority.PREVIEW)

    def draft_photo(meter_id: str, body: SuggestionRequest):
        item("meters", meter_id, "Meter")
        cap = item("captures", body.capture_id, "Capture")
        if cap["meter_id"] != meter_id:
            raise AnalysisError(422, "capture_mismatch", "Choose a photo from this meter.")
        if not store.capture_from_current_camera(meter_id, body.capture_id):
            raise AnalysisError(
                409, "camera_changed", "Choose a photo from the replacement camera."
            )
        if body.trial_id:
            return cap, decode_jpeg(current_trial(meter_id, body.trial_id).jpeg)
        return cap_image(body.capture_id)

    @app.post(
        "/api/v1/meters/{meter_id}/area-suggestions",
        response_model=AreaSuggestions,
        response_model_exclude_none=True,
        dependencies=[Depends(auth)],
    )
    def suggest_areas(meter_id: str, body: SuggestionRequest, auto_orient: bool = False):
        require_counter(meter_id)
        _, image = draft_photo(meter_id, body)
        current = body.rotation, body.flip_horizontal, body.flip_vertical
        chosen = current
        if auto_orient and (upright := find_orientation(meter_id, image)) is not None:
            # Keep an orientation that is already right, including a manual fine adjustment.
            tilt = abs((upright[0] - body.rotation + 180) % 360 - 180)
            if tilt > 3 or upright[1] != body.flip_horizontal or body.flip_vertical:
                chosen = *upright, False
        regions, uncertain = find_regions(meter_id, orient(image, *chosen))
        readable = bool(regions) and fully_read(meter_id, orient(image, *chosen), regions)
        if auto_orient and regions and not readable:
            # A digit at the edge of legibility is often clear after a slightly different turn.
            for step in (1, -1, 2):
                turned = (chosen[0] + step + 180) % 360 - 180, *chosen[1:]
                candidate = orient(image, *turned)
                other, open_places = find_regions(meter_id, candidate)
                if len(other) == len(regions) and fully_read(meter_id, candidate, other):
                    chosen, regions, uncertain = turned, other, open_places
                    readable = True
                    break
        orientation = None
        if chosen != current:
            orientation = PhotoOrientation(rotation=chosen[0], flip_horizontal=chosen[1])
        return {
            "regions": [asdict(region) for region in regions],
            "uncertain_places": uncertain,
            "readable": readable,
            "orientation": orientation,
        }

    @app.post(
        "/api/v1/meters/{meter_id}/preview-draft",
        response_model=PreviewOut,
        dependencies=[Depends(auth)],
    )
    def preview_draft(
        meter_id: str,
        body: DraftPreview,
        draft_editor: Annotated[str | None, Header(max_length=64)] = None,
    ):
        """Read a photo with areas that are not saved yet.

        Only the latest areas matter to an open editor. Its previous requests are dropped if their
        turn has not come yet.
        """
        require_counter(meter_id)
        cap, image = draft_photo(meter_id, body)
        image = orient(image, body.rotation, body.flip_horizontal, body.flip_vertical)
        try:
            return read_draft(meter_id, cap, image, body.regions, draft_editor)
        except Replaced as exc:
            raise AnalysisError(
                409, "preview_replaced", "The reading areas changed in the meantime."
            ) from exc

    def keep_gauge_trial(meter_id: str, trial_id: str) -> str:
        """Save a trial photo with its light, unless another meter depends on this light."""
        trial = current_trial(meter_id, trial_id)
        device_id = item("meters", meter_id, "Meter")["device_id"]
        if shares_camera(meter_id, device_id):
            raise AnalysisError(
                409, "camera_shared", "Another meter uses this camera. Its light was not changed."
            )
        save_photo_settings(device_id, trial.settings)
        photo = decode_jpeg(trial.jpeg)
        return save_photo(meter_id, trial.jpeg, photo, "snapshot", expected_device_id=device_id)[
            "id"
        ]

    app.include_router(
        gauge_routes(gauges, config.model_dir, draft_photo, keep_gauge_trial),
        dependencies=[Depends(auth)],
    )

    app.include_router(virtual_camera_routes(virtual, photo_settings), dependencies=[Depends(auth)])

    @app.put("/api/v1/meters/{meter_id}/photo-view", dependencies=[Depends(auth)])
    def save_photo_view(meter_id: str, body: PhotoViewChoice) -> PhotoViewChoice:
        """Remember the part of the photo that a person chose. Readings do not depend on it."""
        with store.lock, store.db:
            item("meters", meter_id, "Meter")
            store.db.execute("DELETE FROM photo_views WHERE meter_id=?", (meter_id,))
            if view := body.photo_view:
                store.db.execute(
                    "INSERT INTO photo_views VALUES(?,?,?,?)", (meter_id, view.zoom, view.x, view.y)
                )
        return body

    @app.put(
        "/api/v1/meters/{meter_id}/automatic-view", status_code=204, dependencies=[Depends(auth)]
    )
    def keep_automatic_view(meter_id: str, body: AutomaticView):
        """Remember the part of the photo that was found, so that it is known next time."""
        with store.lock, store.db:
            if item("meters", meter_id, "Meter")["profile_revision"] == body.revision:
                store.db.execute(
                    "INSERT INTO automatic_views(meter_id,revision,width,height,zoom,x,y) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(meter_id) DO UPDATE SET "
                    "turn=CASE revision WHEN excluded.revision THEN turn ELSE 0 END,"
                    "revision=excluded.revision,width=excluded.width,height=excluded.height,"
                    "zoom=excluded.zoom,x=excluded.x,y=excluded.y",
                    (meter_id, body.revision, body.width, body.height, body.zoom, body.x, body.y),
                )
        return Response(status_code=204)

    @app.post("/api/v1/meters/{meter_id}/outline", dependencies=[Depends(auth)])
    def meter_outline(meter_id: str, body: DraftPreview) -> MeterOutline:
        """Find the whole meter around the areas, so that the photo can be shown larger."""
        require_counter(meter_id)
        _, image = draft_photo(meter_id, body)
        image = orient(image, body.rotation, body.flip_horizontal, body.flip_vertical)
        found = find_outline(image, [Area(**region.model_dump()) for region in body.regions])
        if not found:
            return MeterOutline(outline=None)
        x, y, width, height = found
        return MeterOutline(outline=PhotoSection(x=x, y=y, width=width, height=height))

    def read_draft(meter_id: str, cap, image, regions: list[Region], editor: str | None = None):
        areas = tuple(Area(**region.model_dump()) for region in regions if region.kind != "anchor")
        for area in areas:
            if area.x + area.width > image.width or area.y + area.height > image.height:
                raise AnalysisError(422, "region_invalid", "Region is outside the reference image.")
        revision = item("meters", meter_id, "Meter")["profile_revision"]
        frame = Frame(
            meter_id,
            cap["id"],
            revision,
            areas,
            image,
            image,
            analysis.examples(meter_id, revision),
            parse_time(cap["created_at"]),
            None,
            None,
        )
        return analysis.calculate(
            analyze, frame, priority=Priority.PREVIEW, meter_id=meter_id, replaces=editor
        )

    def require_readable(meter_id: str, cap, image, regions: list[Region], accepted: list[str]):
        """Settings that hide the meter must not be saved, also not with an outdated result."""
        result = read_draft(meter_id, cap, image, regions)
        unclear = [region.id for region in result.regions if region.digit is None]
        # A person can confirm one digit between two numbers, but not a photo without digits.
        if len(unclear) == len(result.regions) or len(unclear) > 1 or set(unclear) - set(accepted):
            raise AnalysisError(
                422, "meter_unreadable", "The meter is not readable. Nothing was saved."
            )

    @app.put("/api/v1/meters/{meter_id}/photo-settings", dependencies=[Depends(auth)])
    def accept_trial(meter_id: str, body: TrialAcceptance) -> PhotoSettings:
        """Save the light of a trial photo that still shows a readable meter."""
        require_counter(meter_id)
        trial = current_trial(meter_id, body.trial_id)
        cap, image = draft_photo(meter_id, body)
        image = orient(image, body.rotation, body.flip_horizontal, body.flip_vertical)
        require_readable(meter_id, cap, image, body.regions, body.accepted_unclear)
        return save_photo_settings(meter_row(meter_id)["device_id"], trial.settings)

    @app.get("/api/v1/meters/{meter_id}/regions/{region_id}/image", dependencies=[Depends(auth)])
    def region_image(meter_id: str, region_id: str, capture_id: str):
        item("meters", meter_id, "Meter")
        profile = get_profile(meter_id)
        region = next((x for x in profile["regions"] if x["id"] == region_id), None)
        if not region:
            raise HTTPException(
                404, detail={"code": "region_not_found", "message": "Region was not found."}
            )
        data = encode_jpeg(aligned_crop(meter_id, capture_id, region, profile["revision"]))
        return Response(data, media_type="image/jpeg")

    @app.post(
        "/api/v1/meters/{meter_id}/baseline-events",
        status_code=201,
        response_model=BaselineOut,
        dependencies=[Depends(auth)],
    )
    def add_baseline(meter_id: str, body: BaselineRequest):
        created = now()
        with store.lock, store.db:
            meter = item("meters", meter_id, "Meter")
            if not camera_connected(meter["device_id"]):
                raise HTTPException(
                    409, detail={"code": "snapshot_required", "message": "Connect a camera first."}
                )
            value = check_value(gauges, meter, body.value)
            if body.reset_series:
                latest = publications.latest(meter_id)
                if (latest["id"] if latest else None) != body.expected_baseline_id:
                    raise HTTPException(409, "The current reading changed. Refresh and try again.")
            ident = readings.add(
                store, meter_id, value, body.reason, created, reset=body.reset_series
            )
            if body.review:
                review = body.review
                cap = capture_row(review.capture_id)
                if (
                    not cap
                    or cap["meter_id"] != meter_id
                    or cap["analysis"] != "needs_review"
                    or cap["candidate_value"] != review.candidate
                    or cap["analysis_revision"] != review.revision
                    or meter_row(meter_id)["profile_revision"] != review.revision
                ):
                    raise HTTPException(
                        409, "This estimate changed or was already confirmed. Refresh first."
                    )
                store.db.execute(
                    "INSERT INTO reading_reviews VALUES(?,?,?,?)",
                    (review.capture_id, ident, review.revision, review.candidate),
                )
            readings.count_usage(store, meter_id, ident)
        return {
            "id": ident,
            "meter_id": meter_id,
            "capture_id": body.review.capture_id if body.review else None,
            "candidate": body.review.candidate if body.review else None,
            "value": value,
            "reason": body.reason,
            "created_at": created,
        }

    @app.get(
        "/api/v1/meters/{meter_id}/baseline-events",
        response_model=BaselineList,
        dependencies=[Depends(auth)],
    )
    def baseline_events(meter_id: str, limit: int = 100, offset: int = 0):
        item("meters", meter_id, "Meter")
        bounded(limit, offset)
        with store.lock:
            total = store.one(
                "SELECT count(*) AS n FROM baseline_events WHERE meter_id=?", (meter_id,)
            )
            return {
                "total": total["n"],
                "items": store.rows(
                    "SELECT b.*,r.capture_id,r.candidate FROM baseline_events b "
                    "LEFT JOIN reading_reviews r ON b.id=r.event_id "
                    "WHERE meter_id=? ORDER BY created_at DESC,b.rowid DESC LIMIT ? OFFSET ?",
                    (meter_id, limit, offset),
                ),
            }

    numeric_text = (
        "CASE WHEN instr(b.value,'.') THEN rtrim(rtrim(b.value,'0'),'.') ELSE b.value END"
    )
    history_entry = (
        "SELECT b.*,b.rowid AS sequence,r.capture_id,r.candidate,COALESCE(x.count,1) AS count,"
        f"COALESCE(x.last_at,b.created_at) AS last_at,{numeric_text} AS number "
        "FROM baseline_events b LEFT JOIN reading_reviews r ON r.event_id=b.id "
        "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
        "WHERE b.meter_id=:meter_id "
    )

    def history_group(newest: dict):
        """Equal neighbors form one group, even when photos were missing in between."""
        older = store.one(
            history_entry + "AND (b.created_at,b.rowid)<(:created_at,:sequence) "
            f"AND {numeric_text}<>:number ORDER BY b.created_at DESC,b.rowid DESC LIMIT 1",
            newest,
        )
        return (
            "AND (b.created_at,b.rowid)<=(:created_at,:sequence) "
            "AND (b.created_at,b.rowid)>(:older_at,:older_sequence) ",
            {
                **newest,
                "older_at": older["created_at"] if older else "",
                "older_sequence": older["sequence"] if older else 0,
            },
        )

    @app.get(
        "/api/v1/meters/{meter_id}/baseline-history",
        response_model=BaselineGroupList,
        dependencies=[Depends(auth)],
    )
    def baseline_history(meter_id: str, limit: int = 100, offset: int = 0):
        item("meters", meter_id, "Meter")
        bounded(limit, offset)
        with store.lock:
            heads = store.rows(
                "WITH numbers AS (SELECT b.id,b.created_at,b.rowid AS sequence,"
                f"{numeric_text} AS number FROM baseline_events b WHERE b.meter_id=:meter), "
                "neighbors AS (SELECT *,lag(number) OVER (ORDER BY created_at DESC,sequence DESC) "
                "AS later FROM numbers), "
                "groups AS MATERIALIZED (SELECT id,created_at,sequence FROM neighbors "
                "WHERE number IS NOT later) "
                "SELECT total,id FROM (SELECT count(*) AS total FROM groups) LEFT JOIN "
                "(SELECT * FROM groups ORDER BY created_at DESC,sequence DESC "
                "LIMIT :limit OFFSET :offset) ON 1 ORDER BY created_at DESC,sequence DESC",
                {"meter": meter_id, "limit": limit, "offset": offset},
            )
            items = []
            for head in heads:
                if head["id"] is None:  # The page is empty.
                    continue
                newest = store.one(
                    history_entry + "AND b.id=:id", {"meter_id": meter_id, "id": head["id"]}
                )
                where, args = history_group(newest)
                oldest = store.one(
                    history_entry + where + "ORDER BY b.created_at,b.rowid LIMIT 1", args
                )
                count = store.one(f"SELECT sum(count) AS n FROM ({history_entry + where})", args)[
                    "n"
                ]
                # A photo that confirms the value must not hide what was noted about it.
                notes = store.rows(
                    f"SELECT reason FROM ({history_entry + where}) "
                    "WHERE trim(reason)<>'' AND reason NOT IN (:automatic,:initial) "
                    "ORDER BY created_at DESC,sequence DESC",
                    {**args, "automatic": readings.AUTOMATIC, "initial": readings.INITIAL},
                )
                items.append(
                    {
                        "latest": {**newest, "created_at": newest["last_at"]},
                        "earliest": oldest,
                        "earliest_at": oldest["created_at"],
                        "count": count,
                        "notes": [note["reason"] for note in notes],
                    }
                )
            return {"total": heads[0]["total"], "items": items}

    @app.get(
        "/api/v1/meters/{meter_id}/baseline-history/{latest_id}",
        response_model=BaselineList,
        dependencies=[Depends(auth)],
    )
    def baseline_history_entries(meter_id: str, latest_id: str, limit: int = 100, offset: int = 0):
        item("meters", meter_id, "Meter")
        bounded(limit, offset)
        with store.lock:
            newest = store.one(
                history_entry + "AND b.id=:id", {"meter_id": meter_id, "id": latest_id}
            )
            later = newest and store.one(
                history_entry + "AND (b.created_at,b.rowid)>(:created_at,:sequence) "
                "ORDER BY b.created_at,b.rowid LIMIT 1",
                newest,
            )
            if not newest or later and later["number"] == newest["number"]:
                raise HTTPException(404, "Reading group was not found. Refresh the history.")
            where, args = history_group(newest)
            total = store.one(f"SELECT count(*) AS n FROM ({history_entry + where})", args)["n"]
            rows = store.rows(
                history_entry + where + "ORDER BY b.created_at DESC,b.rowid DESC "
                "LIMIT :limit OFFSET :offset",
                {**args, "limit": limit, "offset": offset},
            )
            return {"total": total, "items": rows}

    def reading_event(meter_id: str, event_id: str):
        event = store.one(
            "SELECT b.*,r.capture_id,r.candidate FROM baseline_events b "
            "LEFT JOIN reading_reviews r ON r.event_id=b.id WHERE b.meter_id=? AND b.id=?",
            (meter_id, event_id),
        )
        if event is None:
            raise HTTPException(404, "Reading was not found.")
        return event

    @app.patch(
        "/api/v1/meters/{meter_id}/baseline-events/{event_id}",
        response_model=BaselineOut,
        dependencies=[Depends(auth)],
    )
    def edit_baseline(meter_id: str, event_id: str, body: BaselineEdit):
        with publications.lock, store.lock, store.db:
            event = reading_event(meter_id, event_id)
            value = check_value(gauges, item("meters", meter_id, "Meter"), body.value)
            if event["value"] != value:
                readings.revise(store, meter_id, event_id, value)
                event["value"] = value
            return event

    @app.delete(
        "/api/v1/meters/{meter_id}/baseline-events/{event_id}",
        status_code=204,
        dependencies=[Depends(auth)],
    )
    def delete_baseline(meter_id: str, event_id: str):
        with publications.lock, store.lock, store.db:
            reading_event(meter_id, event_id)
            latest = publications.latest(meter_id)
            readings.withdraw(store, meter_id, event_id)
            if latest and latest["id"] == event_id:
                store.db.execute(
                    "UPDATE publications SET state='pending',attempts=0,retry_at=0,updated_at=? "
                    "WHERE event_id=(SELECT id FROM baseline_events WHERE meter_id=? "
                    "ORDER BY rowid DESC LIMIT 1)",
                    (now(), meter_id),
                )
        return Response(status_code=204)

    def chosen_period(period: UsagePeriod, on: date | None, zone: str) -> list[int]:
        try:
            local_zone = ZoneInfo(zone)
            anchor = on or datetime.now(local_zone).date()
            if not 1970 <= anchor.year <= 9998:
                raise ValueError("Invalid calendar year")
            return calendar_boundaries(anchor, period, local_zone)
        except (ValueError, ZoneInfoNotFoundError, OverflowError) as exc:
            raise HTTPException(422, "Choose a valid date and time zone.") from exc

    @app.get("/api/v1/meters/{meter_id}/usage", dependencies=[Depends(auth)])
    def usage(
        meter_id: str,
        period: UsagePeriod = "day",
        on: date | None = None,
        zone: str = "UTC",
    ) -> Usage:
        require_counter(meter_id)
        boundaries = chosen_period(period, on, zone)
        quarters = store.rows(
            "SELECT start,amount FROM usage_quarters WHERE meter_id=? AND start>=? AND start<?",
            (meter_id, boundaries[0], boundaries[-1]),
        )
        return summarize(quarters, boundaries)

    @app.get("/api/v1/meters/{meter_id}/flow", dependencies=[Depends(auth)])
    def flow_of_a_day(meter_id: str, on: date | None = None, zone: str = "UTC") -> FlowCourse:
        require_counter(meter_id)
        boundaries = chosen_period("day", on, zone)
        quantity = item("meters", meter_id, "Meter")["quantity"]
        return flow_course(store, meter_id, quantity, boundaries[0], boundaries[-1])

    async def worker() -> None:
        """Take the requested photos. A slow camera must only delay its own photos."""
        turns: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        running: set[asyncio.Task[None]] = set()

        async def take_turn(job) -> None:
            meter = store.one("SELECT device_id FROM meters WHERE id=?", (job["meter_id"],))
            async with turns[meter["device_id"] if meter else ""]:
                await take_requested_photo(job)

        try:
            while not stop.is_set():
                if len(running) >= queue.maxsize:
                    await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                try:
                    jid = await asyncio.wait_for(queue.get(), timeout=0.5)
                except TimeoutError:
                    continue
                queue.task_done()
                job = store.one("SELECT * FROM jobs WHERE id=?", (jid,))
                if not job or job["state"] != "queued":
                    continue
                task = asyncio.create_task(take_turn(job))
                running.add(task)
                task.add_done_callback(running.discard)
        finally:
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    async def take_requested_photo(job) -> None:
        jid = job["id"]
        store.execute("UPDATE jobs SET state='running',updated_at=? WHERE id=?", (now(), jid))
        try:
            worker_started = monotonic()
            queue_seconds = (datetime_now() - parse_time(job["created_at"])).total_seconds()
            meter = item("meters", job["meter_id"], "Meter")
            device = item("devices", meter["device_id"], "Device")
            url = device["snapshot_url"]
            native = native_host(device["id"])
            drawn = virtual.row(device["id"])
            host = native or urlsplit(url or "").hostname
            if not (drawn or native and local_pairing) and not allowed(host):
                raise RuntimeError("camera_network_denied")
            scheduled = store.one("SELECT 1 FROM scheduled_capture_jobs WHERE job_id=?", (jid,))
            if native or drawn:
                attempts = 3 if scheduled else 2
                for attempt in range(attempts):
                    started = monotonic()
                    try:
                        photo = await asyncio.to_thread(camera_image, device["id"], native)
                        if not scheduled:
                            photo = await asyncio.to_thread(
                                improve_first_photos, meter, native, photo
                            )
                        image_data, image, _ = photo
                        break
                    except native_camera.PhotoDisconnected:
                        if scheduled or attempt == attempts - 1 or monotonic() - started > 2:
                            raise
                    except native_camera.CameraUnavailable:
                        if attempt == attempts - 1:
                            raise
                        await asyncio.sleep(2)
                    except (native_camera.PhotoTimeout, native_camera.InvalidCameraImage):
                        # A manual photo is only retried before successful connection.
                        if not scheduled or attempt == attempts - 1:
                            raise
                        await asyncio.sleep(2)
            else:
                image_data = await network_photo(url)
                image = await asyncio.to_thread(decode_jpeg, image_data)
            frame_ready = monotonic()
            cap = await asyncio.to_thread(
                save_photo,
                meter["id"],
                image_data,
                image,
                "snapshot",
                accept_snapshot=scheduled is not None,
                expected_device_id=device["id"],
            )
            store.execute(
                "UPDATE jobs SET state='succeeded',capture_id=?,updated_at=? WHERE id=?",
                (cap["id"], now(), jid),
            )
            processed = monotonic()
            if not scheduled and queue_seconds + processed - worker_started >= 5:
                logging.getLogger("uvicorn.error").info(
                    "Manual photo job: queue_s=%.2f fetch_s=%.2f process_s=%.2f",
                    queue_seconds,
                    frame_ready - worker_started,
                    processed - frame_ready,
                )
        except Exception as exc:
            code = capture_error_code(exc)
            logger.warning(
                "Snapshot capture failed (%s)", code, extra={"job_id": jid, "error_code": code}
            )
            store.execute(
                "UPDATE jobs SET state='failed',error_code=?,updated_at=? WHERE id=?",
                (code, now(), jid),
            )

    async def scheduler() -> None:
        while not stop.is_set():
            try:
                scheduled_updates(datetime_now())
                for meter in store.rows(
                    "SELECT m.id,m.device_id,m.interval_seconds,d.snapshot_url,n.version "
                    "FROM meters m JOIN devices d ON d.id=m.device_id "
                    "LEFT JOIN native_cameras n ON n.device_id=d.id "
                    "WHERE m.enabled=1 AND "
                    "(d.snapshot_url IS NOT NULL OR n.host IS NOT NULL OR d.board=?)",
                    (virtual_cameras.BOARD,),
                ):
                    if native_camera.supports_autonomous_capture(meter["version"]):
                        continue
                    if builds.status(meter["device_id"]).state in (
                        "checking",
                        "uploading",
                        "reconnecting",
                    ):
                        continue
                    last = store.one(
                        "SELECT j.created_at FROM jobs j "
                        "LEFT JOIN meter_camera_changes c ON c.meter_id=j.meter_id "
                        "WHERE j.meter_id=? AND j.rowid>COALESCE(c.previous_job_rowid,0) "
                        "ORDER BY j.rowid DESC LIMIT 1",
                        (meter["id"],),
                    )
                    open_job = store.one(
                        "SELECT 1 AS active FROM jobs WHERE meter_id=? "
                        "AND state IN ('queued','running') LIMIT 1",
                        (meter["id"],),
                    )
                    if not open_job and (
                        not last
                        or (datetime_now() - parse_time(last["created_at"])).total_seconds()
                        >= meter["interval_seconds"]
                    ):
                        if queue.qsize() < queue.maxsize:
                            job = store.create_job(meter["id"], None, scheduled=True)
                            queue.put_nowait(job["id"])
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(
                    "Scheduler tick failed", extra={"error_code": "scheduler_tick_failed"}
                )
                await asyncio.sleep(5)

    async def collect_camera(device_id):
        # The status check runs at the same pace. Skipping a busy camera could make both meet
        # again on every round, so that no photo is collected for a long time.
        busy_until = monotonic() + CAMERA_COLLECTION_INTERVAL
        while not reserve_for_background(device_id):
            if stop.is_set() or monotonic() >= busy_until:
                return
            await asyncio.sleep(0.25)
        try:
            identity = store.one("SELECT * FROM native_cameras WHERE device_id=?", (device_id,))
            if not identity or not (local_pairing or allowed(identity["host"])):
                return
            meters = store.rows(
                "SELECT m.id,m.quantity,m.last_capture_at,m.interval_seconds,s.frame_id "
                "FROM meters m "
                "LEFT JOIN autonomous_capture_state s ON s.meter_id=m.id "
                "WHERE m.device_id=? AND m.enabled=1 ORDER BY m.interval_seconds,m.id",
                (device_id,),
            )
            known_id = meters[0]["frame_id"] if meters else None
            settings = photo_settings(device_id)
            parameters = settings.device_parameters(meters[0]["interval_seconds"] if meters else 0)
            signature = (
                identity["host"],
                identity["mac"],
                identity["version"],
                identity["checked_at"],
                tuple(parameters.items()),
            )
            if not meters and idle_synced.get(device_id) == signature:
                return
            idle_synced.pop(device_id, None)
            transfer = asyncio.create_task(
                native_camera.latest_capture(
                    identity["host"],
                    builds.identity(device_id)["api_encryption_key"],
                    hostname(device_id),
                    identity["mac"],
                    parameters,
                    known_id,
                )
            )
            collection_transfers[device_id] = transfer
            try:
                frame = await transfer
            except asyncio.CancelledError:
                if stop.is_set() or not transfer.cancelled():
                    raise
                return
            finally:
                collection_transfers.pop(device_id, None)
            if not meters:
                idle_synced[device_id] = signature
        finally:
            camera_capture_locks[device_id].release()
        if frame is None or stop.is_set():
            return
        async with imports:
            unreadable = await asyncio.to_thread(
                import_camera_frame, device_id, frame, meters, settings
            )
        running = light_tasks.get(device_id)
        if unreadable and (running is None or running.done()):
            # Other cameras must not wait for these additional photos.
            light_tasks[device_id] = asyncio.create_task(
                asyncio.to_thread(
                    try_other_light,
                    device_id,
                    identity["host"],
                    settings,
                    unreadable,
                    sum(meter["quantity"] != "gauge" for meter in meters),
                )
            )

    def import_camera_frame(device_id, frame, meters, settings):
        original = decode_jpeg(frame.jpeg)
        image = settings.enhance(original)
        data = frame.jpeg if image is original else encode_jpeg(image)
        stamp = frame.captured_at.isoformat(timespec="seconds").replace("+00:00", "Z")
        unreadable = []
        # A gauge takes longer to read and must not delay the others.
        for meter in sorted(meters, key=lambda meter: meter["quantity"] == "gauge"):
            if meter["frame_id"] == frame.id:
                continue
            with store.lock:
                current = store.one(
                    "SELECT enabled,device_id,last_capture_at,baseline_at FROM meters WHERE id=?",
                    (meter["id"],),
                )
                if not current or not current["enabled"] or current["device_id"] != device_id:
                    continue
                previous = current["last_capture_at"]
                # A manual photo can overtake a scheduled one, which still provides the reading.
                overtaken = (
                    previous
                    and (parse_time(previous) - frame.captured_at).total_seconds()
                    < meter["interval_seconds"]
                    and (
                        not current["baseline_at"]
                        or parse_time(current["baseline_at"]) < frame.captured_at
                    )
                )
                if previous and stamp <= previous and not overtaken:
                    store.execute(
                        "INSERT INTO autonomous_capture_state VALUES(?,?) "
                        "ON CONFLICT(meter_id) DO UPDATE SET frame_id=excluded.frame_id",
                        (meter["id"], frame.id),
                    )
                    continue
                if meter["interval_seconds"] > meters[0]["interval_seconds"] and previous:
                    if (frame.captured_at - parse_time(previous)).total_seconds() + 1 < meter[
                        "interval_seconds"
                    ]:
                        continue
            cap = save_photo(
                meter["id"],
                data,
                image,
                "snapshot",
                accept_snapshot=True,
                frame_id=frame.id,
                captured_at=stamp,
                expected_device_id=device_id,
            )
            if meter["quantity"] == "gauge":
                # The light belongs to the meters. A gauge must neither change nor delay it.
                continue
            # Without an earlier reading, an unexpected value could not be recognized as wrong.
            if store.one(
                "SELECT 1 FROM estimates e JOIN captures c ON c.id=e.capture_id "
                "JOIN meters m ON m.id=c.meter_id "
                "WHERE c.id=? AND e.status='unreadable' AND m.baseline_value IS NOT NULL",
                (cap["id"],),
            ):
                unreadable.append((meter["id"], cap["id"]))
            elif store.one("SELECT 1 FROM reading_reviews WHERE capture_id=?", (cap["id"],)):
                light_searches[device_id].readable()
        return unreadable

    def read_in_background(frame):
        return analysis.calculate(
            analyze, frame, priority=Priority.BACKGROUND, meter_id=frame.meter_id
        )

    def try_other_light(device_id, host, settings, unreadable, meter_count):
        """Repeat an unreadable scheduled photo with other light and keep what works repeatedly."""
        try:
            waiting = [
                (meter_id, capture_id)
                for meter_id, capture_id in unreadable
                if light_may_help(read_in_background(analysis.load(meter_id, capture_id)))
            ]
            if not waiting:
                return
            search = light_searches[device_id]
            photo = analysis.load(*waiting[0]).image
            for better in search.candidates(settings, photo, monotonic()):
                if (
                    stop.is_set()
                    or waiting_photos[device_id]
                    or photo_settings(device_id) != settings
                    or builds.status(device_id).state in ("checking", "uploading", "reconnecting")
                ):
                    return
                data, image, _ = camera_image(device_id, host, settings=better)
                if better.has_glare(image):
                    continue
                solved = [
                    (meter_id, capture_id)
                    for meter_id, capture_id in waiting
                    if read_with_other_light(device_id, meter_id, capture_id, data, image)
                ]
                if solved == waiting:
                    # Light that helps one meter must not hide another one on the same photo.
                    if (
                        search.succeeded(better, monotonic())
                        and len(solved) == len(unreadable) == meter_count
                    ):
                        replace_automatic_light(device_id, settings, better)
                    return
                waiting = [entry for entry in waiting if entry not in solved]
            if monotonic() >= search.not_before:
                search.failed(monotonic())
        except (native_camera.CameraError, AnalysisError, HTTPException):
            light_searches[device_id].failed(monotonic())
            logger.warning("Other light could not be tried", extra={"device_id": device_id})
        except Exception:
            light_searches[device_id].failed(monotonic())
            logger.exception("Trying other light failed", extra={"device_id": device_id})

    def read_with_other_light(device_id, meter_id, capture_id, data, image):
        """Store the photo only if it is readable. The usual limits still decide on its value."""
        result = read_in_background(analysis.load(meter_id, capture_id, image))
        if result.candidate_value is None:
            return False
        if not meter_row(meter_id)["enabled"]:
            return False
        cap = save_photo(
            meter_id, data, image, "snapshot", accept_snapshot=True, expected_device_id=device_id
        )
        return bool(store.one("SELECT 1 FROM reading_reviews WHERE capture_id=?", (cap["id"],)))

    def check_overdue_photos() -> None:
        """Notice scheduled photos that never arrived, whatever the cause."""
        meters = [
            meter
            for meter in store.rows(
                "SELECT m.id,m.device_id,m.interval_seconds,m.last_capture_at,n.version "
                "FROM meters m JOIN native_cameras n ON n.device_id=m.device_id "
                "WHERE m.enabled=1"
            )
            if native_camera.supports_autonomous_capture(meter["version"])
        ]
        shortest: dict[str, int] = {}
        for meter in meters:
            device_id, interval = meter["device_id"], meter["interval_seconds"]
            shortest[device_id] = min(interval, shortest.get(device_id, interval))
        active = {meter["id"] for meter in meters}
        overdue_photos.intersection_update(active)
        for ident in expected_photos.keys() - active:
            del expected_photos[ident]
        for meter in meters:
            ident, device_id = meter["id"], meter["device_id"]
            current = datetime_now()
            schedule = device_id, meter["interval_seconds"]
            updating = builds.status(device_id).state in ("checking", "uploading", "reconnecting")
            if updating or expected_photos.get(ident, (None,))[0] != schedule:
                expected_photos[ident] = schedule, current
                overdue_photos.discard(ident)
            since = expected_photos[ident][1]
            if meter["last_capture_at"]:
                since = max(since, parse_time(meter["last_capture_at"]))
            allowed_gap = timedelta(seconds=meter["interval_seconds"]) + PHOTO_OVERDUE_GRACE
            if meter["interval_seconds"] > shortest[device_id]:
                # This meter uses every n-th photo, so its next one can come a little later.
                allowed_gap += timedelta(seconds=shortest[device_id])
            if current - since <= allowed_gap:
                if ident in overdue_photos:
                    overdue_photos.remove(ident)
                    logger.warning("Scheduled photos arrive again", extra={"meter_id": ident})
            elif ident not in overdue_photos:
                overdue_photos.add(ident)
                logger.warning(
                    "No scheduled photo for %d seconds, expected every %d seconds",
                    (current - since).total_seconds(),
                    meter["interval_seconds"],
                    extra={"meter_id": ident, "device_id": device_id},
                )

    async def keep_collecting(device_id: str) -> None:
        """Collect the photos of one camera at its own pace, until the camera is removed."""
        wanted = collection_wanted[device_id] = asyncio.Event()
        try:
            while not stop.is_set():
                wanted.clear()
                camera = store.one(
                    "SELECT version FROM native_cameras WHERE device_id=?", (device_id,)
                )
                if not camera:
                    return
                if native_camera.supports_autonomous_capture(
                    camera["version"]
                ) and not camera_updating(device_id):
                    try:
                        await collect_camera(device_id)
                        check_overdue_photos()
                    except Exception as exc:
                        logger.warning(
                            "Autonomous camera sync failed",
                            extra={"device_id": device_id, "error_code": type(exc).__name__},
                        )
                with suppress(TimeoutError):
                    await asyncio.wait_for(wanted.wait(), CAMERA_COLLECTION_INTERVAL)
        finally:
            del collection_wanted[device_id]

    async def collect_autonomous_captures() -> None:
        collectors: dict[str, asyncio.Task[None]] = {}
        try:
            while not stop.is_set():
                if capture_config_changed.is_set():
                    # Changed settings reach all cameras right away.
                    capture_config_changed.clear()
                    for wanted in collection_wanted.values():
                        wanted.set()
                for row in store.rows("SELECT device_id FROM native_cameras"):
                    device_id = row["device_id"]
                    if device_id not in collectors or collectors[device_id].done():
                        collectors[device_id] = asyncio.create_task(keep_collecting(device_id))
                check_overdue_photos()
                with suppress(TimeoutError):
                    await asyncio.wait_for(
                        capture_config_changed.wait(), CAMERA_COLLECTION_INTERVAL
                    )
        finally:
            for task in collectors.values():
                task.cancel()
            await asyncio.gather(*collectors.values(), return_exceptions=True)

    static = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if static.exists():
        app.mount("/", StaticFiles(directory=static, html=True), name="frontend")
    return app


def datetime_now():
    return datetime.now(UTC)


def parse_time(value: str):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def secrets_equal(a: str, b: str) -> bool:
    import hmac

    return hmac.compare_digest(a.encode(), b.encode())


def bounded(limit: int, offset: int) -> None:
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(
            422,
            detail={
                "code": "invalid_page",
                "message": "limit must be 1..500 and offset nonnegative.",
            },
        )
