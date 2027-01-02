"""Notice a camera that keeps slipping before the meter leaves its photo."""

from collections import deque
from datetime import datetime, timedelta

WINDOW = timedelta(days=1)
# Share of the longer side of the photo. Measured positions vary by far less.
NOTICEABLE = 0.01


class CameraMovement:
    """The space that was left between the meter and the edge of its photos in the last day.

    A camera that moved or turned a little does no harm as long as the whole meter is visible.
    """

    def __init__(self) -> None:
        self._rooms: dict[str, tuple[int, deque[tuple[datetime, float]]]] = {}

    def add(self, meter_id: str, revision: int, at: datetime, room: float) -> None:
        """Note the room of a photo as a share of its longer side."""
        known = self._rooms.get(meter_id)
        if not known or known[0] != revision:
            # New reading areas start from the current position of the camera.
            known = self._rooms[meter_id] = revision, deque()
        rooms = known[1]
        rooms.append((at, room))
        while at - rooms[0][0] > WINDOW:
            rooms.popleft()

    def slipping(self, meter_id: str, revision: int) -> bool:
        """Whether the meter came much closer to the edge, so that it may soon be cut off."""
        known = self._rooms.get(meter_id)
        if not known or known[0] != revision or len(known[1]) < 3:
            return False
        rooms = [room for _, room in known[1]]
        most = max(rooms)
        # One photo alone could be misplaced.
        left = max(rooms[-2:])
        return left <= most / 2 and most - left > NOTICEABLE
