"""Tests for the ERA5 comparisons: v3 - ERA5 on the live 0.2° grid, v4 - ERA5 on the 0.1° grid.

Both sides are absolute: v3's baked-in change is undone first, v4's stores already are.
"""

import numpy as np
import pytest
from conftest import LAND, read_features, ring_extent

from hires_maps import era5, stores
from hires_maps.config import ERA5_WARMING_LEVELS, GRID_STEP_DEG, V3_STEP_DEG
from hires_maps.geojson import build_era5_v3_diff, build_era5_v4_diff
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY, property_plan

SLUG = "days-above-35c"
CHANGE_SLUG = "total-annual-precipitation"
STEP = {"era5v3": V3_STEP_DEG, "era5v4": GRID_STEP_DEG}
both_builders = pytest.mark.parametrize("kind", ["era5v3", "era5v4"])


@both_builders
def test_subtracts_era5_from_ours(compare, kind):
    [feature], n, coverage = compare(kind, SLUG, {0.5: 100.0, 1.0: 130.0}, {0.5: 96.0, 1.0: 110.0})
    props = feature["properties"]
    assert (props["data_baseline_mid"], props["data_1c_mid"]) == (4.0, 20.0)
    assert (coverage.both, coverage.ours_only) == (1, 0)


@both_builders
def test_sign_is_ours_minus_era5(compare, kind):
    # Inverting it would flip every colour on every map.
    [feature], _, _ = compare(kind, SLUG, 40.0, 100.0)
    assert feature["properties"]["data_baseline_mid"] == -60.0  # we read cooler -> negative


@both_builders
def test_emits_only_the_two_warming_levels_era5_has(compare, kind):
    [feature], _, _ = compare(kind, SLUG, 50.0, 10.0)
    plan = property_plan(require(SLUG), ERA5_WARMING_LEVELS)
    assert list(feature["properties"]) == [name for name, _, _ in plan]


@both_builders
def test_cells_era5_lacks_are_not_emitted(compare, kind):
    # Antarctica in miniature: a zero there would paint a continent as perfect agreement.
    features, n, coverage = compare(kind, SLUG, 163.0, 96.0, ours_only=True)
    assert (n, coverage.both, coverage.ours_only) == (1, 1, 1)
    west, south, east, north = ring_extent(features[0])
    assert ((west + east) / 2, (south + north) / 2) == pytest.approx(LAND[::-1])


@both_builders
def test_cells_are_on_our_grid_not_era5s(compare, kind):
    [feature], _, _ = compare(kind, SLUG, 163.0, 96.0)
    west, south, east, north = ring_extent(feature)
    assert (east - west, north - south) == pytest.approx((STEP[kind], STEP[kind]))


@both_builders
def test_missing_era5_file_raises_file_not_found(compare, kind):
    with pytest.raises(FileNotFoundError, match="no ERA5 file"):
        compare(kind, SLUG, 1.0, None)


def test_v3_change_map_is_made_absolute_before_subtracting(compare):
    # The live export: an absolute baseline of 1041, then +12 at 1 °C. ERA5 is absolute.
    [feature], _, _ = compare(
        "era5v3", CHANGE_SLUG, {0.5: 1041.0, 1.0: 12.0}, {0.5: 1000.0, 1.0: 1010.0}
    )
    props = feature["properties"]
    assert props["data_baseline_mid"] == 41.0  # 1041 - 1000
    assert props["data_1c_mid"] == 43.0  # (1041 + 12) - 1010, not 12 - 1010


def test_v4_change_map_is_not_converted_to_a_change(compare):
    # The v4 store is already absolute, so the 1 °C slot is 1010 - 905, not (1010 - 1000) - 905.
    [feature], _, _ = compare(
        "era5v4", CHANGE_SLUG, {0.5: 1000.0, 1.0: 1010.0}, {0.5: 900.0, 1.0: 905.0}
    )
    props = feature["properties"]
    assert (props["data_baseline_mid"], props["data_1c_mid"]) == (100.0, 105.0)


def test_v3_needs_a_live_export(fake_era5, live_export, tmp_path):
    fake_era5(SLUG, {0.5: 1.0, 1.0: 1.0})
    with pytest.raises(FileNotFoundError, match="no live export"):
        build_era5_v3_diff(SLUG, tmp_path / "out.geojsonld")


@pytest.fixture
def v4_block(fake_store, fake_era5, tmp_path):
    """`v4 - 15` at p02 from one 2x2 block of v4 values at `lat`. Returns (features, coverage)."""

    def run(values, lat):
        fake_store(SLUG, values, lat=lat, lon=(-179.8, -179.7))
        fake_era5(SLUG, {0.5: 15.0, 1.0: 15.0})
        path, n, coverage = build_era5_v4_diff(SLUG, tmp_path / "out.geojsonld", factor=2)
        features = read_features(path)
        assert n == len(features)
        return features, coverage

    return run


def test_v4_coarse_rung_is_the_area_weighted_mean_of_comparable_cells(v4_block):
    # Near the pole cos(lat) differs by 50% between the two rows, so the plain mean (115) is wrong.
    lat = (89.8, 89.7)
    [feature], coverage = v4_block([[100.0, 110.0], [120.0, 130.0]], lat)
    weights = np.cos(np.radians(lat))
    expected = weights @ [210.0, 250.0] / (2 * weights.sum()) - 15.0
    assert feature["properties"][MID_BASELINE_PROPERTY] == pytest.approx(expected, abs=0.05)
    assert expected == pytest.approx(102.0, abs=0.05)
    west, _, east, _ = ring_extent(feature)
    assert east - west == pytest.approx(0.2)
    assert coverage.both == 4  # counted on the native grid


def test_v4_partly_null_block_reports_only_its_comparable_cells(v4_block):
    # Row 1 (90.0°N) has no ERA5 value; the block is mean(100, 200) - 15, not diluted by nulls.
    [feature], _ = v4_block([[100.0, 200.0], [200.0, 200.0]], (89.8, 90.0))
    assert feature["properties"][MID_BASELINE_PROPERTY] == pytest.approx(135.0, abs=0.05)


def test_v4_fully_null_block_is_dropped(v4_block):
    # Both rows fall in the fake's empty ERA5 row 0.
    features, coverage = v4_block(np.full((2, 2), 1.0), (90.0, 89.9))
    assert features == []
    assert (coverage.both, coverage.ours_only) == (0, 4)


def test_v4_refuses_a_transformed_indicator_before_loading_anything(monkeypatch, tmp_path):
    # `probability-of-drought` stores a 0-1 fraction; comparing it raw would still draw a map.
    def no_load(_slug, _model=None):
        raise AssertionError("loaded the store")

    monkeypatch.setattr(stores, "open_store", no_load)
    monkeypatch.setattr(era5, "ERA5_DIR", tmp_path / "no-era5-here")
    with pytest.raises(ValueError, match="'pct100' unit transform"):
        build_era5_v4_diff("probability-of-drought", tmp_path / "out.geojsonld")
