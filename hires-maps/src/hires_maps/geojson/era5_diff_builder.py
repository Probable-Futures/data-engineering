"""Build the **ERA5 comparison maps**: our data minus what was observed.

    build_era5_v3_diff    v3 - ERA5, on the live 0.2° grid, one rung: how wrong is today's map?
    build_era5_v4_diff    v4 - ERA5, on the 0.1° grid, three rungs: is the new data closer?
                          (`model=Model.GFDL` judges the GFDL store instead: `era5gfdl`)

Positive (red) means we read higher than the observations, the same sign as `diff_builder`.
The comparison sits on the grid of the dataset being judged, with ERA5 looked up per cell
(`era5.parent_index`); 0.25° does not divide 0.2° or 0.1°, so ERA5 blocks come out unevenly sized.

Both sides are absolute: v3's baked-in change is undone with `from_change`, v4's stores are absolute
already, and ERA5 always is. ERA5 stops at 64.25°S, so `era5v4` has no Antarctica; v3 stops
further north, so `era5v3` loses almost nothing. Results are in docs/decisions-and-status.md.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from .. import era5, formatting, livemaps
from ..aggregation import upsample
from ..config import ERA5_WARMING_LEVELS, V3_STEP_DEG
from ..indicators import Indicator, require
from ..mapping import PlanEntry, property_plan
from ..models import Model
from .diff_builder import DIFF_DECIMALS
from .output import MODEL_VARIANTS, Variant, write_features
from .stages import Coverage, Grid, from_change, load, subtract


def _era5_on(
    slug: str, plan: list[PlanEntry], lat: np.ndarray, lon: np.ndarray
) -> Callable[[str], np.ndarray]:
    """ERA5, looked up onto the target grid's cells, one property at a time."""
    data = era5.load(slug, plan)
    print(f"  {data.report.summary()}")
    rows = era5.parent_index(lat, axis="lat")
    cols = era5.parent_index(lon, axis="lon")
    return lambda name: upsample(data.arrays[name], rows, cols)


def _write(
    grid: Grid, ind: Indicator, variant: Variant, out_path: str | Path | None, limit: int | None
) -> tuple[Path, int]:
    fmt = formatting.formatter(ind.unit, decimals=DIFF_DECIMALS)
    return write_features(grid, ind, variant, fmt, out_path=out_path, limit=limit)


def build_era5_v3_diff(
    slug: str,
    out_path: str | Path | None = None,
    *,
    limit: int | None = None,
) -> tuple[Path, int, Coverage]:
    """Write one indicator's `v3 - ERA5` map. Returns (path, feature_count, coverage)."""
    ind = require(slug)
    plan = property_plan(ind, ERA5_WARMING_LEVELS)
    arrays = livemaps.load_complete(ind.live_id, [name for name, _, _ in plan])
    if ind.is_change:
        from_change(arrays, levels=ERA5_WARMING_LEVELS)

    lat, lon = livemaps.grid_axes()
    grid = Grid(arrays, lat, lon, step=V3_STEP_DEG)
    coverage = subtract(grid, _era5_on(slug, plan, lat, lon))
    print(f"  {coverage.summary('v3', 'ERA5')}")

    path, n = _write(grid, ind, Variant.ERA5_V3, out_path, limit)
    return path, n, coverage


def build_era5_v4_diff(
    slug: str,
    out_path: str | Path | None = None,
    *,
    factor: int = 1,
    limit: int | None = None,
    model: Model = Model.MPI,
) -> tuple[Path, int, Coverage]:
    """Write one indicator's `v4 - ERA5` map. Returns (path, feature_count, coverage).

    `factor` selects the rung as in `builder.build`; the subtraction happens at native resolution.
    `model` picks the store and the variant: `era5v4` for MPI, `era5gfdl` for GFDL.
    """
    ind = require(slug)
    if ind.transform is not None:
        # Unreachable today: no transformed indicator has an ERA5 file. If one arrives, convert
        # both sides to the same unit first; comparing as-is would silently mix units.
        raise ValueError(f"'{slug}' has the '{ind.transform}' unit transform; ERA5 does not")

    # No `to_change`: the v4 stores are absolute, like ERA5.
    plan = property_plan(ind, ERA5_WARMING_LEVELS)
    grid = load(ind, plan, model)
    coverage = subtract(grid, _era5_on(slug, plan, grid.lat, grid.lon))
    print(f"  {coverage.summary(model.source_id, 'ERA5')}")

    variant = MODEL_VARIANTS[model].era5
    path, n = _write(grid.coarsened(factor), ind, variant, out_path, limit)
    return path, n, coverage
