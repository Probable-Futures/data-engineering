"""Read the **ERA5 reanalysis** files — observations fed through a weather model to fill the
gaps, and so the one dataset here that can say whether our numbers are *right*.

The files differ from the Zarr stores in ways that are all handled here, not in the builders:
netCDF; a 0.25° grid on a 0-360 longitude axis (rolled to -180…180 on load); two warming levels
only (the observed record reaches ~1.2 °C); two statistic-naming schemes (`_STAT_VARS`); and most
temperature files in Kelvin (`KELVIN_SLUGS`).

The lookup onto our grids is exact. In units of 0.025°, ERA5 centres are multiples of 10 and its
cell boundaries are `10k ± 5`, while v4 centres are multiples of 4 and v3 centres `3592 + 8k`:
always even, so no target centre ever lands on an ERA5 boundary and there are no ties to break.

ERA5's finite mask is not a land mask (it covers ~57% of the globe, including open Pacific), and it
stops at 64.25°S, so it has no Antarctica.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import xarray as xr

from .config import ERA5_DIR, ERA5_STEP_DEG
from .mapping import PlanEntry

SHAPE = (721, 1440)  # ERA5's grid, (lat, lon)

KELVIN_OFFSET = 273.15

# Files in Kelvin. `ten-hottest-wbmax-days` is a temperature but already ships in °C, so do not
# replace this list with a rule about the slug.
KELVIN_SLUGS = frozenset(
    {
        "average-temperature",
        "average-daytime-temperature",
        "average-nighttime-temperature",
        "average-winter-temperature",
        "ten-hottest-days",
        "ten-hottest-nights",
    }
)

# Indicator-registry slug -> ERA5 file slug, where they differ.
_FILE_SLUG_BY_INDICATOR = {
    "days-above-26c-wbmax": "days-above-26c-wb",
    "days-above-28c-wbmax": "days-above-28c-wb",
    "days-above-30c-wbmax": "days-above-30c-wb",
    "days-above-32c-wbmax": "days-above-32c-wb",
    "ten-hottest-wbmax-days": "ten-hottest-wb-days",
}

# `stat` name -> ERA5 variable name, one dict per naming scheme: the heat files use `perc05`, the
# water files `perc_5`. The scheme is detected per file.
_STAT_VARS: tuple[dict[str, str], ...] = (
    {"p5": "perc05", "p50": "perc50", "p95": "perc95", "mean": "mean"},
    {"p5": "perc_5", "p50": "perc_50", "p95": "perc_95", "mean": "mean"},
)


@dataclass
class LoadReport:
    """What `load` saw, printed so a unit or coverage change cannot pass silently."""

    slug: str
    scheme: int  # which `_STAT_VARS` entry matched
    kelvin: bool  # whether the Kelvin -> °C conversion was applied
    finite: dict[str, int] = field(default_factory=dict)  # cells with a value, per property

    def summary(self) -> str:
        cells = SHAPE[0] * SHAPE[1]
        any_finite = max(self.finite.values(), default=0)
        parts = [
            f"{self.slug}: {any_finite:,}/{cells:,} cells with a value "
            f"({100 * any_finite / cells:.1f}%)",
            f"stat scheme {self.scheme}",
        ]
        parts.append("Kelvin -> °C applied" if self.kelvin else "already in map units")
        return " | ".join(parts)


@dataclass
class Era5Data:
    """One property array per plan entry, plus the axes they sit on (longitude already rolled)."""

    arrays: dict[str, np.ndarray]
    lat: np.ndarray
    lon: np.ndarray
    report: LoadReport


def file_slug(slug: str) -> str:
    """The ERA5 filename slug for an indicator slug (they differ for the five wet-bulb maps)."""
    return _FILE_SLUG_BY_INDICATOR.get(slug, slug)


def era5_path(slug: str) -> Path:
    """Filesystem path to one indicator's ERA5 file."""
    return ERA5_DIR / f"era5_{file_slug(slug)}_wls.nc"


def available() -> list[str]:
    """Indicator slugs that have an ERA5 file on disk, in registry spelling."""
    if not ERA5_DIR.exists():
        return []
    by_file = {v: k for k, v in _FILE_SLUG_BY_INDICATOR.items()}
    out = []
    for path in ERA5_DIR.glob("era5_*_wls.nc"):
        stem = path.name[len("era5_") : -len("_wls.nc")]
        out.append(by_file.get(stem, stem))
    return sorted(out)


# Grid arithmetic, in exact integer units of 0.025° (see the module docstring).
_UNIT_DEG = 0.025
_STEP_UNITS = round(ERA5_STEP_DEG / _UNIT_DEG)  # 10
_HALF_UNITS = _STEP_UNITS // 2  # 5
_LAT0_UNITS = 3600  # ERA5's northernmost centre, +90.0°
_LON_SPAN_UNITS = 14400  # a full 360° turn
_LON0_UNITS = -7200  # the westernmost centre after the roll, -180.0°


def _units(coords: np.ndarray | float) -> np.ndarray:
    """Coordinates as exact integer 0.025° units."""
    return np.rint(np.asarray(coords, dtype=float) / _UNIT_DEG).astype(np.int64)


def roll_longitude(lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """ERA5's 0–360 longitude axis as -180…180, ascending.

    Returns `(lon, order)`: the rolled axis and the column permutation to apply to the data.
    """
    wrapped = (_units(lon) + 7200) % _LON_SPAN_UNITS - 7200
    order = np.argsort(wrapped, kind="stable")
    return wrapped[order] * _UNIT_DEG, order


def parent_index(coords: np.ndarray, *, axis: str) -> np.ndarray:
    """For each target coordinate, the index of the ERA5 cell covering it.

    Latitude returns -1 more than half a cell outside the grid, as `livemaps.parent_index` does.
    Longitude is periodic and wraps instead.
    """
    if axis == "lat":
        delta = _LAT0_UNITS - _units(coords)  # latitude runs north -> south
        idx = (delta + _HALF_UNITS) // _STEP_UNITS
        return np.where((idx >= 0) & (idx < SHAPE[0]), idx, -1)
    if axis == "lon":
        delta = (_units(coords) - _LON0_UNITS) % _LON_SPAN_UNITS
        return ((delta + _HALF_UNITS) // _STEP_UNITS) % SHAPE[1]
    raise ValueError(f"axis must be 'lat' or 'lon', got {axis!r}")


def _detect_scheme(ds: xr.Dataset, slug: str) -> int:
    """Which `_STAT_VARS` entry this file uses. Raises rather than guessing."""
    present = set(ds.data_vars)
    for i, table in enumerate(_STAT_VARS):
        if set(table.values()) <= present:
            return i
    raise ValueError(
        f"{slug}: ERA5 file has variables {sorted(present)}, which match neither known naming "
        f"scheme ({sorted(_STAT_VARS[0].values())} or {sorted(_STAT_VARS[1].values())})"
    )


def load(slug: str, plan: Sequence[PlanEntry]) -> Era5Data:
    """Load one array per planned property, in map units, on a -180…180 longitude axis.

    Build `plan` with `config.ERA5_WARMING_LEVELS`; any other level is an error.
    """
    path = era5_path(slug)
    if not path.exists():
        raise FileNotFoundError(
            f"no ERA5 file for '{slug}' at {path}. Available: {', '.join(available()) or '(none)'}"
        )

    kelvin = slug in KELVIN_SLUGS
    arrays: dict[str, np.ndarray] = {}
    finite: dict[str, int] = {}
    with xr.open_dataset(path) as ds:
        scheme = _detect_scheme(ds, slug)
        stat_vars = _STAT_VARS[scheme]
        levels = {float(w) for w in ds["wl"].values}
        lon, order = roll_longitude(ds["longitude"].values)
        lat = np.asarray(ds["latitude"].values, dtype=float)

        for name, wl, stat in plan:
            if wl not in levels:
                raise ValueError(
                    f"{slug}: ERA5 has no warming level {wl} (it carries {sorted(levels)}). "
                    f"Build the plan with config.ERA5_WARMING_LEVELS."
                )
            a = ds[stat_vars[stat]].sel(wl=wl).values.astype("float32")[:, order]
            if kelvin:
                a = a - np.float32(KELVIN_OFFSET)
            arrays[name] = a
            finite[name] = int(np.isfinite(a).sum())

    report = LoadReport(slug=slug, scheme=scheme, kelvin=kelvin, finite=finite)
    return Era5Data(arrays=arrays, lat=lat, lon=lon, report=report)
