"""Tests for the warming-level/stat -> property-name mapping."""

from hires_maps.config import ERA5_WARMING_LEVELS
from hires_maps.indicators import get
from hires_maps.mapping import property_name, property_plan, role_stat


def test_property_names_match_live_schema():
    assert property_name("baseline", "mid") == "data_baseline_mid"
    assert property_name("1_5c", "low") == "data_1_5c_low"
    assert property_name("3c", "high") == "data_3c_high"


def test_plan_covers_every_level_and_role():
    plan = property_plan(get("days-above-35c"))
    assert len(plan) == 18  # 6 warming levels x {low, mid, high}
    assert plan[0] == ("data_baseline_low", 0.5, "p5")
    assert plan[-1] == ("data_3c_high", 3.0, "p95")


def test_an_era5_plan_omits_the_levels_era5_lacks():
    names = [name for name, _, _ in property_plan(get("days-above-35c"), ERA5_WARMING_LEVELS)]
    assert names == [
        "data_baseline_low",
        "data_baseline_mid",
        "data_baseline_high",
        "data_1c_low",
        "data_1c_mid",
        "data_1c_high",
    ]


def test_mid_stat_follows_indicator_rule():
    # heat -> mean, precip/water -> median (p50)
    assert role_stat("mid", get("days-above-35c")) == "mean"
    assert role_stat("mid", get("total-annual-precipitation")) == "p50"
    assert role_stat("low", get("days-above-35c")) == "p5"
    assert role_stat("high", get("days-above-35c")) == "p95"
