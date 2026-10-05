"""Sanity checks for the indicator registry: cheap guards against typos and drift."""

import pytest

from hires_maps.indicators import INDICATORS, get, require
from hires_maps.transforms import TRANSFORMS


def test_require_returns_the_registry_entry():
    assert require("days-above-35c") is get("days-above-35c")


def test_require_names_an_unknown_slug():
    assert get("not-a-map") is None
    with pytest.raises(ValueError, match="unknown indicator 'not-a-map'"):
        require("not-a-map")


def test_dry_hot_days_is_registered_for_era5_only():
    # No downscaled store; values from conf.yaml (`use_mean_for_mid: False`, a change map).
    ind = get("dry-hot-days")
    assert (ind.live_id, ind.unit, ind.mid_stat, ind.is_change) == ("40607", "days", "p50", True)
    assert ind.transform is None


def test_mid_stat_is_always_a_real_stat_axis_name():
    # `Literal["mean", "p50"]` has no runtime teeth; a typo would feed the wrong stat into `mid`.
    assert {ind.mid_stat for ind in INDICATORS.values()} <= {"mean", "p50"}


def test_every_indicator_has_live_id_and_unit():
    for ind in INDICATORS.values():
        assert ind.live_id and ind.unit, ind.slug


def test_change_maps_match_the_live_change_map_list():
    # geojson/Makefile CHANGE_MAPS_IDS, minus 40612: its export has no absolute baseline to
    # reconstruct from, and the map is already a ratio.
    changed = {ind.live_id for ind in INDICATORS.values() if ind.is_change}
    assert changed == {"40601", "40607", "40613", "40614", "40616", "40703", "40704"}
    assert "40612" not in {ind.live_id for ind in INDICATORS.values()}


def test_only_drought_and_water_balance_are_transformed():
    transformed = {ind.live_id: ind.transform for ind in INDICATORS.values() if ind.transform}
    assert transformed == {
        "40701": "pct100",  # store holds a 0-1 fraction; live map is 0-100 %
        "40702": "pct100",
        "40703": "percentile_to_z",  # store holds a percentile; live map is a SPEI z-score
    }
    assert set(transformed.values()) <= set(TRANSFORMS)


def test_the_published_heat_maps_are_untouched():
    for slug in (
        "average-temperature",
        "ten-hottest-nights",
        "days-above-32c",
        "days-above-35c",
        "frost-nights",
    ):
        ind = get(slug)
        assert not ind.is_change and ind.transform is None, slug
