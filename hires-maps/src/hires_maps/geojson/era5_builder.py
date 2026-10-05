"""Build a **standalone ERA5 map**: ERA5's own values, on ERA5's own 0.25° grid.

Built and checked before the comparisons, because reader bugs (a mis-rolled longitude axis, a
missed Kelvin conversion) are obvious on a standalone map and invisible inside a difference.

ERA5 is published absolute for every indicator, including the change maps: a change between two
windows of one observed record is weather variability as much as climate. So for the change
indicators the ERA5 map needs absolute stops (`absoluteMap` in configs.ts). Values are truncated
like the live maps, so popups compare directly. Cells are emitted wherever ERA5 has a value, which
is not a land mask: it includes open Pacific.
"""

from __future__ import annotations

from pathlib import Path

from .. import era5, formatting
from ..config import ERA5_STEP_DEG, ERA5_WARMING_LEVELS
from ..indicators import require
from ..mapping import property_plan
from .output import Variant, write_features
from .stages import Grid


def build_era5_map(
    slug: str,
    out_path: str | Path | None = None,
    *,
    limit: int | None = None,
) -> tuple[Path, int]:
    """Write one indicator's ERA5 map as `.geojsonld`. Returns (path, feature_count)."""
    ind = require(slug)
    data = era5.load(slug, property_plan(ind, ERA5_WARMING_LEVELS))
    print(f"  {data.report.summary()}")
    return write_features(
        Grid(data.arrays, data.lat, data.lon, step=ERA5_STEP_DEG),
        ind,
        Variant.ERA5,
        formatting.formatter(ind.unit),
        out_path=out_path,
        limit=limit,
    )
