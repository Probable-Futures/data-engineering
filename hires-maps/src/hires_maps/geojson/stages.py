"""The stages a grid of property arrays passes through between the store and a map value.

Everything here operates on a `Grid`; serialisation is `output.py`. The builders run these stages
in different orders:

    build                  transform -> coarsen -> change
    build_diff             transform -> change -> subtract live -> coarsen
    build_gfdl_diff        transform -> change -> subtract MPI -> coarsen   (both halves)
    build_era5_v4_diff     subtract ERA5 -> coarsen
    build_era5_v3_diff     from_change -> subtract ERA5
    build_v3_absolute      from_change
    build_era5_map         (as read)

Comparisons subtract at native resolution, then coarsen: the parent lookups are exact only on the
native lattices, and coarsening first would pick one reference parent per block instead of
area-weighting all of them. The land mask is taken last, so for a comparison it is the cells where
both halves have a value.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import numpy as np

from .. import stores, transforms
from ..aggregation import coarsen
from ..config import GRID_STEP_DEG, WARMING_LEVELS, WL_PREFIX
from ..indicators import Indicator
from ..mapping import MID_BASELINE_PROPERTY, ROLES, PlanEntry, property_name
from ..models import Model


@dataclass(frozen=True)
class Grid:
    """One `(lat, lon)` float32 array per map property, on a shared pair of coordinate axes.

    `factor` is how many native cells per side each cell covers (1 = native); `step` is the
    resulting cell size in degrees.
    """

    slices: dict[str, np.ndarray]
    lat: np.ndarray
    lon: np.ndarray
    factor: int = 1
    step: float = GRID_STEP_DEG

    @property
    def half(self) -> float:
        """Cell half-width in degrees."""
        return self.step / 2.0

    def coarsened(self, factor: int) -> Grid:
        """This grid as area-weighted `factor`x`factor` block means (a no-op at factor 1)."""
        slices, lat, lon = coarsen(self.slices, self.lat, self.lon, factor)
        return replace(
            self,
            slices=slices,
            lat=lat,
            lon=lon,
            factor=self.factor * factor,
            step=self.step * factor,
        )


def load(ind: Indicator, plan: list[PlanEntry], model: Model = Model.MPI) -> Grid:
    """Load one (warming level, stat) slice per planned property, as float32 to bound memory.

    Reads `model`'s store. Returns a native 0.1° `Grid` whose `slices` are keyed and ordered by
    `plan`.
    """
    ds = stores.open_store(ind.slug, model)
    var = stores.value_var(ind.slug)
    slices = {
        name: ds[var].sel(wl=wl, stat=stat).values.astype("float32") for name, wl, stat in plan
    }
    return Grid(slices, ds["lat"].values.astype(float), ds["lon"].values.astype(float))


def apply_transform(ind: Indicator, arrays: dict[str, np.ndarray]) -> int:
    """Convert every slice into the unit the live map publishes. Returns values clamped.

    Must run before coarsening: the percentile -> z mapping is curved, so averaging first is wrong.
    """
    if ind.transform is None:
        return 0
    clamped = 0
    for name, a in arrays.items():
        arrays[name], n = transforms.apply(ind.transform, a)
        clamped += n
    if clamped:
        print(
            f"  {ind.transform}: clamped {clamped:,} values to +/-{transforms.Z_LIMIT} "
            f"(percentiles of exactly 0 or 100)"
        )
    return clamped


def to_change(
    arrays: dict[str, np.ndarray],
    *,
    zero_baseline: bool = True,
    levels: Sequence[float] = WARMING_LEVELS,
) -> None:
    """Turn absolute values into change-from-baseline, in place, per low/mid/high role.

    Derived rather than read from the store's `diff_*` variable, which is all-NaN at the baseline
    and, for water balance, would predate the percentile -> z transform.

    `zero_baseline` sets the baseline slot to 0 (NaN stays NaN). The live change maps keep the
    absolute baseline there instead; `zero_baseline=False` matches them, which is what a
    comparison against them needs.
    """
    for role in ROLES:
        baseline_name = property_name(WL_PREFIX[0.5], role)
        baseline = arrays[baseline_name]
        for wl in levels:
            if wl == 0.5:
                continue
            name = property_name(WL_PREFIX[wl], role)
            arrays[name] = arrays[name] - baseline
        if zero_baseline:
            arrays[baseline_name] = np.where(np.isfinite(baseline), 0.0, np.nan).astype("float32")


def from_change(arrays: dict[str, np.ndarray], *, levels: Sequence[float] = WARMING_LEVELS) -> None:
    """Turn change-from-baseline back into absolute values, in place, per low/mid/high role.

    The inverse of `to_change(zero_baseline=False)`, for the live (v3) change exports, which carry
    an absolute baseline next to changes at every other level.
    """
    for role in ROLES:
        baseline = arrays[property_name(WL_PREFIX[0.5], role)]
        for wl in levels:
            if wl == 0.5:
                continue
            name = property_name(WL_PREFIX[wl], role)
            arrays[name] = arrays[name] + baseline


def land_mask(grid: Grid) -> np.ndarray:
    """Cells to emit: baseline mid has a value, minus the duplicate +180° seam column."""
    mask = np.isfinite(grid.slices[MID_BASELINE_PROPERTY])
    seam = np.isclose(grid.lon, 180.0)
    if seam.any():
        mask[:, seam] = False
    return mask


@dataclass
class Coverage:
    """Where a comparison is defined, counted on the subject's grid before any coarsening.

    Counting after coarsening would hide coastline mismatches: at factor 8 a block holding one
    comparable cell counts wholly as comparable.
    """

    both: int  # cells where both halves have a value
    ours_only: int  # the subject has a value, the reference does not -> not emitted
    theirs_only: int  # the reference has a value, the subject does not

    def summary(self, ours: str, theirs: str) -> str:
        return (
            f"comparable cells: {self.both:,} | {ours}-only: {self.ours_only:,} | "
            f"{theirs}-only: {self.theirs_only:,}"
        )


def subtract(grid: Grid, reference: Callable[[str], np.ndarray]) -> Coverage:
    """`grid - reference`, in place, per property. Returns the comparison's coverage.

    `reference(name)` returns the reference property on `grid`'s cells; it is called one property at
    a time so only one reference array is alive at once. NaN on either side propagates, so the
    baseline-mid land mask afterwards is exactly where both halves have a value.
    """
    ours = np.isfinite(grid.slices[MID_BASELINE_PROPERTY])
    theirs = np.isfinite(reference(MID_BASELINE_PROPERTY))
    coverage = Coverage(
        both=int((ours & theirs).sum()),
        ours_only=int((ours & ~theirs).sum()),
        theirs_only=int((~ours & theirs).sum()),
    )
    for name in grid.slices:
        grid.slices[name] = grid.slices[name] - reference(name)
    return coverage
