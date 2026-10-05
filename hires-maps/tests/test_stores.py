"""Tests for finding the warming-level Zarr stores on disk."""

from hires_maps import stores
from hires_maps.config import STORE_SUFFIX


def test_var_name_derivation():
    assert stores.value_var("days-above-35c") == "days_above_35c"
    assert stores.value_var("average-water-balance") == "average_water_balance"


def test_store_path_is_the_slug_folder_holding_the_suffixed_zarr(monkeypatch, tmp_path):
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path)
    path = stores.store_path("days-above-35c")
    assert path.parent == tmp_path / "days-above-35c"
    assert path.name == f"days-above-35c_{STORE_SUFFIX}"


def test_list_on_disk_returns_sorted_indicator_folders(monkeypatch, tmp_path):
    for name in ("wettest-day", "days-above-35c", "average-temperature"):
        (tmp_path / name).mkdir()
    (tmp_path / "notes.txt").touch()  # a file, not an indicator
    (tmp_path / ".DS_Store").mkdir()  # a dotted folder, not an indicator
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path)

    assert stores.list_on_disk() == ["average-temperature", "days-above-35c", "wettest-day"]


def test_list_on_disk_is_empty_rather_than_an_error_when_the_data_is_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(stores, "WL_ROOT", tmp_path / "never-downloaded")
    assert stores.list_on_disk() == []
