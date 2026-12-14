"""Build a **comparison map**: the new (v4) data minus the currently-live (v3) map.

`model` picks the v4 store: MPI, the default, gives `diff`; GFDL gives `gfdlv3`, the second model
against the live map. Both are downscaled onto the same 0.1° grid, so the comparison is identical.

One layer whose value is `new - live`, styled with a diverging ramp so a systematic bias shows,
which a swipe between two similar-looking maps cannot. This is the **detail diff** from
"Comparison maps: two different questions" in docs/hi-res-map-pipeline.md: every new 0.1° cell
minus the live 0.2° cell covering it, on the 0.1° grid.

Both halves are compared in their published form: the new side goes through the same transform
and change step as `builder.build`, but keeps its absolute baseline (`zero_baseline=False`)
because the live change maps do. Diffs keep `DIFF_DECIMALS` for every unit, since truncating them
would erase sub-integer disagreements.
"""

from __future__ import annotations

from pathlib import Path

from .. import formatting, livemaps
from ..aggregation import upsample
from ..indicators import require
from ..mapping import property_plan
from ..models import Model
from .output import MODEL_VARIANTS, write_features
from .stages import Coverage, apply_transform, load, subtract, to_change

DIFF_DECIMALS = 1


def build_diff(
    slug: str,
    out_path: str | Path | None = None,
    *,
    factor: int = 1,
    limit: int | None = None,
    model: Model = Model.MPI,
) -> tuple[Path, int, Coverage]:
    """Write one indicator's comparison `.geojsonld`. Returns (path, feature_count, coverage).

    `factor` selects the rung as in `builder.build`. The subtraction happens at native resolution;
    the block average ignores NaN, so a coarse cell is the mean of its comparable cells.
    """
    ind = require(slug)
    grid = load(ind, property_plan(ind), model)
    apply_transform(ind, grid.slices)
    if ind.is_change:
        to_change(grid.slices, zero_baseline=False)

    live = livemaps.load_complete(ind.live_id, list(grid.slices))
    rows = livemaps.parent_index(grid.lat, axis="lat")
    cols = livemaps.parent_index(grid.lon, axis="lon")
    coverage = subtract(grid, lambda name: upsample(live[name], rows, cols))
    print(f"  {coverage.summary(model.source_id, 'live')}")
    live.clear()  # free the live arrays before writing

    path, n = write_features(
        grid.coarsened(factor),
        ind,
        MODEL_VARIANTS[model].v3,
        formatting.formatter(ind.unit, decimals=DIFF_DECIMALS),
        out_path=out_path,
        limit=limit,
    )
    return path, n, coverage
