"""Let photo analyses run one after the other.

Reading a photo consists of very many short calculations. Several of them at the same time slow each
other down so much that all together take many times longer than one after the other.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import IntEnum
from itertools import count
from time import monotonic


class Priority(IntEnum):
    """Who goes first when several analyses wait."""

    PHOTO = 0
    PREVIEW = 1
    BACKGROUND = 2


class Replaced(Exception):
    """A newer request made this one pointless before it started."""


# With many cameras there is always a photo waiting, but previews must not wait forever.
PATIENCE = 10.0


@dataclass(frozen=True)
class Waiter:
    priority: Priority
    number: int
    since: float


class Turns:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._current: Waiter | None = None
        self._numbers = count()
        self._waiting: list[Waiter] = []
        self._newest: dict[str, int] = {}

    def _call_next(self) -> None:
        if self._current is None and self._waiting:
            oldest = min(self._waiting, key=lambda waiter: waiter.number)
            if monotonic() - oldest.since < PATIENCE:
                oldest = min(self._waiting, key=lambda waiter: (waiter.priority, waiter.number))
            self._waiting.remove(oldest)
            self._current = oldest
        self._changed.notify_all()

    @contextmanager
    def take(self, priority: Priority, replaces: str | None = None) -> Iterator[None]:
        """Wait for a turn. A newer one with the same name replaces this one while it waits.

        Turns must not be nested, and nothing that holds a turn may wait for the database.
        """
        with self._changed:
            waiter = Waiter(priority, next(self._numbers), monotonic())
            self._waiting.append(waiter)
            if replaces is not None:
                self._newest[replaces] = waiter.number
            self._call_next()
            while self._current is not waiter:
                if replaces is not None and self._newest.get(replaces) != waiter.number:
                    self._waiting.remove(waiter)
                    raise Replaced
                self._changed.wait()
            if replaces is not None and self._newest.get(replaces) == waiter.number:
                del self._newest[replaces]
        try:
            yield
        finally:
            with self._changed:
                self._current = None
                self._call_next()
