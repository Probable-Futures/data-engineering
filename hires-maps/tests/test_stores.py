"""Tests for finding the warming-level Zarr stores on disk."""

import pytest

from hires_maps import stores
from hires_maps.models import Model


def test_var_name_derivation():
    assert stores.value_var("days-above-35c") == "days_above_35c"
    assert stores.value_var("average-water-balance") == "average_water_balance"


@pytest.mark.parametrize(
    ("model", "name"),
    [
        (Model.MPI, "days-above-35c_MPI-ESM1-2-HR_ww-isimip_ssp585_wls.zarr"),
        (Model.GFDL, "days-above-35c_GFDL-ESM4_ww-isimip_ssp585_wls.zarr"),
    ],
)
def test_store_path_is_the_slug_folder_holding_the_models_zarr(monkeypatch, tmp_path, model, name):
    # The bucket's layout: one folder per indicator, one store per model inside it.
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path)
    path = stores.store_path("days-above-35c", model)
    assert path.parent == tmp_path / "days-above-35c"
    assert path.name == name


def test_store_path_defaults_to_mpi():
    assert stores.store_path("days-above-35c") == stores.store_path("days-above-35c", Model.MPI)


def _store(root, slug, model):
    path = root / slug / stores.store_path(slug, model).name
    path.mkdir(parents=True)
    return path


def test_list_on_disk_returns_the_sorted_folders_holding_that_models_store(monkeypatch, tmp_path):
    for slug in ("wettest-day", "days-above-35c", "average-temperature"):
        _store(tmp_path, slug, Model.MPI)
    _store(tmp_path, "average-temperature", Model.GFDL)
    (tmp_path / "empty-folder").mkdir()  # no store yet
    (tmp_path / "notes.txt").touch()  # a file, not an indicator
    (tmp_path / ".DS_Store").mkdir()  # a dotted folder, not an indicator
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path)

    assert stores.list_on_disk() == ["average-temperature", "days-above-35c", "wettest-day"]
    assert stores.list_on_disk(Model.GFDL) == ["average-temperature"]


def test_list_on_disk_is_empty_rather_than_an_error_when_the_data_is_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path / "never-downloaded")
    assert stores.list_on_disk() == []
    assert stores.unknown_stores() == []


def test_unknown_stores_names_what_no_model_opens(monkeypatch, tmp_path):
    _store(tmp_path, "wettest-day", Model.MPI)
    _store(tmp_path, "wettest-day", Model.GFDL)
    (tmp_path / "wettest-day" / "wettest-day_IPSL-CM6A-LR_ww-isimip_ssp585_wls.zarr").mkdir()
    (tmp_path / "snowy-days").mkdir()
    (tmp_path / "snowy-days" / "wettest-day_GFDL-ESM4_ww-isimip_ssp585_wls.zarr").mkdir()
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path)

    assert stores.unknown_stores() == [
        "snowy-days/wettest-day_GFDL-ESM4_ww-isimip_ssp585_wls.zarr",  # in the wrong folder
        "wettest-day/wettest-day_IPSL-CM6A-LR_ww-isimip_ssp585_wls.zarr",  # a third model
    ]
