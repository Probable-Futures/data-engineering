"""Tests for the stages a grid passes through: transform, change, mask, and subtract."""

import numpy as np
import pytest

from hires_maps.geojson.stages import (
    Coverage,
    Grid,
    apply_transform,
    from_change,
    land_mask,
    subtract,
    to_change,
)
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY, property_plan

MID = MID_BASELINE_PROPERTY
CHANGE = require("total-annual-precipitation")
NAN = np.nan


def _per_level(ind, fill: float = 1.0) -> dict[str, np.ndarray]:
    """One 2x2 array per planned property, at `fill * warming level` so subtraction shows."""
    return {name: np.full((2, 2), fill * wl, dtype="float32") for name, wl, _ in property_plan(ind)}


def _f32(rows) -> np.ndarray:
    return np.array(rows, dtype="float32")


@pytest.mark.parametrize(
    ("step", "factor", "half"), [(0.1, 1, 0.05), (0.1, 2, 0.1), (0.25, 1, 0.125)]
)
def test_coarsening_scales_factor_and_step_and_half_follows_step(step, factor, half):
    grid = Grid({}, np.zeros(2), np.zeros(2), step=step).coarsened(factor)
    assert grid.factor == factor
    assert grid.step == pytest.approx(step * factor)
    assert grid.half == pytest.approx(half)


def test_apply_transform_converts_every_slice():
    ind = require("probability-of-drought")  # 0-1 fraction -> 0-100 percent
    arrays = {name: np.full((2, 2), 0.31, dtype="float32") for name, _, _ in property_plan(ind)}
    assert apply_transform(ind, arrays) == 0
    for a in arrays.values():
        np.testing.assert_allclose(a, 31.0, rtol=1e-5)


def test_apply_transform_is_a_noop_without_one():
    ind = require("days-above-35c")
    arrays = _per_level(ind)
    before = {k: v.copy() for k, v in arrays.items()}
    assert apply_transform(ind, arrays) == 0
    for k, v in arrays.items():
        np.testing.assert_array_equal(v, before[k])


def test_apply_transform_reports_the_values_it_clamped(capsys):
    ind = require("average-water-balance")
    arrays = {name: _f32([[0.0, 50.0]]) for name, _, _ in property_plan(ind)}
    assert apply_transform(ind, arrays) == 18  # one exact-0 percentile per property
    assert "percentile_to_z: clamped 18 values to +/-6.0" in capsys.readouterr().out


def test_water_balance_converts_before_it_subtracts():
    ind = require("average-water-balance")
    arrays = _per_level(ind)
    arrays[MID][:] = 50.0  # baseline percentile: "normal"
    arrays["data_3c_mid"][:] = 15.87  # one sigma drier
    apply_transform(ind, arrays)
    to_change(arrays)
    assert (arrays[MID] == 0.0).all()
    np.testing.assert_allclose(arrays["data_3c_mid"], -1.0, atol=1e-3)


def test_to_change_subtracts_the_baseline_for_every_role_and_zeroes_it():
    arrays = _per_level(CHANGE, fill=100.0)  # baseline 50, 1c 100, ... 3c 300
    to_change(arrays)
    np.testing.assert_allclose(arrays["data_1c_mid"], 50.0)
    np.testing.assert_allclose(arrays["data_3c_mid"], 250.0)
    np.testing.assert_allclose(arrays["data_2c_low"], 150.0)
    np.testing.assert_allclose(arrays["data_2c_high"], 150.0)
    for role in ("low", "mid", "high"):
        assert (arrays[f"data_baseline_{role}"] == 0.0).all()


def test_to_change_can_keep_the_absolute_baseline():
    arrays = _per_level(CHANGE, fill=100.0)
    to_change(arrays, zero_baseline=False)  # the live change maps' form
    np.testing.assert_allclose(arrays[MID], 50.0)
    np.testing.assert_allclose(arrays["data_1c_mid"], 50.0)


def test_to_change_keeps_ocean_as_nan():
    # The zeroed baseline is finite, so ocean must stay NaN or it becomes a feature.
    arrays = _per_level(CHANGE, fill=100.0)
    for a in arrays.values():
        a[0, 0] = NAN
    to_change(arrays)
    assert np.isnan(arrays[MID][0, 0])
    assert np.isnan(arrays["data_2c_mid"][0, 0])
    assert np.isfinite(arrays[MID][1, 1])


def test_from_change_inverts_to_change():
    rng = np.random.default_rng(0)
    original = {
        name: rng.uniform(0, 2000, size=(3, 3)).astype("float32")
        for name, _, _ in property_plan(CHANGE)
    }
    working = {k: v.copy() for k, v in original.items()}
    to_change(working, zero_baseline=False)
    from_change(working)
    for name, before in original.items():
        np.testing.assert_allclose(working[name], before, rtol=1e-6, atol=1e-3)


def test_from_change_leaves_nan_as_nan():
    arrays = {name: np.full((2, 2), NAN, dtype="float32") for name, _, _ in property_plan(CHANGE)}
    arrays[MID][0, 0] = 100.0
    from_change(arrays)
    assert np.isnan(arrays["data_1c_mid"][0, 0])
    assert arrays[MID][0, 0] == 100.0


def test_land_mask_drops_ocean_and_the_duplicate_seam_column():
    # -180° and +180° are one meridian and the store ships both.
    grid = Grid(
        {MID: _f32([[1.0, NAN, 1.0, 1.0]])}, np.array([0.0]), np.array([179.7, 179.8, 179.9, 180.0])
    )
    assert land_mask(grid).tolist() == [[True, False, True, False]]


def test_subtract_counts_coverage_before_subtracting_and_propagates_nan():
    grid = Grid(
        {MID: _f32([[1.0, 2.0], [NAN, NAN]]), "data_1c_mid": _f32([[10.0, 20.0], [30.0, 40.0]])},
        np.array([0.05, -0.05]),
        np.array([0.0, 0.1]),
    )
    reference = {MID: _f32([[0.5, NAN], [3.0, NAN]]), "data_1c_mid": _f32([[1.0, 2.0], [3.0, 4.0]])}
    asked = []

    def lookup(name: str) -> np.ndarray:
        asked.append(name)
        return reference[name]

    coverage = subtract(grid, lookup)

    assert coverage == Coverage(both=1, ours_only=1, theirs_only=1)
    assert coverage.summary("v4", "ERA5") == "comparable cells: 1 | v4-only: 1 | ERA5-only: 1"
    np.testing.assert_array_equal(grid.slices[MID], [[0.5, NAN], [NAN, NAN]])
    np.testing.assert_array_equal(grid.slices["data_1c_mid"], [[9.0, 18.0], [27.0, 36.0]])
    assert set(asked) == {MID, "data_1c_mid"}
