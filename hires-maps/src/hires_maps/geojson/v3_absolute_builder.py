"""Republish a **currently-live v3 change map as an absolute map**, on the live 0.2° grid.

ERA5 maps are absolute, so to sit v3 beside them the change indicators need an absolute form. The
live exports carry an absolute baseline next to changes at every other level, so
`absolute(wl) = baseline + change(wl)` (`stages.from_change`). One rung: 0.2° is what production
has always served as a single tileset.

40612 is not covered: its export carries no baseline values.
"""

from __future__ import annotations

from pathlib import Path

from .. import formatting, livemaps
from ..config import V3_STEP_DEG
from ..indicators import require
from ..mapping import property_plan
from .output import Variant, write_features
from .stages import Grid, from_change


def build_v3_absolute(
    slug: str,
    out_path: str | Path | None = None,
    *,
    limit: int | None = None,
) -> tuple[Path, int]:
    """Write one indicator's absolute v3 map. Returns (path, feature_count)."""
    ind = require(slug)
    if not ind.is_change:
        raise ValueError(f"'{slug}' is already published as an absolute map")

    names = [name for name, _, _ in property_plan(ind)]
    arrays = livemaps.load_complete(ind.live_id, names)
    from_change(arrays)

    lat, lon = livemaps.grid_axes()
    return write_features(
        Grid(arrays, lat, lon, step=V3_STEP_DEG),
        ind,
        Variant.V3ABS,
        formatting.formatter(ind.unit),
        out_path=out_path,
        limit=limit,
    )
