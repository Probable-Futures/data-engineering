"""Tests for the ERA5 reader: the grid arithmetic, the longitude roll, and the unit rules.

The grid tests run on the real axes, built from their definitions, because the lookup rests on a
claim about how three lattices interact. The load tests use the small `fake_era5` file.
"""

import numpy as np
import pytest
from conftest import HEAT_VARS, WATER_VARS

from hires_maps import era5
from hires_maps.config import ERA5_WARMING_LEVELS
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY, property_plan

ERA5_LAT = np.round(np.arange(90.0, -90.25, -0.25), 10)
ERA5_LON_0_360 = np.round(np.arange(0.0, 360.0, 0.25), 10)
V4_LAT = np.round(np.arange(90.0, -90.05, -0.1), 10)
V4_LON = np.round(np.arange(-180.0, 180.05, 0.1), 10)
V3_LAT = np.round(np.arange(89.8, -89.85, -0.2), 10)
V3_LON = np.round(np.arange(-179.8, 179.85, 0.2), 10)

SLUG = "days-above-35c"


def _load(slug: str = SLUG) -> era5.Era5Data:
    return era5.load(slug, property_plan(require(slug), ERA5_WARMING_LEVELS))


@pytest.mark.parametrize("name,lat,lon", [("v4", V4_LAT, V4_LON), ("v3", V3_LAT, V3_LON)])
def test_no_target_centre_lands_on_an_era5_cell_boundary(name, lat, lon):
    # ERA5 boundaries sit at 10k ± 5 in units of 0.025°; a centre there would make a tie.
    for coords in (lat, lon):
        units = np.rint(np.asarray(coords, dtype=float) / 0.025).astype(np.int64)
        assert not np.any(np.abs(units) % 10 == 5), name


def test_era5_centres_map_to_themselves():
    assert np.array_equal(era5.parent_index(ERA5_LAT, axis="lat"), np.arange(era5.SHAPE[0]))


def test_each_era5_cell_covers_whole_target_cells():
    # 0.25 / 0.1 = 2.5, so blocks alternate 2 and 3 rows; on the v3 grid (1.25) they alternate 1, 2.
    for lat, sizes in ((V4_LAT, {2, 3}), (V3_LAT, {1, 2})):
        rows = era5.parent_index(lat, axis="lat")
        _, counts = np.unique(rows[rows >= 0], return_counts=True)
        assert set(np.unique(counts)) == sizes


def test_a_target_cell_takes_the_era5_cell_it_falls_inside():
    # 89.8 is 0.05 from ERA5's 89.75 centre (index 1) and 0.2 from its 90.0 centre (index 0).
    assert era5.parent_index(np.array([89.8]), axis="lat")[0] == 1
    assert era5.parent_index(np.array([90.0]), axis="lat")[0] == 0
    assert era5.parent_index(np.array([-90.0]), axis="lat")[0] == era5.SHAPE[0] - 1


def test_latitude_outside_the_grid_has_no_parent():
    assert era5.parent_index(np.array([90.2]), axis="lat")[0] == -1
    assert era5.parent_index(np.array([-90.2]), axis="lat")[0] == -1


def test_longitude_is_periodic_and_never_has_no_parent():
    assert (era5.parent_index(V4_LON, axis="lon") >= 0).all()
    # +180 and -180 are the same meridian; 179.975 is a quarter-cell from it.
    for lon in (180.0, -180.0, 179.975):
        assert era5.parent_index(np.array([lon]), axis="lon")[0] == 0, lon


def test_roll_longitude_gives_an_ascending_minus_180_axis_without_a_duplicate():
    lon, order = era5.roll_longitude(ERA5_LON_0_360)
    assert lon.size == era5.SHAPE[1] == np.unique(lon).size
    assert np.all(np.diff(lon) > 0)
    assert (lon[0], lon[-1]) == (pytest.approx(-180.0), pytest.approx(179.75))
    assert ERA5_LON_0_360[order[0]] == pytest.approx(180.0)  # 180.0 becomes -180.0


def test_load_reorders_the_data_columns_with_the_axis(fake_era5):
    # 359.5 and 359.75 wrap to -0.5 and -0.25 and move to the front, taking their values along.
    fake_era5(SLUG, [10.0, 20.0, 30.0, 40.0], lat=(10.0,), lon=(0.0, 0.25, 359.5, 359.75))
    data = _load()
    assert data.lon.tolist() == pytest.approx([-0.5, -0.25, 0.0, 0.25])
    assert data.arrays[MID_BASELINE_PROPERTY][0].tolist() == [30.0, 40.0, 10.0, 20.0]


@pytest.mark.parametrize(
    ("slug", "raw", "expected", "kelvin"),
    [
        ("average-temperature", 300.0, 300.0 - 273.15, True),
        # A temperature already in °C: any rule based on the slug would convert it.
        ("ten-hottest-wbmax-days", 25.0, 25.0, False),
    ],
)
def test_only_the_kelvin_files_are_converted(fake_era5, slug, raw, expected, kelvin):
    fake_era5(slug, raw)
    data = _load(slug)
    assert data.report.kelvin is kelvin
    assert data.arrays[MID_BASELINE_PROPERTY][0, 0] == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize(
    ("slug", "variables", "scheme", "mid"),
    [
        ("days-above-35c", HEAT_VARS, 0, 10.0),  # mid reads the mean
        ("total-annual-precipitation", WATER_VARS, 1, 12.0),  # mid reads p50
    ],
)
def test_both_statistic_naming_schemes_resolve(fake_era5, slug, variables, scheme, mid):
    # Offsets 0/1/2/3 for mean/p5/p50/p95, so each property shows which variable it read.
    fake_era5(slug, 10.0, variables=dict(zip(variables, (0.0, 1.0, 2.0, 3.0), strict=True)))
    data = _load(slug)
    assert data.report.scheme == scheme
    values = [data.arrays[f"data_baseline_{role}"][0, 0] for role in ("low", "mid", "high")]
    assert values == [11.0, mid, 13.0]


def test_a_file_matching_neither_scheme_is_an_error(fake_era5):
    fake_era5(SLUG, 1.0, variables=("mean", "p05", "p50", "p95"))
    with pytest.raises(ValueError, match="neither known naming scheme"):
        _load()


def test_asking_for_a_warming_level_era5_lacks_is_an_error(fake_era5):
    fake_era5(SLUG, 1.0)
    with pytest.raises(ValueError, match=r"no warming level 1\.5"):
        era5.load(SLUG, property_plan(require(SLUG)))  # the default 6-level plan


def test_a_missing_file_names_what_is_available(fake_era5):
    fake_era5(SLUG, 1.0)
    with pytest.raises(FileNotFoundError, match=SLUG):
        _load("frost-nights")


def test_the_five_wet_bulb_slugs_map_to_their_era5_filenames():
    assert era5.file_slug("days-above-26c-wbmax") == "days-above-26c-wb"
    assert era5.file_slug("ten-hottest-wbmax-days") == "ten-hottest-wb-days"
    assert era5.file_slug("days-above-35c") == "days-above-35c"  # the rest are spelled the same


def test_available_reports_registry_spelling(fake_era5):
    path = fake_era5("ten-hottest-wbmax-days", 1.0)
    assert path.name == "era5_ten-hottest-wb-days_wls.nc"
    assert era5.available() == ["ten-hottest-wbmax-days"]
