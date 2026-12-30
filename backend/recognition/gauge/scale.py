"""Convert needle angles into values. All angles are clockwise from the top, in degrees."""

from bisect import bisect_right
from dataclasses import dataclass
from itertools import pairwise
from math import atan2, cos, degrees, floor, hypot, log10, radians, sin

# A resting needle often lies on a pin just outside the scale.
LARGEST_REST = 10.0
SHORTEST_ARC = 30.0
# Values have at most six decimals.
SMALLEST_RANGE = 1e-4


@dataclass(frozen=True)
class Mark:
    """A position in the photo that a person or the app knows the value of."""

    x: float
    y: float
    value: float


@dataclass(frozen=True)
class Scale:
    """The scale as it appears in the reference photo, with at least its two ends.

    The marks follow each other clockwise. Between two marks the value changes evenly.
    """

    x: float
    y: float
    marks: tuple[Mark, ...]

    def __post_init__(self) -> None:
        if len(self.marks) < 2:
            raise ValueError("Mark the beginning and the end of the scale.")
        steps = [b.value - a.value for a, b in pairwise(self.marks)]
        if not (all(step > 0 for step in steps) or all(step < 0 for step in steps)) or (
            self.high - self.low < SMALLEST_RANGE
        ):
            raise ValueError("The numbers must rise or fall along the scale.")
        if min(hypot(m.x - self.x, m.y - self.y) for m in self.marks) < 10:
            raise ValueError("The points must follow each other clockwise.")
        if not SHORTEST_ARC <= self.sweep < 360 or any(turn <= 0 for turn in self.turns[1:]):
            raise ValueError("The points must follow each other clockwise.")

    @property
    def start(self) -> float:
        return angle_of(self.marks[0].x - self.x, self.marks[0].y - self.y)

    @property
    def turns(self) -> list[float]:
        """The angle from the first mark to each mark."""
        turns = [0.0]
        for before, mark in pairwise(self.marks):
            first = angle_of(before.x - self.x, before.y - self.y)
            second = angle_of(mark.x - self.x, mark.y - self.y)
            turns.append(turns[-1] + (second - first) % 360)
        return turns

    @property
    def sweep(self) -> float:
        return self.turns[-1]

    @property
    def radius(self) -> float:
        distances = [hypot(m.x - self.x, m.y - self.y) for m in self.marks]
        return sum(distances) / len(distances)

    @property
    def low(self) -> float:
        return min(self.marks[0].value, self.marks[-1].value)

    @property
    def high(self) -> float:
        return max(self.marks[0].value, self.marks[-1].value)

    @property
    def rest(self) -> float:
        return min(LARGEST_REST, (360 - self.sweep) / 3)

    def value(self, angle: float) -> float | None:
        """Return nothing for a needle that points far away from the scale."""
        turn = (angle - self.start) % 360
        turns = self.turns
        if turn > turns[-1]:
            if 360 - turn <= self.rest:
                return self.marks[0].value
            return self.marks[-1].value if turn - turns[-1] <= self.rest else None
        index = min(bisect_right(turns, turn), len(turns) - 1)
        before, after = self.marks[index - 1], self.marks[index]
        part = (turn - turns[index - 1]) / (turns[index] - turns[index - 1])
        return before.value + part * (after.value - before.value)

    def angle(self, value: float) -> float:
        if not self.low <= value <= self.high:
            raise ValueError("The value is not on the scale.")
        for (before, after), (first, second) in zip(
            pairwise(self.marks), pairwise(self.turns), strict=True
        ):
            part = (value - before.value) / (after.value - before.value)
            if 0 <= part <= 1:
                return (self.start + first + part * (second - first)) % 360
        raise AssertionError("The marks cover the whole scale.")

    @property
    def step(self) -> float:
        """The smallest difference worth showing, about a hundredth of the scale."""
        rough = (self.high - self.low) / 100
        size = 10.0 ** floor(log10(rough) + 1e-9)
        return max(size * factor for factor in (1, 2, 5) if size * factor <= rough * 1.000001)

    def settled(self, value: float, previous: float | None) -> str:
        """Round to a step, but keep the previous value while the needle only trembles."""
        if previous is not None and abs(value - previous) < 0.75 * self.step:
            value = previous
        else:
            value = round(value / self.step) * self.step
        places = max(0, -floor(log10(self.step) + 1e-9))
        return format(min(self.high, max(self.low, value)) + 0.0, f".{places}f")


def angle_of(x: float, y: float) -> float:
    return degrees(atan2(x, -y)) % 360


def turned(angle: float) -> tuple[float, float]:
    """Return the direction of an angle as a step to the right and a step down."""
    return sin(radians(angle)), -cos(radians(angle))


def difference(first: float, second: float) -> float:
    return (first - second + 180) % 360 - 180
