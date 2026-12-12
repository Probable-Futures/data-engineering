"""Build the **GFDL − MPI comparison map**: do the two climate models agree?

Both halves are v4 stores, downscaled the same way onto the same 0.1° grid and land mask, so the
subtraction is cell for cell, with no parent lookup. Positive (red) means GFDL reads higher, the
same first-named-is-higher sign as every other comparison.

Both are compared in their published form, as in `diff_builder`: transform, then for a change map
the change from baseline with the absolute baseline kept (`zero_baseline=False`). The baseline slot
therefore compares the two models' present-day climates and every other slot their projected
changes, which is where they disagree most (precipitation can change in opposite directions).
Subtract at native resolution, then coarsen.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .. import formatting
from ..indicators import Indicator, require
from ..mapping import PlanEntry, property_plan
from ..models import Model
from .diff_builder import DIFF_DECIMALS
from .output import Variant, write_features
from .stages import Coverage, Grid, apply_transform, load, subtract, to_change

SUBJECT = Model.GFDL
REFERENCE = Model.MPI


def _published(ind: Indicator, plan: list[PlanEntry], model: Model) -> Grid:
    """`model`'s store in the form the map publishes, with the absolute baseline kept."""
    grid = load(ind, plan, model)
    apply_transform(ind, grid.slices)
    if ind.is_change:
        to_change(grid.slices, zero_baseline=False)
    return grid


def build_gfdl_diff(
    slug: str,
    out_path: str | Path | None = None,
    *,
    factor: int = 1,
    limit: int | None = None,
) -> tuple[Path, int, Coverage]:
    """Write one indicator's `GFDL - MPI` map. Returns (path, feature_count, coverage).

    `factor` selects the rung as in `builder.build`. Raises `FileNotFoundError` when either store
    is missing, and `ValueError` when the two are not on the same grid.
    """
    ind = require(slug)
    plan = property_plan(ind)
    grid = _published(ind, plan, SUBJECT)
    reference = _published(ind, plan, REFERENCE)
    if not (np.array_equal(grid.lat, reference.lat) and np.array_equal(grid.lon, reference.lon)):
        raise ValueError(f"the {SUBJECT.source_id} and {REFERENCE.source_id} grids differ")

    coverage = subtract(grid, reference.slices.__getitem__)
    print(f"  {coverage.summary(SUBJECT.source_id, REFERENCE.source_id)}")
    reference.slices.clear()  # free the reference arrays before writing

    path, n = write_features(
        grid.coarsened(factor),
        ind,
        Variant.GFDL_MPI,
        formatting.formatter(ind.unit, decimals=DIFF_DECIMALS),
        out_path=out_path,
        limit=limit,
    )
    return path, n, coverage
