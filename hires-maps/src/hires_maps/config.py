"""Paths and constants shared across the package.

The new data lives outside this repo; point at it with $PF_DOWNSCALED_DATA if it is not at
the default location.
"""

from __future__ import annotations

import os
from pathlib import Path

MTS_DIR_ENV = "PF_MTS_DIR"


def _find_mts_dir() -> Path:
    """Locate `data/mapbox/mts`, the folder the vector-tiles uploader reads.

    Walks up from this file (and from the working directory, for an installed wheel) to the parent
    holding `vector-tiles/`, which is tracked, unlike the gitignored `data/mapbox`. $PF_MTS_DIR
    skips the search. Never raises, since importing this must not touch disk; a failed search
    falls back to the working directory and the first write reports the path.
    """
    override = os.environ.get(MTS_DIR_ENV)
    if override:
        return Path(override)
    for start in (Path(__file__).resolve().parent, Path.cwd().resolve()):
        for parent in (start, *start.parents):
            if (parent / "vector-tiles").is_dir():
                return parent / "data" / "mapbox" / "mts"
    return Path.cwd() / "data" / "mapbox" / "mts"


# Where the GeoJSON build output goes — the same folder the vector-tiles uploader reads.
MTS_DIR = _find_mts_dir()

# The currently-live (v3) maps, exported from production as `{live_id}.geojsonld` on the 0.2° grid.
# In a subfolder so the uploader never picks them up as builds.
LIVE_MAPS_DIR = MTS_DIR / "old-geojson"

# Output folders for the comparison, ERA5 and GFDL builds. `vector-tiles` reads them by name
# (`subdir` in VARIANTS, hires.ts), so the names are a contract. Every GFDL family, comparisons
# included, goes to its own folder, so the second model's files are in one place.
DIFF_MAPS_DIR = MTS_DIR / "diff-geojson"
ERA5_MAPS_DIR = MTS_DIR / "era5-geojson"
GFDL_MAPS_DIR = MTS_DIR / "gfdl-geojson"

# Root of the downloaded downscaled data (contains warming_levels_aggregates/, climatologies/, ...)
DATA_ROOT = Path(
    os.environ.get("PF_DOWNSCALED_DATA", str(Path.home() / "work" / "pf-downscaled-data"))
)
WL_ROOT = DATA_ROOT / "warming_levels_aggregates"

# The ERA5 reanalysis files (netCDF, one per indicator: `era5_{slug}_wls.nc`), read by `era5.py`.
ERA5_DIR = DATA_ROOT / "era5"

# ERA5's grid step, and its only two warming levels: the observed record reaches ~1.2 °C.
ERA5_STEP_DEG = 0.25
ERA5_WARMING_LEVELS: tuple[float, ...] = (0.5, 1.0)

# The currently-live (v3) grid's cell size, for builds whose output is the v3 grid.
V3_STEP_DEG = 0.2

# The store filename inside each indicator folder is "<slug>_<model source id>_<STORE_SUFFIX>",
# one store per model (`models.Model`), as the bucket lays them out.
STORE_SUFFIX = "ww-isimip_ssp585_wls.zarr"

# The six warming levels every store carries (0.5 is the 1971-2000 baseline).
WARMING_LEVELS: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)

# The six statistics stored along the `stat` axis.
STATS: tuple[str, ...] = ("min", "p5", "p50", "p95", "max", "mean")

# Warming level -> the property-name prefix the live-map GeoJSON/styles use.
# (Same mapping the current database views apply: 0.5->baseline, 1.0->1c, ...)
WL_PREFIX: dict[float, str] = {
    0.5: "baseline",
    1.0: "1c",
    1.5: "1_5c",
    2.0: "2c",
    2.5: "2_5c",
    3.0: "3c",
}

# Global 0.1-degree grid; each cell is a square +/- half a step around its centre point.
GRID_STEP_DEG = 0.1
