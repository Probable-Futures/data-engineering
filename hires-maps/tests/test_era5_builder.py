"""Tests for `build_era5_map`: ERA5's own values, on its own 0.25° grid.

The standalone map exists so reader bugs are visible, so these pin what a difference would hide:
the value reaching the file unmodified, the 0.25° geometry, and only the two real warming levels.
"""

import numpy as np
import pytest
from conftest import WATER_VARS, read_features, ring_extent

from hires_maps.config import ERA5_WARMING_LEVELS
from hires_maps.geojson import build_era5_map
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY, property_plan

SLUG = "days-above-35c"


def _build(tmp_path, slug: str = SLUG) -> list[dict]:
    path, n = build_era5_map(slug, tmp_path / "out.geojsonld")
    features = read_features(path)
    assert n == len(features)
    return features


def test_emits_one_quarter_degree_cell_per_era5_value(fake_era5, tmp_path):
    fake_era5(SLUG, {0.5: 40.0, 1.0: 55.0})  # only cell (1, 1): 89.75°N, -179.75°
    [feature] = _build(tmp_path)
    assert ring_extent(feature) == pytest.approx((-179.875, 89.625, -179.625, 89.875))


def test_only_the_two_real_warming_levels_are_emitted(fake_era5, tmp_path):
    # Absent, not null: a null level would paint the whole map in the no-data colour.
    fake_era5(SLUG, {0.5: 40.0, 1.0: 55.0})
    [feature] = _build(tmp_path)
    plan = property_plan(require(SLUG), ERA5_WARMING_LEVELS)
    assert list(feature["properties"]) == [name for name, _, _ in plan]


def test_values_are_truncated_like_the_live_maps(fake_era5, tmp_path):
    # Not the comparison maps' one decimal: ERA5 popups must read like live popups.
    fake_era5(SLUG, {0.5: 40.9, 1.0: 55.2})
    [feature] = _build(tmp_path)
    props = feature["properties"]
    assert (props["data_baseline_mid"], props["data_1c_mid"]) == (40, 55)
    assert isinstance(props["data_baseline_mid"], int)


def test_kelvin_conversion_reaches_the_file(fake_era5, tmp_path):
    fake_era5("average-temperature", {0.5: 300.0, 1.0: 301.0})  # 26.85 °C -> 26
    [feature] = _build(tmp_path, "average-temperature")
    assert feature["properties"]["data_baseline_mid"] == 26


def test_change_indicators_are_still_published_absolute(fake_era5, tmp_path):
    # A change between two windows of one observed record is mostly weather, so no change step.
    slug = "total-annual-precipitation"
    fake_era5(slug, {0.5: 1234.8, 1.0: 1071.1}, variables=WATER_VARS)
    [feature] = _build(tmp_path, slug)
    props = feature["properties"]
    assert (props["data_baseline_mid"], props["data_1c_mid"]) == (1234, 1071)


def test_the_polar_row_is_clamped_to_90_degrees(fake_era5, tmp_path):
    # ERA5's first row is centred on the pole, so its cell would otherwise reach 90.125.
    fake_era5(SLUG, [[40.0, np.nan], [np.nan, np.nan]])
    [feature] = _build(tmp_path)
    _, south, _, north = ring_extent(feature)
    assert (south, north) == pytest.approx((89.875, 90.0))


def test_columns_are_written_at_their_rolled_longitude(fake_era5, tmp_path):
    # 0-360 columns 359.5 and 359.75 are -0.5 and -0.25 after the roll, and keep their values.
    fake_era5(SLUG, [10.0, 20.0, 30.0, 40.0], lat=(10.0,), lon=(0.0, 0.25, 359.5, 359.75))
    by_lon = {}
    for feature in _build(tmp_path):
        west, _, east, _ = ring_extent(feature)
        by_lon[round((west + east) / 2, 3)] = feature["properties"][MID_BASELINE_PROPERTY]
    assert by_lon == {-0.5: 30, -0.25: 40, 0.0: 10, 0.25: 20}
