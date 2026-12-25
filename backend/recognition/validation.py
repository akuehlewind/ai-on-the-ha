"""Conservative decimal assembly and temporal validation.

This module never repairs an uncertain digit or guesses a rollover. Model decoders
must establish unambiguous per-position readings before calling assembly.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Literal

Status = Literal["accepted", "rejected", "needs_review"]


@dataclass(frozen=True)
class Position:
    digit: int
    decimal_place: int
    ambiguous: bool = False


@dataclass(frozen=True)
class Candidate:
    value: Decimal | None
    captured_at: datetime
    capture_id: str
    quality_passed: bool
    freshness_verified: bool
    model_qualified: bool


@dataclass(frozen=True)
class Baseline:
    value: Decimal
    captured_at: datetime
    capture_id: str


@dataclass(frozen=True)
class Policy:
    max_increase_per_hour: Decimal
    max_gap_seconds: int = 86400

    def __post_init__(self) -> None:
        require_value(self.max_increase_per_hour)
        if self.max_increase_per_hour <= 0 or self.max_gap_seconds <= 0:
            raise ValueError("Policy limits must be positive.")


@dataclass(frozen=True)
class Decision:
    status: Status
    reason: str
    accepted_value: Decimal | None = None


def require_value(value: Decimal) -> None:
    if not value.is_finite() or value < 0 or value >= Decimal("10000000000"):
        raise ValueError("Value must be finite, non-negative and below 10 billion.")
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -6:
        raise ValueError("At most six decimal places are supported.")


def require_timestamp(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamps must be timezone aware.")


def assemble(positions: list[Position]) -> Decimal:
    """Assemble complete, unambiguous consecutive decimal positions exactly."""
    if not positions or len(positions) > 16:
        raise ValueError("Between one and sixteen positions are required.")
    places = [p.decimal_place for p in positions]
    if len(set(places)) != len(places):
        raise ValueError("Decimal positions must be unique.")
    if min(places) < -6 or max(places) > 9:
        raise ValueError("Decimal position is outside the supported range.")
    if sorted(places) != list(range(min(places), max(places) + 1)):
        raise ValueError("Missing decimal positions must not be interpreted as zero.")
    with localcontext() as context:
        context.prec = 40
        result = Decimal(0)
        for position in positions:
            if type(position.digit) is not int or not 0 <= position.digit <= 9:
                raise ValueError("Each position must contain one integer digit.")
            if position.ambiguous:
                raise ValueError("Ambiguous transitions cannot be assembled.")
            result += Decimal(position.digit).scaleb(position.decimal_place)
        return result


def validate(candidate: Candidate, baseline: Baseline | None, policy: Policy) -> Decision:
    """Return a decision without mutating state or performing external effects."""
    require_timestamp(candidate.captured_at)
    if candidate.value is not None:
        require_value(candidate.value)
    if not candidate.quality_passed or candidate.value is None:
        return Decision("rejected", "recognition_ambiguous")
    if not candidate.freshness_verified:
        return Decision("rejected", "freshness_unverified")
    if not candidate.model_qualified:
        return Decision("needs_review", "model_unqualified")
    if baseline is None:
        return Decision("needs_review", "baseline_required")
    require_value(baseline.value)
    require_timestamp(baseline.captured_at)
    if candidate.capture_id == baseline.capture_id:
        return Decision("rejected", "duplicate_capture")
    delta = candidate.captured_at - baseline.captured_at
    elapsed_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    if elapsed_us <= 0:
        return Decision("rejected", "out_of_order")
    if elapsed_us > policy.max_gap_seconds * 1_000_000:
        return Decision("needs_review", "gap_requires_confirmation")
    if candidate.value < baseline.value:
        return Decision("rejected", "counter_decreased")
    delta_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    if exceeds_rate(baseline.value, candidate.value, delta_us, policy.max_increase_per_hour):
        return Decision("rejected", "rate_exceeded")
    return Decision("accepted", "validated", candidate.value)


def exceeds_rate(previous: Decimal, current: Decimal, elapsed_us: int, limit: Decimal) -> bool:
    # Compare cross-products to avoid rounding a time-normalized limit.
    with localcontext() as context:
        context.prec = 60
        return (current - previous) * Decimal(3_600_000_000) > limit * elapsed_us
