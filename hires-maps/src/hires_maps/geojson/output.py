"""Serialisation and naming: a `Grid` -> `.geojsonld` on disk, at the path the uploader reads."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from ..config import DIFF_MAPS_DIR, ERA5_MAPS_DIR, GFDL_MAPS_DIR, MTS_DIR
from ..geometry import cell_ring
from ..indicators import Indicator
from ..models import Model
from .stages import Grid, land_mask

PROGRESS_EVERY = 250_000


class Variant(StrEnum):
    """Which map family a build belongs to. The value is the id infix in every filename, and must
    match `PyramidVariant` in vector-tiles/hires.ts."""

    HIRES = "hires"  # v4 itself
    DIFF = "diff"  # v4 - v3
    ERA5 = "era5"  # ERA5 itself
    ERA5_V3 = "era5v3"  # v3 - ERA5
    ERA5_V4 = "era5v4"  # v4 - ERA5
    ABS = "abs"  # a v4 change map, published absolute
    V3ABS = "v3abs"  # a v3 change map, published absolute
    GFDL = "gfdl"  # v4 from the GFDL model (`hires` is MPI)
    GFDL_ABS = "gfdlabs"  # a GFDL change map, published absolute
    ERA5_GFDL = "era5gfdl"  # GFDL - ERA5
    GFDL_MPI = "gfdlmpi"  # GFDL - MPI
    GFDL_V3 = "gfdlv3"  # GFDL - v3


@dataclass(frozen=True)
class ModelVariants:
    """The variants one model's v4 builds publish as."""

    own: Variant  # the model itself
    absolute: Variant  # a change map republished absolute
    era5: Variant  # the model minus ERA5
    v3: Variant  # the model minus the live v3 map


# MPI keeps the original names: v4 was built from it before there was a second model.
MODEL_VARIANTS: dict[Model, ModelVariants] = {
    Model.MPI: ModelVariants(
        own=Variant.HIRES, absolute=Variant.ABS, era5=Variant.ERA5_V4, v3=Variant.DIFF
    ),
    Model.GFDL: ModelVariants(
        own=Variant.GFDL, absolute=Variant.GFDL_ABS, era5=Variant.ERA5_GFDL, v3=Variant.GFDL_V3
    ),
}

# Variants written to their own folder rather than MTS_DIR. Must match `subdir` in VARIANTS
# (vector-tiles/hires.ts).
_VARIANT_DIRS = {
    Variant.DIFF: DIFF_MAPS_DIR,
    Variant.ERA5: ERA5_MAPS_DIR,
    Variant.ERA5_V3: ERA5_MAPS_DIR,
    Variant.ERA5_V4: ERA5_MAPS_DIR,
    Variant.GFDL: GFDL_MAPS_DIR,
    Variant.GFDL_ABS: GFDL_MAPS_DIR,
    Variant.ERA5_GFDL: GFDL_MAPS_DIR,
    Variant.GFDL_MPI: GFDL_MAPS_DIR,
    Variant.GFDL_V3: GFDL_MAPS_DIR,
}


def rung_suffix(grid: Grid) -> str:
    """Bare on the native grid; otherwise `-pNN`, the rung's cell size in tenths of a degree."""
    return "" if grid.factor == 1 else f"-p{round(grid.step * 10):02d}"


def output_path(ind: Indicator, variant: Variant, suffix: str = "") -> Path:
    """Where a build lands by default, e.g. `mts/diff-geojson/40105-diff-p02.geojsonld`."""
    directory = _VARIANT_DIRS.get(variant, MTS_DIR)
    return directory / f"{ind.live_id}-{variant}{suffix}.geojsonld"


def write_features(
    grid: Grid,
    ind: Indicator,
    variant: Variant,
    fmt: Callable[[float], float | int | None],
    *,
    out_path: str | Path | None = None,
    limit: int | None = None,
) -> tuple[Path, int]:
    """Write one Feature per `land_mask` cell as newline-delimited GeoJSON. Returns (path, count).

    Writes to `out_path`, or to `output_path` for this variant and rung. Properties keep
    `grid.slices` order (`mapping.property_plan` order), and non-finite values become `null`.
    """
    path = Path(out_path) if out_path else output_path(ind, variant, rung_suffix(grid))
    idx = np.argwhere(land_mask(grid))
    if limit is not None:
        idx = idx[:limit]

    half = grid.half
    lat, lon = grid.lat, grid.lon
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w") as f:
        for i, j in idx:
            props = {name: fmt(float(a[i, j])) for name, a in grid.slices.items()}
            feature = {
                "type": "Feature",
                "properties": props,
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [cell_ring(float(lon[j]), float(lat[i]), half=half)],
                },
            }
            f.write(json.dumps(feature, separators=(",", ":")))
            f.write("\n")
            n += 1
            if n % PROGRESS_EVERY == 0:
                print(f"  {n:,} features…")

    return path, n
