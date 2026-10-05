"""Tests that `formatter` matches the live importer's `stat_fmt` value for value.

`netcdfs/import/helpers.py` is not importable here (it pulls in boto3, sqlalchemy and the rest of
the importer), so `_live_stat_fmt` restates it. If the importer's rule changes, update it there.
"""

import math
import random

import numpy as np
import pytest
from numpy import format_float_positional

from hires_maps.formatting import formatter
from hires_maps.indicators import INDICATORS


def _live_stat_fmt(value, unit):
    """`stat_fmt` from netcdfs/import/helpers.py."""
    if unit == "z-score":
        return format_float_positional(value, precision=1)
    else:
        return int(value)


def _live_number(value, unit):
    """The live value as Postgres stores it: the z-score string is parsed into numeric(6,1)."""
    live = _live_stat_fmt(value, unit)
    return float(live) + 0.0 if unit == "z-score" else live


UNITS = ["°C", "days", "mm", "%"]


@pytest.mark.parametrize("unit", UNITS)
def test_non_z_score_units_truncate_toward_zero_like_the_live_helper(unit):
    fmt = formatter(unit)
    for value in [0.0, 0.4, 0.9, 1.7, 34.9, 35.0, -0.4, -0.9, -1.7, -34.9, 364.99]:
        assert fmt(value) == _live_number(value, unit), value
        assert isinstance(fmt(value), int), value
    assert (fmt(34.9), fmt(-34.9)) == (34, -34)  # truncated, not rounded


def test_z_score_keeps_one_decimal_like_the_live_helper():
    # round(v, 1) and format_float_positional(v, precision=1) agree; check it widely.
    fmt = formatter("z-score")
    rng = random.Random(1)
    fixed = [0.0, 0.04, 0.05, 0.15, 0.25, 1.04, 3.14159, -0.05, -1.25, -3.29]
    for value in fixed + [rng.uniform(-500.0, 500.0) for _ in range(300_000)]:
        assert fmt(value) == _live_number(value, "z-score"), value


@pytest.mark.parametrize("fmt", [formatter("z-score"), formatter("days", decimals=1)])
def test_fixed_decimals_never_return_negative_zero(fmt):
    # json.dumps would write "-0.0"; Postgres numeric has no signed zero.
    result = fmt(-0.01)
    assert result == 0.0
    assert math.copysign(1.0, result) == 1.0


def test_decimals_override_the_unit_rule():
    fmt = formatter("days", decimals=1)
    assert fmt(0.74) == 0.7
    assert fmt(-34.96) == -35.0
    assert isinstance(fmt(3.0), float)


@pytest.mark.parametrize("unit", [*UNITS, "z-score"])
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_non_finite_becomes_none(unit, value):
    assert formatter(unit)(float(value)) is None
    assert formatter(unit, decimals=1)(float(value)) is None


def test_every_registered_indicator_has_a_unit_the_formatter_handles():
    # A new unit would silently fall into the integer branch.
    assert {ind.unit for ind in INDICATORS.values()} <= {"°C", "days", "mm", "%", "z-score"}


def test_float32_values_go_through_unchanged():
    # The builder hands over float(np.float32(...)).
    assert formatter("%")(float(np.float32(31.0))) == 31
    assert formatter("z-score")(float(np.float32(-2.35))) == -2.3
