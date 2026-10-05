"""Tests for finding and reading the live 0.2° exports, and mapping their grid onto the 0.1° grid.

Verified against the real data: every live centre is a new centre, and live cell k sits at new
index 2 + 2k on both axes.
"""

import numpy as np
import pytest
from conftest import LAND

from hires_maps import livemaps


def test_live_path_names_the_export_after_its_dataset_id(live_export, tmp_path):
    assert livemaps.live_path("40105") == tmp_path / "40105.geojsonld"


def test_available_lists_the_ids_of_the_exports_on_disk(live_export, tmp_path):
    for name in ("40601.geojsonld", "40105.geojsonld", "README.md"):
        (tmp_path / name).touch()
    assert livemaps.available() == ["40105", "40601"]


def test_available_is_empty_rather_than_an_error_when_the_folder_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(livemaps, "LIVE_MAPS_DIR", tmp_path / "no-such-folder")
    assert livemaps.available() == []


def test_cell_index_corners_and_middle():
    assert livemaps.cell_index(89.8, -179.8) == (0, 0)  # north-west corner
    assert livemaps.cell_index(-89.8, 179.8) == (898, 1798)  # south-east corner
    assert livemaps.cell_index(45.2, -94.6) == (223, 426)  # a real cell from 40105


def test_cell_index_flags_a_centre_that_is_not_on_the_live_grid():
    # 89.7 is a new-grid centre but not a live one (an odd number of tenths from the origin).
    assert livemaps.cell_index(89.7, -179.8) == (-1, 0)
    assert livemaps.cell_index(89.8, -179.7) == (0, -1)
    assert livemaps.cell_index(95.0, -179.8) == (-1, 0)  # off the grid entirely


def test_parent_index_matches_the_verified_2k_plus_2_relation():
    new_lat = np.round(np.linspace(90.0, -90.0, 1801), 1)
    new_lon = np.round(np.linspace(-180.0, 180.0, 3601), 1)
    rows = livemaps.parent_index(new_lat, axis="lat")
    cols = livemaps.parent_index(new_lon, axis="lon")

    for k in (0, 1, 2, 100, 898):
        assert rows[2 + 2 * k] == k
    for k in (0, 1, 2, 100, 1798):
        assert cols[2 + 2 * k] == k
    assert set(np.unique(rows[rows < 0])) <= {-1}
    assert rows.max() == 898
    assert cols.max() == 1798


def test_parent_index_breaks_boundary_ties_south_and_east():
    assert livemaps.parent_index(np.array([89.7]), axis="lat")[0] == 1  # between 89.8 and 89.6
    assert livemaps.parent_index(np.array([-179.7]), axis="lon")[0] == 1  # between -179.8, -179.6


def test_parent_index_refuses_to_extrapolate_past_the_poles():
    # The live grid stops at +/-89.8; a cell a full new cell beyond it has no parent.
    assert livemaps.parent_index(np.array([90.0]), axis="lat")[0] == -1
    assert livemaps.parent_index(np.array([-90.0]), axis="lat")[0] == -1
    assert livemaps.parent_index(np.array([89.9]), axis="lat")[0] == 0  # still inside


def test_parent_index_rejects_a_bad_axis():
    with pytest.raises(ValueError, match="axis must be"):
        livemaps.parent_index(np.array([0.0]), axis="depth")


def test_load_places_values_on_the_live_grid(live_export):
    live_export(
        "40105",
        [
            (*LAND, {"data_baseline_mid": 3.0, "data_1c_mid": 4.0}),
            (45.2, -94.6, {"data_baseline_mid": 7.0, "data_1c_mid": 9.0}),
        ],
    )
    arrays, report = livemaps.load("40105", ["data_baseline_mid", "data_1c_mid"])

    assert arrays["data_baseline_mid"].shape == livemaps.SHAPE
    assert arrays["data_baseline_mid"][0, 0] == 3.0
    assert arrays["data_1c_mid"][223, 426] == 9.0
    assert np.isnan(arrays["data_baseline_mid"][500, 500])  # never mentioned -> no data
    assert report.features == 2
    assert report.filled["data_baseline_mid"] == 2
    assert report.off_grid == 0
    assert report.missing_properties == []


def test_load_treats_sentinels_as_no_data(live_export):
    # -99999 (error) and -88888 (barren land) are markers, not values.
    live_export(
        "40105",
        [
            (89.8, -179.8, {"data_baseline_mid": -99999.0}),
            (89.6, -179.8, {"data_baseline_mid": -88888.0}),
            (89.4, -179.8, {"data_baseline_mid": 12.0}),
        ],
    )
    arrays, report = livemaps.load("40105", ["data_baseline_mid"])

    assert np.isnan(arrays["data_baseline_mid"][0, 0])
    assert np.isnan(arrays["data_baseline_mid"][1, 0])
    assert arrays["data_baseline_mid"][2, 0] == 12.0
    assert report.sentinels == 2
    assert report.filled["data_baseline_mid"] == 1


def test_load_reports_properties_this_export_lacks(live_export):
    # Live exports carry 18 or 24 properties depending on how they were exported.
    live_export("40105", [(*LAND, {"data_baseline_mid": 1.0})])
    _, report = livemaps.load("40105", ["data_baseline_mid", "data_baseline_median"])

    assert report.missing_properties == ["data_baseline_median"]
    assert "absent from this export" in report.summary()


def test_load_raises_a_useful_error_when_the_export_is_missing(live_export):
    with pytest.raises(FileNotFoundError, match="no live export for dataset 49999"):
        livemaps.load("49999", ["data_baseline_mid"])


def test_load_counts_every_line_read_including_off_grid_ones(live_export):
    live_export(
        "40105",
        [
            (*LAND, {"data_baseline_mid": 1.0}),
            (89.7, -179.8, {"data_baseline_mid": 2.0}),  # a new-grid centre, not a live one
        ],
    )
    _, report = livemaps.load("40105", ["data_baseline_mid"])

    assert (report.features, report.off_grid, report.filled["data_baseline_mid"]) == (2, 1, 1)
    assert "2 live features" in report.summary()
    assert "1 off-grid (skipped)" in report.summary()


def test_load_complete_prints_the_report_and_returns_the_arrays(live_export, capsys):
    live_export("40105", [(*LAND, {"data_baseline_mid": 3.0})])
    arrays = livemaps.load_complete("40105", ["data_baseline_mid"])
    assert arrays["data_baseline_mid"][0, 0] == 3.0
    assert "1 live features" in capsys.readouterr().out


def test_load_complete_raises_when_the_export_lacks_a_property(live_export):
    live_export("40105", [(*LAND, {"data_baseline_mid": 3.0})])
    with pytest.raises(ValueError, match=r"40105: the live export is missing \['data_1c_mid'\]"):
        livemaps.load_complete("40105", ["data_baseline_mid", "data_1c_mid"])
