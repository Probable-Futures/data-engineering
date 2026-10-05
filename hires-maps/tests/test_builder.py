"""Tests for `build`: the v4 map at each pyramid rung, in the live map's units and precision."""

import numpy as np
import pytest
from conftest import read_features, ring_extent

from hires_maps.geojson import build
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY, property_plan

SLUG = "days-above-35c"
CHANGE_SLUG = "total-annual-precipitation"
# Rows symmetric about the equator carry equal cos(lat) weights, so block means are exact.
LAT2, LON2 = [0.05, -0.05], [0.0, 0.1]
LAT8, LON8 = [0.35, 0.25, 0.15, 0.05, -0.05, -0.15, -0.25, -0.35], [i / 10 for i in range(8)]


def _build(tmp_path, slug: str = SLUG, **kwargs) -> list[dict]:
    path, n = build(slug, tmp_path / "out.geojsonld", **kwargs)
    features = read_features(path)
    assert n == len(features)
    return features


def test_p02_cell_is_the_block_mean_on_a_0_2_degree_square(fake_store, tmp_path):
    fake_store(SLUG, [[10.0, 20.0], [30.0, 40.0]], lat=LAT2, lon=LON2)
    [feature] = _build(tmp_path, factor=2)
    assert ring_extent(feature) == pytest.approx((-0.05, -0.1, 0.15, 0.1))
    assert feature["properties"][MID_BASELINE_PROPERTY] == 25  # not any one of 10/20/30/40


def test_p08_cell_averages_all_64_cells_on_a_0_8_degree_square(fake_store, tmp_path):
    fake_store(SLUG, np.tile(np.arange(10.0, 81.0, 10.0), (8, 1)), lat=LAT8, lon=LON8)
    [feature] = _build(tmp_path, factor=8)
    assert ring_extent(feature) == pytest.approx((-0.05, -0.4, 0.75, 0.4))
    assert feature["properties"][MID_BASELINE_PROPERTY] == 45  # mean of 10..80


def test_limit_truncates_a_coarse_build(fake_store, tmp_path):
    # 4x4 native cells -> four 0.2° cells.
    fake_store(
        SLUG, np.full((4, 4), 12.0), lat=[0.15, 0.05, -0.05, -0.15], lon=[0.0, 0.1, 0.2, 0.3]
    )
    assert len(_build(tmp_path, factor=2)) == 4
    assert len(_build(tmp_path, factor=2, limit=3)) == 3


@pytest.mark.parametrize("slug", [SLUG, CHANGE_SLUG])
def test_property_order_is_exactly_the_property_plan(fake_store, tmp_path, slug):
    # `write_features` iterates `grid.slices`; the change step rewrites it in place.
    fake_store(slug, [[10.0, 20.0], [30.0, 40.0]], lat=LAT2, lon=LON2)
    [feature] = _build(tmp_path, slug, factor=2)
    assert list(feature["properties"]) == [name for name, _, _ in property_plan(require(slug))]


@pytest.mark.parametrize(
    ("slug", "value", "expected"),
    [
        ("days-above-35c", 34.9, 34),  # truncated toward zero, not rounded to 35
        ("average-temperature", -12.7, -12),  # toward zero on this side too
        ("probability-of-drought", 0.315, 31),  # % after x100: 31.5 -> 31
    ],
)
def test_absolute_maps_are_written_as_truncated_integers(
    fake_store, tmp_path, slug, value, expected
):
    fake_store(slug, value)
    [feature] = _build(tmp_path, slug)  # the ocean cell is skipped
    for name, written in feature["properties"].items():
        assert written == expected, name
        assert isinstance(written, int), name


def test_water_balance_keeps_one_decimal(fake_store, tmp_path):
    # One percentile everywhere, so every change is 0: a float 0.0, never -0.0.
    fake_store("average-water-balance", 15.87)
    [feature] = _build(tmp_path, "average-water-balance")
    for name, written in feature["properties"].items():
        assert isinstance(written, float), name
        assert written == 0.0, name
        assert not str(written).startswith("-"), name


def test_change_maps_truncate_after_subtracting(fake_store, tmp_path):
    # Baseline 100.4, +1 mm per degree of warming: no double truncation, no lost sign.
    fake_store(CHANGE_SLUG, {wl: 100.4 + (wl - 0.5) for wl in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)})
    [feature] = _build(tmp_path, CHANGE_SLUG)
    props = feature["properties"]
    assert [props[f"data_{p}_mid"] for p in ("baseline", "1c", "2c", "3c")] == [0, 0, 1, 2]
    assert all(isinstance(v, int) for v in props.values())


@pytest.mark.parametrize(("absolute", "expected"), [(False, [0, 10, 50]), (True, [800, 810, 850])])
def test_a_change_map_is_published_as_a_change_unless_absolute(
    fake_store, tmp_path, absolute, expected
):
    fake_store(
        CHANGE_SLUG, {0.5: 800.0, 1.0: 810.0, 1.5: 820.0, 2.0: 830.0, 2.5: 840.0, 3.0: 850.0}
    )
    [feature] = _build(tmp_path, CHANGE_SLUG, absolute=absolute)
    props = feature["properties"]
    assert [props[f"data_{p}_mid"] for p in ("baseline", "1c", "3c")] == expected


def test_a_cell_missing_only_at_a_later_level_is_null_there(fake_store, tmp_path):
    # The land mask keys off the baseline mid, so the cell is emitted, with null rather than 0.
    fake_store(SLUG, {0.5: 40.0, 1.0: 40.0, 1.5: 40.0, 2.0: 40.0, 2.5: 40.0, 3.0: np.nan})
    [feature] = _build(tmp_path)
    assert feature["properties"]["data_3c_mid"] is None
    assert feature["properties"]["data_2c_mid"] == 40
