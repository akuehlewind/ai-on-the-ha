"""Translate local compiler milestones into estimates without retaining raw output."""

import re
import time
from dataclasses import dataclass, field

# Fractions of a typical cold build. Only a validated image can reach 100%.
STAGES = (
    (b"", "Preparing camera software", 2),
    (b"Generating C++", "Generating camera code", 6),
    (b"Compiling app", "Preparing build tools", 12),
    (b"Compiling ", "Compiling camera software", 20),
    (b"Linking ", "Linking firmware", 92),
    (b"Building .pioenvs", "Packaging firmware", 96),
)


@dataclass
class BuildProgress:
    device: str
    duration: int
    start: float = field(default_factory=time.monotonic)
    stage: int = 0
    units: int = 0
    commands: int = 0
    total: int = 0
    compiling_at: float | None = None

    def observe(self, line: bytes) -> None:
        # ESP-IDF forwards Ninja's [completed/total] records on stdout. Nested
        # bootloader builds have their own counters; prefer the larger plan.
        step = re.match(rb"^\[(\d{1,7})/(\d{1,7})\]", line)
        if step:
            completed, total = map(int, step.groups())
            if 0 < completed <= total and total >= max(2, self.total):
                self.compiling_at = self.compiling_at or time.monotonic()
                self.total = total
                self.units = max(self.units, completed)
                self.stage = max(self.stage, 3)
        for index, (marker, _, _) in enumerate(STAGES[1:], 1):
            if marker in line:
                if index == 3 and b".o" not in line:
                    continue
                if index >= 4 and b"firmware." not in line:
                    continue
                self.stage = max(index, self.stage)
                if index == 3:
                    self.commands += 1
                    self.units = max(self.units, self.commands)
                break

    def status(self) -> dict[str, int | str]:
        elapsed = int(time.monotonic() - self.start)
        _, message, floor = STAGES[self.stage]
        ceiling = STAGES[self.stage + 1][2] - 1 if self.stage + 1 < len(STAGES) else 99
        percent = min(ceiling, max(floor, int(elapsed * 100 / self.duration)))
        remaining = min(self.duration - elapsed, round(self.duration * (100 - floor) / 100))
        if self.stage == 3 and self.total and self.compiling_at is not None:
            fraction = min(1, self.units / self.total)
            percent = min(ceiling, floor + int(72 * fraction))
            if fraction >= 0.05:
                seconds = time.monotonic() - self.compiling_at
                remaining = round(seconds * (1 - fraction) / fraction) + 5
        return dict(
            message=message,
            elapsed=elapsed,
            percent=percent,
            remaining=max(0, remaining),
            units=self.units,
        )
