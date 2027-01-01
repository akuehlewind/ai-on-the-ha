"""Decide which number the wheels show while they turn to the next one.

The last wheel turns while the first dial goes from 9 to 0. It often shows the next digit well
before the dial reaches zero, so for a while its digit does not belong to the dials yet. The
previous value can only confirm the result. When both disagree, the next photo has to decide.
"""

from decimal import Decimal
from itertools import product

from .turning import Turn


def settle_wheels(
    wheels: dict[int, int | Turn], dials: dict[int, int], previous: Decimal | None
) -> dict[int, int] | None:
    """Return the digits of the wheels that belong to the dials, or nothing if that is unclear.

    Both arguments map decimal places to digits. `previous` is the last valid value.
    """
    clear = {place: digit for place, digit in wheels.items() if isinstance(digit, int)}
    turning = len(clear) < len(wheels)
    lowest = min(wheels)
    last = wheels[lowest]
    if not dials and isinstance(last, Turn) and len(wheels) > 2:
        # The last wheel never stops on a digit, so it shows its place just like a dial.
        upper = {place: digit for place, digit in wheels.items() if place != lowest}
        settled = settle_wheels(upper, {lowest: last.digit}, previous)
        return None if settled is None else {**settled, lowest: last.digit}
    if not dials:
        return None if turning else clear
    tenth, hundredth = dials.get(lowest - 1), dials.get(lowest - 2)
    if tenth != 9 and not (turning and tenth == 0):
        return None if turning else clear
    if turning and previous is None:
        return None
    # Wheels differ in when they start and stop. In between, a readable digit can be the old or
    # the next one.
    late = None if hundredth is None or 3 <= hundredth <= 7 else hundredth > 7
    if tenth == 0:
        late = True

    places = sorted(wheels)
    capacity = 10 ** len(places)
    unit = Decimal(1).scaleb(lowest)
    rest = sum((Decimal(digit).scaleb(place) for place, digit in dials.items()), Decimal(0))
    matching = []
    choices = [
        (w.digit,) if isinstance(w, Turn) else (w, (w - 1) % 10)
        for w in (wheels[place] for place in places)
    ]
    for digits in product(*choices):
        number = sum(digit * 10**i for i, digit in enumerate(digits))
        following = (number + 1) % capacity
        if all(_shows(wheels[p], number, following, i) for i, p in enumerate(places)):
            matching.append((number, following))

    def finished(pair: tuple[int, int]) -> int:
        return pair[1] if tenth == 0 else pair[0]

    def value(pair: tuple[int, int]) -> Decimal:
        return finished(pair) * unit + rest

    possible = [pair for pair in matching if previous is None or value(pair) >= previous]
    if not possible and not turning:
        # Nothing fits. Keep the reading, so that the reason can be reported.
        return clear
    nearest = min(possible, key=value, default=None)
    if previous is not None and nearest and value(nearest) < previous + unit / 2:
        # The meter simply goes on counting, and every wheel fits to that.
        fitting = [nearest]
    else:
        # After a larger step, only wheels that have clearly stopped or not started yet count.
        fitting = [
            pair
            for pair in possible
            if late is not None
            and not turning
            and all(wheels[p] == pair[late] // 10**i % 10 for i, p in enumerate(places))
            and (previous is None or pair == nearest)
        ]
    if len(fitting) != 1:
        return None
    number = finished(fitting[0])
    return {place: number // 10**i % 10 for i, place in enumerate(places)}


def _shows(wheel: int | Turn, number: int, following: int, index: int) -> bool:
    step: int = 10**index
    before, after = number // step % 10, following // step % 10
    if isinstance(wheel, Turn):
        return before == wheel.digit and after == (wheel.digit + 1) % 10
    return wheel in (before, after)
