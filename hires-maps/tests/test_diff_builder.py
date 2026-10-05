"""Tests for `build_diff`: the new v4 data minus the currently-live v3 map, on the 0.1° grid."""

import pytest
from conftest import all_props, read_features

from hires_maps.config import WARMING_LEVELS
from hires_maps.geojson import build_diff
from hires_maps.indicators import require

SLUG = "days-above-35c"


def test_subtracts_live_from_new_at_every_property(compare):
    [feature], n, coverage = compare("diff", SLUG, 40.0, 30.0)
    for name, value in feature["properties"].items():
        assert value == 10.0, name
        assert isinstance(value, float), name
    assert (coverage.both, coverage.ours_only, coverage.theirs_only) == (1, 0, 0)


def test_change_map_compares_changes_and_absolute_baselines(compare):
    # New: absolute 100 rising 10 a level. Live: an absolute baseline of 90, then changes of +4.
    ours = {wl: 100.0 + 20 * (wl - 0.5) for wl in WARMING_LEVELS}
    theirs = dict.fromkeys(WARMING_LEVELS, 4.0) | {0.5: 90.0}
    [feature], _, _ = compare("diff", "total-annual-precipitation", ours, theirs)
    props = feature["properties"]
    assert props["data_baseline_mid"] == 10.0  # absolute vs absolute: 100 - 90
    assert props["data_1c_mid"] == 6.0  # change vs change: (110 - 100) - 4
    assert props["data_3c_mid"] == 46.0  # (150 - 100) - 4


def test_a_transformed_indicator_is_compared_in_the_published_unit(compare):
    # The store holds a 0-1 fraction; the live map is 0-100, so 0.4 must become 40 first.
    [feature], _, _ = compare("diff", "probability-of-drought", 0.4, 30.0)
    assert set(feature["properties"].values()) == {10.0}


def test_cells_the_live_map_lacks_are_not_emitted(compare):
    # The live grid's coarser coastline leaves a fringe; emitting it would read as disagreement.
    [feature], n, coverage = compare("diff", SLUG, 40.0, 30.0, ours_only=True)
    assert (n, coverage.both, coverage.ours_only) == (1, 1, 1)
    assert feature["properties"]["data_1c_mid"] == 10.0


def test_coverage_is_counted_on_the_native_grid_whatever_the_rung(
    fake_store, live_export, tmp_path
):
    # Counting after coarsening would hide coastline mismatches inside a block.
    fake_store(SLUG, [[40.0, 40.0], [40.0, 40.0]], lat=(89.8, 89.7), lon=(-179.8, -179.7))
    ind = require(SLUG)
    props = all_props(ind, 30.0)
    live_export(
        ind.live_id, [(lat, lon, props) for lat in (89.8, 89.6) for lon in (-179.8, -179.6)]
    )

    path, n, coverage = build_diff(SLUG, tmp_path / "out.geojsonld", factor=2)

    assert (coverage.both, coverage.ours_only, coverage.theirs_only) == (4, 0, 0)
    assert n == 1  # one 0.2° cell
    assert read_features(path)[0]["properties"]["data_1c_mid"] == 10.0


def test_missing_live_export_raises(compare):
    with pytest.raises(FileNotFoundError, match="no live export"):
        compare("diff", SLUG, 1.0, None)
