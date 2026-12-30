"""Cameras without hardware, which photograph a drawn instrument.

Everything after taking the photo is the same as for a real camera.
"""

from __future__ import annotations

import time
from decimal import Decimal
from random import randrange
from typing import Annotated, Any

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from backend.simulator.course import swing
from backend.simulator.instruments import INSTRUMENTS, Instrument
from backend.simulator.photo import Shot

from . import readings
from .photo_settings import PhotoSettings
from .store import Store, now

BOARD = "virtual-camera"
Number = Annotated[str, Field(pattern=r"^-?(?:0|[1-9]\d{0,9})(?:\.\d{1,6})?$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


def exposure(camera: PhotoSettings) -> float:
    """How bright these camera settings make a photo. A new camera has 1."""
    lamp = 0.3 + 0.7 * camera.flash / 100
    # The automatic exposure makes up for a part of the missing light.
    time = (
        camera.exposure_value / 300
        if camera.exposure_mode == "manual"
        else 2 ** (camera.exposure_compensation / 2) / lamp**0.4
    )
    gain = 1 if camera.sensor_gain < 0 else 0.7 + camera.sensor_gain / 10
    return float(lamp * time * gain)


class Picture(Input):
    """The faults of the photos. All zero, 100 % light and size is a good photo."""

    light: int = Field(default=100, ge=5, le=180)
    size: int = Field(default=100, ge=40, le=130)
    blur: int = Field(default=0, ge=0, le=100)
    noise: int = Field(default=0, ge=0, le=100)
    reflection: int = Field(default=0, ge=0, le=100)
    turn: int = Field(default=0, ge=-180, le=180)
    tilt: int = Field(default=0, ge=0, le=40)
    mirrored: bool = False
    covered: bool = False
    # The last wheel stands between two digits.
    rolling: bool = False

    def shot(self, camera: PhotoSettings, seed: int) -> Shot:
        # A dark photo gets a blue tint and dark edges, as with a small camera.
        dark = max(0.0, 1 - self.light / 100) ** 0.5
        return Shot(
            fill=0.86 * self.size / 100,
            turn=self.turn,
            tilt=self.tilt,
            tilt_direction=60,
            light=self.light / 100 * exposure(camera),
            tint=dark,
            falloff=0.8 * dark,
            # The lamp of the camera is what reflects.
            glare=1.6 * self.reflection / 100 * camera.flash / 100,
            blur=0.6 + 0.05 * self.blur,
            noise=2 + 0.12 * self.noise + 0.3 * max(0, camera.sensor_gain),
            quality=85 - self.noise // 2,
            hidden=self.covered,
            seed=seed,
        )


class Behavior(Input):
    # The average, if the consumption is natural.
    per_hour: Number
    # Consumption that goes up and down, or a needle that moves around its value.
    moving: bool = False
    # Whether Home Assistant gets the readings of this camera.
    publish: bool = False
    picture: Picture = Picture()


class Change(Behavior):
    # Without a value, the instrument goes on from where it is.
    value: Number | None = None


class Preview(Input):
    value: Number | None = None
    picture: Picture


class VirtualCamera(Behavior):
    instrument: str
    # What the instrument shows now.
    value: str


class VirtualInstrument(BaseModel):
    id: str
    quantity: str
    unit: str
    # The ends of the scale. A counter starts again at zero after the highest value.
    low: str
    high: str
    step: str
    counts: bool
    max_per_hour: str


def plain(value: Decimal) -> str:
    """Decimal digits without an exponent and without a negative zero."""
    return format(abs(value) if value == 0 else value, "f")


def describe(instrument: Instrument) -> VirtualInstrument:
    return VirtualInstrument(
        id=instrument.id,
        quantity=instrument.quantity,
        unit=instrument.unit,
        low=plain(instrument.low),
        high=plain(instrument.high),
        step=plain(instrument.step),
        counts=instrument.counts,
        max_per_hour=plain(instrument.max_per_hour),
    )


def take_photo(
    instrument: Instrument, value: Decimal, picture: Picture, camera: PhotoSettings
) -> Image.Image:
    shot = picture.shot(camera, randrange(1 << 32))
    photo = instrument.photograph(value, shot, picture.rolling)
    return photo.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if picture.mirrored else photo


class VirtualCameras:
    def __init__(self, store: Store):
        self.store = store

    def row(self, device_id: str) -> dict[str, Any] | None:
        return self.store.one("SELECT * FROM virtual_cameras WHERE device_id=?", (device_id,))

    def instrument(self, device_id: str) -> Instrument | None:
        row = self.row(device_id)
        return INSTRUMENTS[row["instrument"]] if row else None

    def add(self, device_id: str, ident: str) -> None:
        """Called inside the caller's locked transaction."""
        instrument = INSTRUMENTS[ident]
        self.store.db.execute(
            "INSERT INTO virtual_cameras VALUES(?,?,?,?,?,?,?,?)",
            (
                device_id,
                ident,
                plain(instrument.value),
                time.time(),
                plain(instrument.per_hour),
                1,
                0,
                Picture().model_dump_json(),
            ),
        )

    @staticmethod
    def exact_value(row: dict[str, Any]) -> Decimal:
        """The position of the wheels or of the needle at this moment."""
        instrument = INSTRUMENTS[row["instrument"]]
        value = Decimal(row["value"])
        # A clock that was set back must not turn the counter back below its start.
        passed = max(0.0, time.time() - row["since"])
        seed = row["device_id"]
        if instrument.counts:
            per_hour = Decimal(row["per_hour"])
            if row["moving"]:
                # Without the summer time, because an hour that repeats would turn it back.
                start = row["since"] - time.timezone
                added = instrument.used(seed, start, start + passed, per_hour)
            else:
                added = per_hour * Decimal(f"{passed:.3f}") / 3600
            return (value + added) % instrument.high
        if row["moving"]:
            part = Decimal(f"{swing(seed, passed):.6f}")
            value += (instrument.high - instrument.low) * part
        return min(max(value, instrument.low), instrument.high)

    def get(self, row: dict[str, Any]) -> VirtualCamera:
        instrument = INSTRUMENTS[row["instrument"]]
        return VirtualCamera(
            instrument=instrument.id,
            value=plain(instrument.shown(self.exact_value(row))),
            per_hour=row["per_hour"],
            moving=bool(row["moving"]),
            publish=bool(row["publish"]),
            picture=Picture.model_validate_json(row["picture"]),
        )

    def photo(self, row: dict[str, Any], camera: PhotoSettings) -> Image.Image:
        picture = Picture.model_validate_json(row["picture"])
        return take_photo(INSTRUMENTS[row["instrument"]], self.exact_value(row), picture, camera)

    def preview(self, row: dict[str, Any], body: Preview, camera: PhotoSettings) -> Image.Image:
        instrument = INSTRUMENTS[row["instrument"]]
        value = self.exact_value(row) if body.value is None else check(instrument, body.value)
        return take_photo(instrument, value, body.picture, camera)

    def change(self, device_id: str, body: Change) -> None:
        """Called inside the caller's locked transaction."""
        row = self.row(device_id)
        assert row
        instrument = INSTRUMENTS[row["instrument"]]
        if not 0 <= Decimal(body.per_hour) <= instrument.max_per_hour:
            raise ValueError("Choose a smaller consumption.")
        value, since = Decimal(row["value"]), row["since"]
        if body.value is not None:
            value, since = check(instrument, body.value), time.time()
        elif instrument.counts or row["moving"] and not body.moving:
            value, since = self.exact_value(row), time.time()
        elif body.moving and not row["moving"]:
            since = time.time()
        self.store.db.execute(
            "UPDATE virtual_cameras SET value=?,since=?,per_hour=?,moving=?,publish=?,picture=? "
            "WHERE device_id=?",
            (
                plain(value),
                since,
                body.per_hour,
                body.moving,
                body.publish,
                body.picture.model_dump_json(),
                device_id,
            ),
        )
        if body.value is None or not instrument.counts:
            return
        # Otherwise the app would refuse the next readings, as with a replaced meter.
        for meter in self.store.rows(
            "SELECT id FROM meters WHERE device_id=? AND baseline_value IS NOT NULL", (device_id,)
        ):
            event = readings.add(
                self.store, meter["id"], plain(instrument.shown(value)), "", now(), reset=True
            )
            readings.count_usage(self.store, meter["id"], event)


def check(instrument: Instrument, value: str) -> Decimal:
    number = Decimal(value)
    if number < instrument.low or number > instrument.high:
        raise ValueError("The instrument cannot show this value.")
    if instrument.counts and number == instrument.high:
        raise ValueError("The instrument cannot show this value.")
    return number
