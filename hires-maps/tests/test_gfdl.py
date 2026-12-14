"""Tests for the second climate model: GFDL's own families, and the GFDL - MPI and GFDL - v3
comparisons.

The shared comparison contracts (precision, unknown slugs) run over `gfdlmpi` and `gfdlv3` in
test_all_builders.py through the `compare` fixture.
"""

from pathlib import Path

import numpy as np
import pytest
from conftest import all_props, read_features

from hires_maps.config import WARMING_LEVELS
from hires_maps.geojson import (
    MODEL_VARIANTS,
    Variant,
    build,
    build_diff,
    build_era5_v4_diff,
    build_gfdl_diff,
    output,
    output_path,
)
from hires_maps.indicators import require
from hires_maps.models import Model

TEMP = "average-temperature"  # 40101, absolute
PRECIP = "total-annual-precipitation"  # 40601, a change map


@pytest.fixture
def default_paths(monkeypatch, tmp_path) -> Path:
    """Send builds without `out_path` to `tmp_path/<file name output_path picks>`."""
    real = output.output_path
    monkeypatch.setattr(
        output, "output_path", lambda ind, v, suffix="": tmp_path / real(ind, v, suffix).name
    )
    return tmp_path


# --- naming ----------------------------------------------------------------------------------


def test_mpi_keeps_the_original_variant_names():
    assert MODEL_VARIANTS[Model.MPI].own is Variant.HIRES
    assert MODEL_VARIANTS[Model.MPI].absolute is Variant.ABS
    assert MODEL_VARIANTS[Model.MPI].era5 is Variant.ERA5_V4
    assert MODEL_VARIANTS[Model.MPI].v3 is Variant.DIFF


@pytest.mark.parametrize(
    ("variant", "suffix", "expected"),
    [
        # Every GFDL family, comparisons included, shares one folder.
        (Variant.GFDL, "", "gfdl-geojson/40101-gfdl.geojsonld"),
        (Variant.GFDL, "-p08", "gfdl-geojson/40101-gfdl-p08.geojsonld"),
        (Variant.GFDL_ABS, "-p02", "gfdl-geojson/40101-gfdlabs-p02.geojsonld"),
        (Variant.ERA5_GFDL, "", "gfdl-geojson/40101-era5gfdl.geojsonld"),
        (Variant.GFDL_MPI, "-p02", "gfdl-geojson/40101-gfdlmpi-p02.geojsonld"),
        (Variant.GFDL_V3, "-p08", "gfdl-geojson/40101-gfdlv3-p08.geojsonld"),
    ],
)
def test_gfdl_output_paths(variant, suffix, expected):
    path = output_path(require(TEMP), variant, suffix)
    assert path.relative_to(output.MTS_DIR).as_posix() == expected


# --- GFDL's own families read the GFDL store ---------------------------------------------------


def test_build_reads_the_models_store_and_names_the_file_after_it(fake_store, default_paths):
    fake_store(TEMP, 10.0, model=Model.MPI)
    fake_store(TEMP, 20.0, model=Model.GFDL)

    mpi_path, _ = build(TEMP)
    gfdl_path, _ = build(TEMP, model=Model.GFDL)

    assert (mpi_path.name, gfdl_path.name) == ("40101-hires.geojsonld", "40101-gfdl.geojsonld")
    assert read_features(mpi_path)[0]["properties"]["data_1c_mid"] == 10
    assert read_features(gfdl_path)[0]["properties"]["data_1c_mid"] == 20


def test_absolute_gfdl_build_is_gfdlabs(fake_store, default_paths):
    fake_store(PRECIP, {wl: 500.0 + 100 * wl for wl in WARMING_LEVELS}, model=Model.GFDL)
    path, _ = build(PRECIP, absolute=True, factor=1, model=Model.GFDL)
    assert path.name == "40601-gfdlabs.geojsonld"
    assert read_features(path)[0]["properties"]["data_3c_mid"] == 800  # absolute, not +250


def test_era5_comparison_of_gfdl_is_era5gfdl(fake_store, fake_era5, default_paths):
    # A day count: the ERA5 temperature files are Kelvin, which would muddy the arithmetic.
    fake_store("days-above-35c", 30.0, model=Model.MPI)
    fake_store("days-above-35c", 25.0, model=Model.GFDL)
    fake_era5("days-above-35c", {0.5: 24.0, 1.0: 24.5})
    path, _, _ = build_era5_v4_diff("days-above-35c", model=Model.GFDL)
    assert path.name == "40105-era5gfdl.geojsonld"
    props = read_features(path)[0]["properties"]
    assert (props["data_baseline_mid"], props["data_1c_mid"]) == (1.0, 0.5)


def test_a_missing_gfdl_store_is_file_not_found(fake_store, tmp_path):
    fake_store(TEMP, 10.0, model=Model.MPI)
    with pytest.raises(FileNotFoundError, match="GFDL-ESM4"):
        build(TEMP, tmp_path / "out.geojsonld", model=Model.GFDL)


# --- GFDL - MPI --------------------------------------------------------------------------------


def test_sign_is_gfdl_minus_mpi(compare):
    [feature], _, coverage = compare("gfdlmpi", TEMP, 15.4, 15.0)
    assert all(v == pytest.approx(0.4) for v in feature["properties"].values())
    assert (coverage.both, coverage.ours_only, coverage.theirs_only) == (1, 0, 0)


def test_change_map_compares_baselines_then_changes(compare):
    # MPI gets wetter (+40 by 3 °C); GFDL starts wetter and gets drier (-10).
    gfdl = {wl: 1010.0 - 4 * (wl - 0.5) for wl in WARMING_LEVELS}
    mpi = {wl: 1000.0 + 16 * (wl - 0.5) for wl in WARMING_LEVELS}
    [feature], _, _ = compare("gfdlmpi", PRECIP, gfdl, mpi)
    props = feature["properties"]
    assert props["data_baseline_mid"] == 10.0  # present-day climates: 1010 - 1000
    assert props["data_3c_mid"] == -50.0  # projected changes: -10 - (+40)


def test_a_transformed_indicator_is_compared_in_the_published_unit(compare):
    # Stores hold a 0-1 fraction; the map is 0-100, so 0.45 - 0.40 must read 5, not 0.05.
    [feature], _, _ = compare("gfdlmpi", "probability-of-drought", 0.45, 0.40)
    assert all(v == pytest.approx(5.0) for v in feature["properties"].values())


def test_cells_only_one_model_has_are_not_emitted(compare):
    [feature], n, coverage = compare("gfdlmpi", TEMP, 15.4, 15.0, ours_only=True)
    assert (n, coverage.both, coverage.ours_only) == (1, 1, 1)


def test_coarse_rung_is_the_mean_of_the_native_differences(fake_store, tmp_path):
    lat, lon = (89.8, 89.7), (-179.8, -179.7)
    # The cell MPI lacks would pull the mean to 2.5 if it were counted.
    fake_store(TEMP, [[12.0, 12.0], [12.0, 14.0]], lat=lat, lon=lon, model=Model.GFDL)
    fake_store(TEMP, [[10.0, 10.0], [10.0, np.nan]], lat=lat, lon=lon, model=Model.MPI)

    path, n, coverage = build_gfdl_diff(TEMP, tmp_path / "out.geojsonld", factor=2)

    assert (n, coverage.both, coverage.ours_only) == (1, 3, 1)
    assert read_features(path)[0]["properties"]["data_1c_mid"] == pytest.approx(2.0)


def test_a_missing_mpi_store_is_file_not_found(fake_store, tmp_path):
    fake_store(TEMP, 10.0, model=Model.GFDL)
    with pytest.raises(FileNotFoundError, match="MPI-ESM1-2-HR"):
        build_gfdl_diff(TEMP, tmp_path / "out.geojsonld")


def test_stores_on_different_grids_are_refused(fake_store, tmp_path):
    fake_store(TEMP, 10.0, model=Model.GFDL)
    fake_store(TEMP, 10.0, lon=(-179.7, -179.6), model=Model.MPI)
    with pytest.raises(ValueError, match="grids differ"):
        build_gfdl_diff(TEMP, tmp_path / "out.geojsonld")


# --- GFDL - v3 ---------------------------------------------------------------------------------


def test_v3_comparison_of_gfdl_is_gfdlv3_and_reads_the_gfdl_store(
    fake_store, live_export, default_paths
):
    fake_store(TEMP, 15.0, model=Model.MPI)
    fake_store(TEMP, 15.6, model=Model.GFDL)
    ind = require(TEMP)
    live_export(ind.live_id, [(89.8, -179.8, all_props(ind, 15.0))])

    mpi_path, _, _ = build_diff(TEMP)
    gfdl_path, _, _ = build_diff(TEMP, model=Model.GFDL)

    assert (mpi_path.name, gfdl_path.name) == ("40101-diff.geojsonld", "40101-gfdlv3.geojsonld")
    assert read_features(mpi_path)[0]["properties"]["data_1c_mid"] == 0.0
    assert read_features(gfdl_path)[0]["properties"]["data_1c_mid"] == pytest.approx(0.6)


def test_sign_is_gfdl_minus_v3(compare):
    [feature], _, coverage = compare("gfdlv3", TEMP, 15.4, 15.0)
    assert all(v == pytest.approx(0.4) for v in feature["properties"].values())
    assert (coverage.both, coverage.ours_only, coverage.theirs_only) == (1, 0, 0)


def test_gfdl_v3_change_map_compares_baselines_then_changes(compare):
    # GFDL: absolute 100 rising 10 a level. Live: an absolute baseline of 90, then changes of +4.
    gfdl = {wl: 100.0 + 20 * (wl - 0.5) for wl in WARMING_LEVELS}
    live = dict.fromkeys(WARMING_LEVELS, 4.0) | {0.5: 90.0}
    [feature], _, _ = compare("gfdlv3", PRECIP, gfdl, live)
    props = feature["properties"]
    assert props["data_baseline_mid"] == 10.0
    assert props["data_1c_mid"] == 6.0


def test_gfdl_v3_needs_the_gfdl_store_not_the_mpi_one(fake_store, live_export, tmp_path):
    fake_store(TEMP, 15.0, model=Model.MPI)
    ind = require(TEMP)
    live_export(ind.live_id, [(89.8, -179.8, all_props(ind, 15.0))])
    with pytest.raises(FileNotFoundError, match="GFDL-ESM4"):
        build_diff(TEMP, tmp_path / "out.geojsonld", model=Model.GFDL)
