from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext

import pytest

from backend.recognition.validation import (
    Baseline,
    Candidate,
    Policy,
    Position,
    assemble,
    validate,
)

T0 = datetime(2026, 12, 12, tzinfo=UTC)
BASELINE = Baseline(Decimal("99.999"), T0, "old")
CANDIDATE = Candidate(Decimal("100.000"), T0 + timedelta(seconds=60), "new", True, True, True)
POLICY = Policy(Decimal("0.06"))


def test_exact_assembly_ignores_callers_decimal_context():
    with localcontext() as ctx:
        ctx.prec = 3
        assert assemble(
            [
                Position(1, 2),
                Position(0, 1),
                Position(0, 0),
                Position(0, -1),
                Position(1, -2),
            ]
        ) == Decimal("100.01")


@pytest.mark.parametrize(
    "positions",
    [
        [],
        [Position(10, 0)],
        [Position(True, 0)],
        [Position(1, 0), Position(2, 0)],
        [Position(1, 2), Position(2, 0)],
        [Position(1, -7)],
        [Position(1, 0, True)],
    ],
)
def test_assembly_fails_closed(positions):
    with pytest.raises(ValueError):
        assemble(positions)


def test_carry_and_rate_boundary_are_exact():
    assert validate(CANDIDATE, BASELINE, POLICY).accepted_value == Decimal("100.000")
    too_fast = replace(CANDIDATE, value=Decimal("100.000001"))
    assert validate(too_fast, BASELINE, POLICY).reason == "rate_exceeded"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"value": None}, "recognition_ambiguous"),
        ({"quality_passed": False}, "recognition_ambiguous"),
        ({"freshness_verified": False}, "freshness_unverified"),
        ({"model_qualified": False}, "model_unqualified"),
        ({"capture_id": "old"}, "duplicate_capture"),
        ({"captured_at": T0}, "out_of_order"),
        ({"captured_at": T0 - timedelta(seconds=1)}, "out_of_order"),
        ({"captured_at": T0 + timedelta(days=2)}, "gap_requires_confirmation"),
        ({"value": Decimal("0")}, "counter_decreased"),
    ],
)
def test_rejection_does_not_return_an_accepted_value(changes, reason):
    result = validate(replace(CANDIDATE, **changes), BASELINE, POLICY)
    assert result.reason == reason
    assert result.accepted_value is None
    assert BASELINE.value == Decimal("99.999")


def test_manual_initial_baseline_required():
    assert validate(CANDIDATE, None, POLICY).reason == "baseline_required"


def test_stationary_counter_is_valid_with_new_capture():
    assert validate(replace(CANDIDATE, value=BASELINE.value), BASELINE, POLICY).status == "accepted"


def test_maximum_gap_includes_its_exact_boundary():
    last_allowed = T0 + timedelta(seconds=POLICY.max_gap_seconds)
    at_limit = replace(CANDIDATE, captured_at=last_allowed)
    assert validate(at_limit, BASELINE, POLICY).status == "accepted"
    beyond_limit = replace(at_limit, captured_at=last_allowed + timedelta(microseconds=1))
    assert validate(beyond_limit, BASELINE, POLICY).reason == "gap_requires_confirmation"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "10000000000", "0.0000001"])
def test_invalid_numeric_inputs_are_not_accepted(value):
    with pytest.raises(ValueError):
        validate(replace(CANDIDATE, value=Decimal(value)), BASELINE, POLICY)


def test_naive_timestamp_rejected():
    with pytest.raises(ValueError):
        validate(replace(CANDIDATE, captured_at=datetime(2026, 12, 12)), BASELINE, POLICY)
