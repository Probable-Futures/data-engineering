"""Value precision — the last step before a value becomes a map property.

Mirrors `stat_fmt` in `netcdfs/import/helpers.py`, which every live value goes through: `z-score`
keeps one decimal, every other unit is truncated toward zero to an integer (34.9 °C publishes as
34). Matching it keeps new tiles in step with every live popup and CSV.
"""

from __future__ import annotations

from collections.abc import Callable
from math import isfinite

Z_SCORE_UNIT = "z-score"
Z_SCORE_DECIMALS = 1


def formatter(unit: str, *, decimals: int | None = None) -> Callable[[float], float | int | None]:
    """A per-value formatter for `unit`. Non-finite values become None.

    `decimals` keeps that many places for every unit instead. The comparison maps need it: a real
    +0.7 °C disagreement truncated to 0 would publish as agreement.
    """
    places = (
        decimals if decimals is not None else (Z_SCORE_DECIMALS if unit == Z_SCORE_UNIT else None)
    )
    if places is None:

        def fmt_int(value: float) -> int | None:
            return int(value) if isfinite(value) else None

        return fmt_int

    def fmt_fixed(value: float) -> float | None:
        # + 0.0 turns -0.0 into 0.0; Postgres `numeric` has no signed zero either.
        return round(value, places) + 0.0 if isfinite(value) else None

    return fmt_fixed
