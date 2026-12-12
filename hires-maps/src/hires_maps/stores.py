"""The shared IO layer: find and open the warming-level Zarr stores.

Everything that reads the new data goes through here, so it is all opened the same way. Each
indicator folder holds one store per climate model, `<slug>_<source id>_<STORE_SUFFIX>`.
"""

from __future__ import annotations

from pathlib import Path

import xarray as xr

from .config import STORE_SUFFIX, WL_ROOT
from .models import Model


def store_path(slug: str, model: Model = Model.MPI) -> Path:
    return WL_ROOT / slug / f"{slug}_{model.source_id}_{STORE_SUFFIX}"


def _folders() -> list[Path]:
    if not WL_ROOT.exists():
        return []
    return sorted(p for p in WL_ROOT.iterdir() if p.is_dir() and not p.name.startswith("."))


def list_on_disk(model: Model = Model.MPI) -> list[str]:
    """Indicator slugs whose folder under warming_levels_aggregates/ holds `model`'s store."""
    return [p.name for p in _folders() if store_path(p.name, model).exists()]


def unknown_stores() -> list[str]:
    """Stores no build opens: another model's, another batch's (`_day.zarr`), or a misnamed
    download.

    Every build skips these silently, so `coverage` names them.
    """
    return sorted(
        f"{folder.name}/{store.name}"
        for folder in _folders()
        for store in folder.glob("*.zarr")
        if all(store != store_path(folder.name, model) for model in Model)
    )


def open_store(slug: str, model: Model = Model.MPI) -> xr.Dataset:
    """Open a warming-level store, with coords normalised to lat/lon."""
    ds = xr.open_zarr(store_path(slug, model))
    rename = {}
    if "latitude" in ds.dims:
        rename["latitude"] = "lat"
    if "longitude" in ds.dims:
        rename["longitude"] = "lon"
    return ds.rename(rename) if rename else ds


def value_var(slug: str) -> str:
    """The absolute-value variable name inside the store (e.g. 'days_above_35c')."""
    return slug.replace("-", "_")
