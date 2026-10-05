"""Build a map `.geojsonld` from a warming-level Zarr store.

One feature per land cell, with the property names the live maps use (`data_baseline_mid`, ...),
so the existing recipes and styles need no changes. Values are read from the store's absolute
variable and put into the live map's unit and form: transform -> coarsen -> change.
"""

from __future__ import annotations

from pathlib import Path

from .. import formatting
from ..indicators import require
from ..mapping import property_plan
from .output import Variant, write_features
from .stages import apply_transform, load, to_change


def build(
    slug: str,
    out_path: str | Path | None = None,
    *,
    factor: int = 1,
    limit: int | None = None,
    absolute: bool = False,
) -> tuple[Path, int]:
    """Write one indicator's `.geojsonld`. Returns (path, feature_count).

    `factor` selects the rung: 1 = native 0.1°, 2 = 0.2° (p02), 8 = 0.8° (p08).

    `absolute` publishes a change indicator as an absolute map (the `abs` variant) by skipping
    `to_change`; the store is absolute already.
    """
    ind = require(slug)
    if absolute and not ind.is_change:
        raise ValueError(f"'{slug}' is already published as an absolute map")

    grid = load(ind, property_plan(ind))
    apply_transform(ind, grid.slices)
    grid = grid.coarsened(factor)
    if ind.is_change and not absolute:
        to_change(grid.slices)

    return write_features(
        grid,
        ind,
        Variant.ABS if absolute else Variant.HIRES,
        formatting.formatter(ind.unit),
        out_path=out_path,
        limit=limit,
    )
