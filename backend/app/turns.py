"""Let photo analyses run one after the other.

Reading a photo consists of very many short calculations. Several of them at the same time slow each
other down so much that all together take many times longer than one after the other.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from enum import IntEnum
from itertools import count


class Priority(IntEnum):
    """Who goes first when several analyses wait."""

    PHOTO = 0
    PREVIEW = 1
    BACKGROUND = 2


class Replaced(Exception):
    """A newer request made this one pointless before it started."""


class Turns:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._busy = False
        self._numbers = count()
        self._waiting: list[tuple[Priority, int]] = []
        self._newest: dict[str, int] = {}

    @contextmanager
    def take(self, priority: Priority, replaces: str | None = None) -> Iterator[None]:
        """Wait for a turn. A newer one with the same name replaces this one while it waits.

        Turns must not be nested, and nothing that holds a turn may wait for the database.
        """
        with self._changed:
            number = next(self._numbers)
            entry = (priority, number)
            self._waiting.append(entry)
            if replaces is not None:
                self._newest[replaces] = number
                self._changed.notify_all()
            try:
                while self._busy or min(self._waiting) != entry:
                    self._changed.wait()
                    if replaces is not None and self._newest.get(replaces) != number:
                        raise Replaced
                self._busy = True
            finally:
                self._waiting.remove(entry)
                if replaces is not None and self._newest.get(replaces) == number:
                    del self._newest[replaces]
                self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                self._busy = False
                self._changed.notify_all()
