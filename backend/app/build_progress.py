"""Translate local compiler milestones into estimates without retaining raw output."""

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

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

    @staticmethod
    def measure(root: Path) -> tuple[int, int]:
        planned = 0
        finished = 0
        for path in root.rglob("*"):
            if path.suffix in {".obj", ".o"}:
                finished += 1
            elif path.name == "build.ninja":
                try:
                    with path.open("rb") as plan:
                        planned += sum(
                            1 for line in plan if line.startswith(b"build ") and b".obj:" in line
                        )
                except OSError:
                    continue
        return finished, planned

    def observe(self, line: bytes) -> None:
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

    async def watch(self, root: Path) -> None:
        # Quiet builds do not print compilation commands. Count finished objects
        # inside this job’s private directory without reading their contents.
        while True:
            await asyncio.sleep(2)
            count, planned = await asyncio.to_thread(self.measure, root)
            self.total = max(self.total, planned)
            if count:
                if self.compiling_at is None:
                    self.compiling_at = time.monotonic()
                self.units = max(count, self.units)
                self.stage = max(3, self.stage)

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
