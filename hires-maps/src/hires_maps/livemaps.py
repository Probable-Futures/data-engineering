"""Read the **currently-live** maps — the 0.2° `.geojsonld` exports under `LIVE_MAPS_DIR`.

The "old" half of the comparison maps. Reading the published GeoJSON rather than the source
netCDFs means a comparison is against exactly what users see.

The live grid and the 0.1° grid are **centre-aligned** (every live centre is a new centre), so
mapping between them is integer arithmetic in tenths of a degree: no interpolation. They are not
nested, so a new cell at an odd index sits on a live boundary; `parent_index` breaks that tie
consistently (south, east). `-99999` (error) and `-88888` (barren land) are read as no-data.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import LIVE_MAPS_DIR

SHAPE = (899, 1799)  # the live grid's cell counts, (lat, lon)

# Anything at or below this is a sentinel (-88888 barren land, -99999 error), not a value.
NO_DATA_MAX = -88888.0


@dataclass
class LoadReport:
    """What `load` saw — worth printing, since a silent mismatch here would skew every diff."""

    features: int  # lines read
    off_grid: int  # polygon centres that did not land on the live grid
    sentinels: int  # values dropped as -88888 / -99999
    filled: dict[str, int]  # cells populated, per property
    missing_properties: list[str]  # properties this export does not carry at all

    def summary(self) -> str:
        mid = self.filled.get("data_baseline_mid", 0)
        parts = [f"{self.features:,} live features, {mid:,} cells with a baseline mid value"]
        if self.off_grid:
            parts.append(f"{self.off_grid:,} off-grid (skipped)")
        if self.sentinels:
            parts.append(f"{self.sentinels:,} sentinel values (read as no-data)")
        if self.missing_properties:
            parts.append(f"absent from this export: {', '.join(self.missing_properties)}")
        return " | ".join(parts)


def live_path(live_id: str) -> Path:
    """Filesystem path to one live map's export, e.g. `.../old-geojson/40105.geojsonld`."""
    return LIVE_MAPS_DIR / f"{live_id}.geojsonld"


def available() -> list[str]:
    """Live map ids that have an export on disk."""
    if not LIVE_MAPS_DIR.exists():
        return []
    return sorted(p.stem for p in LIVE_MAPS_DIR.glob("*.geojsonld"))


# Index arithmetic is in integer tenths of a degree: in floating point a coordinate exactly on a
# cell boundary falls to whichever side the rounding error lands ((89.8 - 89.7) / 0.2 < 0.5).
_TENTHS_LAT0 = 898  # the northernmost live cell centre, 89.8°
_TENTHS_LON0 = -1798  # the westernmost live cell centre, -179.8°
_TENTHS_STEP = 2  # the live cell size, 0.2°


def _tenths(coords: np.ndarray | float) -> np.ndarray:
    """Coordinates as exact integer tenths of a degree."""
    return np.rint(np.asarray(coords, dtype=float) * 10.0).astype(np.int64)


def grid_axes() -> tuple[np.ndarray, np.ndarray]:
    """The live 0.2° grid's (lat, lon) centres — lat north-to-south, lon west-to-east."""
    lat = (_TENTHS_LAT0 - np.arange(SHAPE[0]) * _TENTHS_STEP) / 10.0
    lon = (_TENTHS_LON0 + np.arange(SHAPE[1]) * _TENTHS_STEP) / 10.0
    return lat, lon


def _offsets(coords: np.ndarray | float, axis: str) -> tuple[np.ndarray, int]:
    """(distance from the grid origin in tenths, number of cells along that axis)."""
    if axis == "lat":
        return _TENTHS_LAT0 - _tenths(coords), SHAPE[0]  # latitude runs north -> south
    if axis == "lon":
        return _tenths(coords) - _TENTHS_LON0, SHAPE[1]
    raise ValueError(f"axis must be 'lat' or 'lon', got {axis!r}")


def cell_index(lat: float, lon: float) -> tuple[int, int]:
    """(row, col) of the live cell centred at (lat, lon), or -1 for an axis that is off the grid.

    Checked rather than assumed, because a silent half-cell offset would corrupt every comparison.
    """
    out = []
    for coord, axis in ((lat, "lat"), (lon, "lon")):
        delta, count = _offsets(coord, axis)
        index = int(delta) // _TENTHS_STEP
        on_grid = int(delta) % _TENTHS_STEP == 0
        out.append(index if on_grid and 0 <= index < count else -1)
    return out[0], out[1]


def parent_index(coords: np.ndarray, *, axis: str) -> np.ndarray:
    """For each new-grid coordinate, the index of the live cell covering it (-1 if none).

    Ties break upwards (south, east): `(delta + 1) // 2` is round-half-up. A coordinate more than
    half a live cell outside the grid gets -1, so the poles are null rather than extrapolated.
    """
    delta, count = _offsets(coords, axis)
    idx = (delta + 1) // _TENTHS_STEP
    return np.where((idx >= 0) & (idx < count), idx, -1)


def load(live_id: str, names: Sequence[str]) -> tuple[dict[str, np.ndarray], LoadReport]:
    """Parse one live export into a (899, 1799) float32 array per property in `names`.

    Streamed line by line (the files are 250-320 MB). Cells the export does not mention stay NaN.
    """
    path = live_path(live_id)
    if not path.exists():
        raise FileNotFoundError(
            f"no live export for dataset {live_id} at {path}. "
            f"Available: {', '.join(available()) or '(none)'}"
        )

    arrays = {name: np.full(SHAPE, np.nan, dtype="float32") for name in names}
    filled = dict.fromkeys(names, 0)
    features = off_grid = sentinels = 0
    seen_properties: set[str] = set()

    with path.open() as fh:
        for line in fh:
            feature = json.loads(line)
            features += 1
            i, j = _centre_index(feature["geometry"]["coordinates"][0])
            if i < 0 or j < 0:
                off_grid += 1
                continue
            properties = feature["properties"]
            seen_properties.update(properties)
            for name in names:
                value = properties.get(name)
                if value is None:
                    continue
                if value <= NO_DATA_MAX:
                    sentinels += 1
                    continue
                arrays[name][i, j] = value
                filled[name] += 1

    report = LoadReport(
        features=features,
        off_grid=off_grid,
        sentinels=sentinels,
        filled=filled,
        missing_properties=[n for n in names if n not in seen_properties],
    )
    return arrays, report


def load_complete(live_id: str, names: Sequence[str]) -> dict[str, np.ndarray]:
    """`load`, printing its report, for builds that need every property in `names`."""
    arrays, report = load(live_id, names)
    print(f"  {report.summary()}")
    if report.missing_properties:
        raise ValueError(f"{live_id}: the live export is missing {report.missing_properties}")
    return arrays


def _centre_index(ring: Iterable[Sequence[float]]) -> tuple[int, int]:
    """Live cell (row, col) for a polygon ring, via its bounding-box centre."""
    lons = [point[0] for point in ring]
    lats = [point[1] for point in ring]
    lon = (min(lons) + max(lons)) / 2.0
    lat = (min(lats) + max(lats)) / 2.0
    return cell_index(lat, lon)
