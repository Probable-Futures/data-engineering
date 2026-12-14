"""Fakes for the three data sources (v4 store, live v3 export, ERA5 netCDF), and output helpers.

Each fake also redirects the module-level opener or path the code reads, so a test cannot fall
through to the real data on disk.

**The fakes are anchored at the north-west corner of the real global grids, and have to be.**
`livemaps` and `era5.parent_index` index from the true origins (89.8°N/-179.8° for v3, 90°N/-180°
for ERA5), so a fake placed anywhere else maps every cell off-grid, every comparison comes back
null, and the tests pass while asserting nothing. In units of 0.025°, `LAND` (89.8°N, -179.8°)
falls in ERA5 row (3600 - 3592 + 5) // 10 = 1 and column (-7192 + 7200 + 5) // 10 = 1, the one
populated fake ERA5 cell; `OURS_ONLY` (-179.6°) falls in column 0, which is empty. The ERA5 fake
is two columns wide and longitude wraps, so about half of any real-width grid finds a value:
`Coverage.theirs_only` is meaningless against it and is never asserted.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from hires_maps import era5, livemaps, stores
from hires_maps.config import ERA5_WARMING_LEVELS, WARMING_LEVELS
from hires_maps.geojson import build_diff, build_era5_v3_diff, build_era5_v4_diff, build_gfdl_diff
from hires_maps.indicators import Indicator, require
from hires_maps.mapping import property_plan
from hires_maps.models import Model

LAND = (89.8, -179.8)  # (lat, lon): a live 0.2° centre, inside the populated ERA5 cell
OURS_ONLY = (89.8, -179.6)  # also a live centre, but outside the populated ERA5 cell
ERA5_LAT = (90.0, 89.75)
ERA5_LON = (-180.0, -179.75)
HEAT_VARS = ("mean", "perc05", "perc50", "perc95")
WATER_VARS = ("mean", "perc_5", "perc_50", "perc_95")


def all_props(
    ind: Indicator, value: float, *, baseline: float | None = None, levels=WARMING_LEVELS
) -> dict[str, float]:
    """Every property `ind` plans at `levels` set to `value`, or to `baseline` at the 0.5 level."""
    return {
        name: baseline if baseline is not None and wl == 0.5 else value
        for name, wl, _ in property_plan(ind, levels)
    }


def read_features(path: str | Path) -> list[dict]:
    """The features of a `.geojsonld` file, in file order."""
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def ring_extent(feature: dict) -> tuple[float, float, float, float]:
    """(west, south, east, north) of a feature's polygon."""
    ring = feature["geometry"]["coordinates"][0]
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    return min(lons), min(lats), max(lons), max(lats)


@pytest.fixture
def fake_store(monkeypatch) -> Callable[..., xr.Dataset]:
    """Make `stores.open_store` return a tiny in-memory store; returns it for further edits.

    `values` is a number or `{warming_level: number}` written to every stat of the `land` cells
    (the rest is ocean), or a 2-D `(lat, lon)` array written to every level and stat.

    `model` makes the store that model's only; without one it answers for every model not given
    its own. Opening a model with neither raises `FileNotFoundError`, as a missing store does.
    """
    by_model: dict[Model | None, xr.Dataset] = {}

    def open_store(slug: str, model: Model = Model.MPI) -> xr.Dataset:
        ds = by_model.get(model, by_model.get(None))
        if ds is None:
            raise FileNotFoundError(f"no {model.source_id} store for {slug}")
        return ds

    monkeypatch.setattr(stores, "open_store", open_store)

    def make(
        slug: str,
        values,
        *,
        lat=(LAND[0],),
        lon=(LAND[1], OURS_ONLY[1]),
        land=((0, 0),),
        model: Model | None = None,
    ):
        plan = property_plan(require(slug))
        wls = sorted({wl for _, wl, _ in plan})
        stats = sorted({stat for _, _, stat in plan})
        shape = (len(lat), len(lon), len(wls), len(stats))
        if np.ndim(values) == 2:
            data = np.broadcast_to(np.asarray(values, "float32")[:, :, None, None], shape).copy()
        else:
            per_wl = values if isinstance(values, dict) else dict.fromkeys(wls, values)
            data = np.full(shape, np.nan, dtype="float32")
            for i, j in land:
                for k, wl in enumerate(wls):
                    data[i, j, k, :] = per_wl.get(wl, np.nan)
        ds = xr.Dataset(
            {stores.value_var(slug): (("lat", "lon", "wl", "stat"), data)},
            coords={"lat": list(lat), "lon": list(lon), "wl": wls, "stat": stats},
        )
        by_model[model] = ds
        return ds

    return make


@pytest.fixture
def live_export(tmp_path, monkeypatch) -> Callable[[str, Iterable], Path]:
    """Point `livemaps` at `tmp_path` (on request alone) and return a writer for live exports.

    Each cell is `(lat, lon, properties)`, written with the 0.2° ring the real exports carry, since
    `livemaps` recovers a cell's index from its polygon's centre.
    """
    monkeypatch.setattr(livemaps, "LIVE_MAPS_DIR", tmp_path)

    def write(live_id: str, cells: Iterable[tuple[float, float, dict]]) -> Path:
        path = tmp_path / f"{live_id}.geojsonld"
        with path.open("w") as fh:
            for lat, lon, props in cells:
                w, e, s, n = lon - 0.1, lon + 0.1, lat - 0.1, lat + 0.1
                ring = [[w, n], [w, s], [e, s], [e, n], [w, n]]
                geometry = {"type": "Polygon", "coordinates": [ring]}
                fh.write(json.dumps({"type": "Feature", "properties": props, "geometry": geometry}))
                fh.write("\n")
        return path

    return write


@pytest.fixture
def fake_era5(tmp_path, monkeypatch) -> Callable[..., Path]:
    """Write a small ERA5 netCDF for `slug` and point `era5` at it (`ERA5_DIR` and `SHAPE`).

    `values` is `{warming_level: number}` written at cell (1, 1) only, or anything broadcastable to
    `(lat, lon)`, written at both levels. `variables` names the stat variables, which all hold
    `values`; a `{name: offset}` dict shifts each one so the stats can be told apart.
    """

    def make(slug: str, values, *, variables=HEAT_VARS, lat=ERA5_LAT, lon=ERA5_LON) -> Path:
        offsets = variables if isinstance(variables, dict) else dict.fromkeys(variables, 0.0)
        shape = (len(lat), len(lon))
        layers = []
        for wl in ERA5_WARMING_LEVELS:
            if isinstance(values, dict):
                layer = np.full(shape, np.nan, dtype="float32")
                layer[1, 1] = values[wl]
            else:
                layer = np.broadcast_to(np.asarray(values, dtype="float32"), shape)
            layers.append(layer)
        base = np.stack(layers)
        ds = xr.Dataset(
            {name: (("wl", "latitude", "longitude"), base + off) for name, off in offsets.items()},
            coords={"wl": list(ERA5_WARMING_LEVELS), "latitude": list(lat), "longitude": list(lon)},
        )
        directory = tmp_path / "era5"
        directory.mkdir(exist_ok=True)
        path = directory / f"era5_{era5.file_slug(slug)}_wls.nc"
        ds.to_netcdf(path)
        monkeypatch.setattr(era5, "ERA5_DIR", directory)
        monkeypatch.setattr(era5, "SHAPE", shape)
        return path

    return make


def _build_gfdl_v3_diff(slug, out_path=None, **kwargs):
    return build_diff(slug, out_path, model=Model.GFDL, **kwargs)


COMPARISONS = {
    "diff": build_diff,
    "era5v3": build_era5_v3_diff,
    "era5v4": build_era5_v4_diff,
    "gfdlmpi": build_gfdl_diff,
    "gfdlv3": _build_gfdl_v3_diff,
}


@pytest.fixture
def compare(fake_store, live_export, fake_era5, monkeypatch, tmp_path):
    """Run one comparison build with `ours` and `theirs` at `LAND`. Returns (features, n, coverage).

    `kind` is a `COMPARISONS` key: "diff" (v4 - v3), "era5v3" (v3 - ERA5), "era5v4" (v4 - ERA5),
    "gfdlmpi" (GFDL - MPI, where `ours` is the GFDL store and `theirs` the MPI one) or "gfdlv3"
    (GFDL - v3, where `ours` is the GFDL store and `theirs` the live export).
    Values are a number or `{warming_level: number}`. `ours_only` adds an `OURS_ONLY` cell with no
    reference value; `theirs=None` writes no reference at all.
    """

    def per_wl(values, levels) -> dict[float, float]:
        return values if isinstance(values, dict) else dict.fromkeys(levels, values)

    def live_cells(ind, values, levels, cells):
        by_wl = per_wl(values, levels)
        props = {name: by_wl[wl] for name, wl, _ in property_plan(ind, levels)}
        return [(lat, lon, props) for lat, lon in cells]

    def run(kind: str, slug: str, ours, theirs, *, ours_only: bool = False, **kwargs):
        ind = require(slug)
        cells = [LAND, OURS_ONLY] if ours_only else [LAND]
        if kind == "era5v3":
            live_export(ind.live_id, live_cells(ind, ours, ERA5_WARMING_LEVELS, cells))
        else:
            ours_model = Model.GFDL if kind in ("gfdlmpi", "gfdlv3") else None
            land = ((0, 0), (0, 1)) if ours_only else ((0, 0),)
            fake_store(slug, ours, land=land, model=ours_model)

        if theirs is None:
            monkeypatch.setattr(era5, "ERA5_DIR", tmp_path / "no-era5-here")
        elif kind in ("diff", "gfdlv3"):
            live_export(ind.live_id, live_cells(ind, theirs, WARMING_LEVELS, [LAND]))
        elif kind == "gfdlmpi":
            fake_store(slug, theirs, model=Model.MPI)
        else:
            fake_era5(slug, per_wl(theirs, ERA5_WARMING_LEVELS))

        path, n, coverage = COMPARISONS[kind](slug, tmp_path / "out.geojsonld", **kwargs)
        return read_features(path), n, coverage

    return run
