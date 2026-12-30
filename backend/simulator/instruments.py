"""The instruments that a virtual camera can look at."""

from dataclasses import dataclass, replace
from decimal import ROUND_DOWN, Decimal

from PIL import Image

from . import gauges, meters
from .course import ENERGY, GAS, MACHINE, WATER, Course
from .gauges import GAUGES, Gauge
from .meters import METERS, Meter
from .photo import NORMAL, Shot


@dataclass(frozen=True)
class Instrument:
    id: str
    quantity: str
    face: Meter | Gauge
    value: Decimal  # What the instrument shows at first.
    per_hour: Decimal = Decimal(0)
    # Below the consumption that the app accepts for a new meter.
    max_per_hour: Decimal = Decimal(0)
    # The highest consumption at any moment, so that the app accepts every reading.
    peak: Decimal = Decimal(0)
    course: Course | None = None

    @property
    def unit(self) -> str:
        return self.face.unit

    @property
    def low(self) -> Decimal:
        return Decimal(0) if isinstance(self.face, Meter) else Decimal(str(self.face.low))

    @property
    def high(self) -> Decimal:
        """The end of the scale, or the value at which a counter starts again at zero."""
        face = self.face
        return face.capacity if isinstance(face, Meter) else Decimal(str(face.high))

    @property
    def counts(self) -> bool:
        return isinstance(self.face, Meter)

    @property
    def step(self) -> Decimal:
        """The smallest difference that can be seen."""
        if isinstance(self.face, Meter):
            return Decimal(1).scaleb(-self.face.places)
        return (self.high - self.low) / 1000

    def used(self, seed: str, start: float, end: float, per_hour: Decimal) -> Decimal:
        """The natural consumption between two moments. On average, it is per_hour."""
        assert self.course
        if not per_hour:
            return Decimal(0)
        room = (float(self.peak / per_hour) - 1) / (self.course.top - 1)
        hours = self.course.hours_between(seed, start, end, min(1.0, room))
        return per_hour * Decimal(f"{hours:.9f}")

    def shown(self, value: Decimal) -> Decimal:
        """What a person reads: the last wheel or dial only counts complete steps."""
        if not isinstance(self.face, Meter):
            return value.quantize(Decimal("0.001"))
        return (value % self.high).quantize(self.step, ROUND_DOWN)

    def photograph(self, value: Decimal, shot: Shot = NORMAL, rolling: bool = False) -> Image.Image:
        if isinstance(self.face, Meter):
            return meters.photograph(self.face, value, shot, rolling)
        return gauges.photograph(self.face, float(value), shot)


def counter(
    ident: str, quantity: str, value: str, per_hour: str, most: str, peak: str, course: Course
) -> Instrument:
    amounts = Decimal(per_hour), Decimal(most), Decimal(peak)
    return Instrument(ident, quantity, METERS[ident], Decimal(value), *amounts, course)


def gauge(ident: str, face: str, value: str) -> Instrument:
    return Instrument(ident, "gauge", GAUGES[face], Decimal(value))


INSTRUMENTS = {
    instrument.id: instrument
    for instrument in (
        counter("water-dials", "water", "1234.5678", "0.3", "2", "4", WATER),
        counter("water-wheels", "water", "1234.567", "0.3", "2", "4", WATER),
        counter("gas-wheels", "gas", "2345.678", "0.5", "3", "4", GAS),
        counter("energy-wheels", "energy", "12345.6", "0.8", "5", "7", ENERGY),
        counter("hours", "generic", "1234.5", "0.5", "1", "1", MACHINE),
        gauge("pressure-10", "pressure 0-10 bar", "4.2"),
        gauge("pressure-360", "pressure 0-360 bar", "145"),
        gauge("vacuum", "vacuum", "-0.35"),
        gauge("thermometer", "thermometer", "21"),
        gauge("thermometer-120", "thermometer 0-120", "65"),
        gauge("two-scales", "two scales", "6.5"),
        gauge("dark-dial", "dark dial", "2.4"),
        gauge("ammeter", "ammeter", "25"),
    )
}


def small(shot: Shot, width: int) -> Shot:
    """The same view with fewer pixels, for a list of instruments."""
    return replace(shot, width=width, height=width * 3 // 4)
