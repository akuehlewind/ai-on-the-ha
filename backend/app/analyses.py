"""Read photos in separate processes, so that no camera holds up another one.

Python threads share one processor core, and a thread that hangs cannot be stopped. A process has
a core of its own, and it can be ended and replaced if a photo takes too long.
"""

import logging
import multiprocessing
import os
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from itertools import count
from multiprocessing.connection import Connection
from time import monotonic
from typing import Any

logger = logging.getLogger(__name__)


class Priority(IntEnum):
    """Who goes first when several analyses wait."""

    REQUESTED = 0  # A person waits for this photo.
    SCHEDULED = 1
    PREVIEW = 2
    BACKGROUND = 3


AUTOMATIC = (Priority.SCHEDULED, Priority.BACKGROUND)


class Replaced(Exception):
    """A newer request made this one pointless before it started."""


class Unfinished(Exception):
    """The analysis took too long, or its process ended without a result."""


class Closed(Exception):
    """The app is shutting down."""


# A photo takes about a second, and several times as long on a small or busy computer.
LIMIT = 120.0
# The first start loads the image libraries from disk.
START_LIMIT = 120.0
# A photo that cannot be finished is often followed by similar ones from the same camera.
PAUSE = 600.0
# With many cameras there is always a photo waiting, but previews must not wait forever.
PATIENCE = 10.0


def places() -> int:
    """Return how many analyses may run at the same time.

    Even a single core gets two, so that a quick photo never waits for the end of a slow one.
    Each process needs up to 250 MB, so more than that also depends on the memory.
    """
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**30
    return max(2, min(4, os.process_cpu_count() or 1, memory))


def serve(connection: Connection) -> None:
    """Calculate in the helper process until the app ends."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # The app and Home Assistant stay quick, and the processes do not compete for the cores.
    os.nice(5)
    os.environ["OPENBLAS_NUM_THREADS"] = "1"

    import cv2

    import backend.recognition.analysis
    import backend.recognition.gauge.reader
    import backend.recognition.layout
    import backend.recognition.proposals  # noqa: F401

    cv2.setNumThreads(1)
    connection.send((True, None))
    while True:
        try:
            function, arguments = connection.recv()
        except EOFError:
            return
        try:
            answer = True, function(*arguments)
        except Exception as exc:
            answer = False, exc
        try:
            connection.send(answer)
        except Exception as exc:
            # Not every error can be sent to another process.
            connection.send((False, RuntimeError(f"{type(exc).__name__}: {answer[1]!r}")))


class Helper:
    """A process that stays ready for the next photo."""

    def __init__(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._connection, remote = context.Pipe()
        self._process = context.Process(
            target=serve, args=(remote,), name="photo-analysis", daemon=True
        )
        self._process.start()
        remote.close()
        self._ready = False

    def _answer(self, limit: float) -> tuple[bool, Any]:
        if not self._connection.poll(limit):
            raise Unfinished(f"No result after {limit:.0f} seconds.")
        answer: tuple[bool, Any] = self._connection.recv()
        return answer

    def run(self, function: Callable[..., Any], arguments: tuple[Any, ...]) -> Any:
        try:
            if not self._ready:
                self._answer(START_LIMIT)
                self._ready = True
            self._connection.send((function, arguments))
            succeeded, result = self._answer(LIMIT)
        except (EOFError, OSError) as exc:
            raise Unfinished("The process ended without a result.") from exc
        if not succeeded:
            raise result
        return result

    def alive(self) -> bool:
        return self._process.is_alive()

    def stop(self) -> None:
        """End the process, also while another thread waits for its answer."""
        self._process.kill()

    def release(self) -> None:
        self._process.kill()
        self._process.join()
        self._connection.close()


@dataclass(frozen=True)
class Waiter:
    priority: Priority
    number: int
    since: float
    meter_id: str

    @property
    def photo(self) -> bool:
        return self.priority <= Priority.SCHEDULED


class Analyses:
    """Share a few processes fairly between all cameras.

    Only one photo of a meter is read at a time, so a slow camera never takes all places. One
    place is always left for photos, whatever else there is to do.
    """

    def __init__(self, size: int | None = None) -> None:
        self.size = size or places()
        self._changed = threading.Condition()
        self._running: list[Waiter] = []
        self._waiting: list[Waiter] = []
        self._newest: dict[str, int] = {}
        self._paused: dict[str, float] = {}
        self._numbers = count()
        self._idle: list[Helper] = []
        self._busy: set[Helper] = set()
        self._closed = False

    def run[T](
        self,
        function: Callable[..., T],
        *arguments: Any,
        priority: Priority,
        meter_id: str = "",
        replaces: str | None = None,
    ) -> T:
        """Return the result of a function that can be imported.

        A newer request with the same name in `replaces` takes the place of a waiting one.
        """
        waiter = self._wait_for_place(priority, meter_id, replaces)
        try:
            result: T = self._calculate(function, arguments)
            return result
        except Unfinished as exc:
            logger.warning("Photo analysis stopped: %s", exc, extra={"meter_id": meter_id})
            if waiter.photo:
                self._paused[meter_id] = monotonic() + PAUSE
            raise
        finally:
            with self._changed:
                self._running.remove(waiter)
                self._call_next()

    def close(self) -> None:
        """Stop all analyses. Nothing waits for their end anymore."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()
            for helper in self._busy:
                helper.stop()
            idle, self._idle = self._idle, []
        for helper in idle:
            helper.release()

    def _calculate(self, function: Callable[..., Any], arguments: tuple[Any, ...]) -> Any:
        with self._changed:
            if self._closed:
                raise Closed
            helper = self._idle.pop() if self._idle else None
            if helper is None or not helper.alive():
                # Only as many processes as needed at the same time are ever started.
                lost, helper = helper, Helper()
                if lost:
                    lost.release()
            self._busy.add(helper)
        usable = False
        try:
            result = helper.run(function, arguments)
            usable = True
            return result
        except Unfinished:
            if self._closed:
                raise Closed from None
            raise
        except Exception:
            usable = True  # The calculation itself failed, not its process.
            raise
        finally:
            with self._changed:
                self._busy.remove(helper)
                usable = usable and not self._closed
                if usable:
                    self._idle.append(helper)
            if not usable:
                helper.release()

    def _wait_for_place(self, priority: Priority, meter_id: str, replaces: str | None) -> Waiter:
        with self._changed:
            if priority in AUTOMATIC and monotonic() < self._paused.get(meter_id, 0):
                raise Unfinished("The last photo of this meter could not be finished.")
            waiter = Waiter(priority, next(self._numbers), monotonic(), meter_id)
            self._waiting.append(waiter)
            if replaces is not None:
                self._newest[replaces] = waiter.number
            self._call_next()
            while waiter not in self._running:
                replaced = replaces is not None and self._newest.get(replaces) != waiter.number
                if replaced or self._closed:
                    self._waiting.remove(waiter)
                    raise Replaced if replaced else Closed
                self._changed.wait()
            if replaces is not None and self._newest.get(replaces) == waiter.number:
                del self._newest[replaces]
            return waiter

    def _call_next(self) -> None:
        while len(self._running) < self.size:
            others = sum(not waiter.photo for waiter in self._running)
            taken = {(waiter.photo, waiter.meter_id) for waiter in self._running}
            ready = [
                waiter
                for waiter in self._waiting
                if (waiter.photo, waiter.meter_id) not in taken
                and (waiter.photo or others < self.size - 1)
            ]
            if not ready:
                break
            chosen = min(ready, key=lambda waiter: waiter.number)
            if monotonic() - chosen.since < PATIENCE:
                chosen = min(ready, key=lambda waiter: (waiter.priority, waiter.number))
            self._waiting.remove(chosen)
            self._running.append(chosen)
        self._changed.notify_all()
