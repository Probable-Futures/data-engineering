"""Tests for output naming and serialisation. Folder and file names are read by vector-tiles."""

import numpy as np
import pytest
from conftest import read_features

from hires_maps.formatting import formatter
from hires_maps.geojson import output
from hires_maps.geojson.output import Variant, output_path, rung_suffix, write_features
from hires_maps.geojson.stages import Grid
from hires_maps.indicators import require
from hires_maps.mapping import MID_BASELINE_PROPERTY

IND = require("days-above-35c")  # 40105


def _grid(step: float, factor: int = 1) -> Grid:
    return Grid({}, np.zeros(8), np.zeros(8), step=step).coarsened(factor)


@pytest.mark.parametrize(
    ("step", "factor", "suffix"),
    [
        (0.1, 1, ""),
        (0.1, 2, "-p02"),
        (0.1, 8, "-p08"),
        (0.2, 1, ""),  # the v3 grid is native, not a rung
        (0.25, 1, ""),
        (0.25, 2, "-p05"),
    ],
)
def test_rung_suffix_is_bare_on_a_native_grid_and_the_cell_size_otherwise(step, factor, suffix):
    assert rung_suffix(_grid(step, factor)) == suffix


@pytest.mark.parametrize(
    ("variant", "suffix", "expected"),
    [
        (Variant.HIRES, "", "40105-hires.geojsonld"),
        (Variant.HIRES, "-p02", "40105-hires-p02.geojsonld"),
        (Variant.HIRES, "-p08", "40105-hires-p08.geojsonld"),
        (Variant.ABS, "-p02", "40105-abs-p02.geojsonld"),
        (Variant.V3ABS, "", "40105-v3abs.geojsonld"),
        (Variant.DIFF, "", "diff-geojson/40105-diff.geojsonld"),
        (Variant.DIFF, "-p08", "diff-geojson/40105-diff-p08.geojsonld"),
        (Variant.ERA5, "", "era5-geojson/40105-era5.geojsonld"),
        (Variant.ERA5_V3, "", "era5-geojson/40105-era5v3.geojsonld"),
        (Variant.ERA5_V4, "", "era5-geojson/40105-era5v4.geojsonld"),
        (Variant.ERA5_V4, "-p02", "era5-geojson/40105-era5v4-p02.geojsonld"),
    ],
)
def test_output_path_relative_to_the_uploader_folder(variant, suffix, expected):
    assert output_path(IND, variant, suffix).relative_to(output.MTS_DIR).as_posix() == expected


def test_write_features_emits_land_cells_at_the_rung_path_by_default(monkeypatch, tmp_path):
    monkeypatch.setattr(output, "MTS_DIR", tmp_path)
    mid = np.array([[1.0, np.nan, 9.0], [2.0, 3.0, 9.0]], dtype="float32")
    lon = np.array([179.8, 179.9, 180.0])
    grid = Grid({MID_BASELINE_PROPERTY: mid}, np.array([0.05, -0.05]), lon)
    fmt = formatter(IND.unit)

    path, n = write_features(grid, IND, Variant.HIRES, fmt)
    assert path == tmp_path / "40105-hires.geojsonld"
    # Not the ocean cell, and not the +180° seam column (a duplicate of -180°).
    assert [f["properties"][MID_BASELINE_PROPERTY] for f in read_features(path)] == [1, 2, 3]
    assert n == 3

    path, n = write_features(grid.coarsened(2), IND, Variant.HIRES, fmt)
    assert (path, n) == (tmp_path / "40105-hires-p02.geojsonld", 1)
