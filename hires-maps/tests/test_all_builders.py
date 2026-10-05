"""Contracts that hold across the builders: input validation, and comparison precision."""

import pytest
from conftest import COMPARISONS, LAND, all_props

from hires_maps.geojson import (
    build,
    build_diff,
    build_era5_map,
    build_era5_v3_diff,
    build_era5_v4_diff,
    build_v3_absolute,
)
from hires_maps.indicators import require

ALL_BUILDERS = [
    build,
    build_diff,
    build_era5_map,
    build_era5_v3_diff,
    build_era5_v4_diff,
    build_v3_absolute,
]


@pytest.mark.parametrize("builder", ALL_BUILDERS, ids=lambda b: b.__name__)
def test_an_unknown_indicator_is_a_value_error(builder, tmp_path):
    with pytest.raises(ValueError, match="unknown indicator 'not-a-map'"):
        builder("not-a-map", tmp_path / "out.geojsonld")


@pytest.mark.parametrize(
    "builder",
    [lambda slug, out: build(slug, out, absolute=True), build_v3_absolute],
    ids=["build-absolute", "build_v3_absolute"],
)
def test_an_absolute_republish_refuses_an_indicator_that_is_already_absolute(builder, tmp_path):
    with pytest.raises(ValueError, match="already published as an absolute map"):
        builder("days-above-35c", tmp_path / "out.geojsonld")


@pytest.mark.parametrize("kind", COMPARISONS)
def test_comparisons_keep_a_decimal_integer_truncation_would_erase(compare, kind):
    # A real +0.7 day disagreement must not truncate to 0 and render as agreement.
    [feature], _, _ = compare(kind, "days-above-35c", 30.7, 30.0)
    value = feature["properties"]["data_baseline_mid"]
    assert value == pytest.approx(0.7)
    assert isinstance(value, float)


@pytest.mark.parametrize("builder", [build_diff, build_v3_absolute, build_era5_v3_diff])
def test_builders_reading_the_live_export_need_every_property(
    builder, fake_store, live_export, fake_era5, tmp_path
):
    ind = require("total-annual-precipitation")
    props = all_props(ind, 1.0)
    del props["data_1c_high"]
    live_export(ind.live_id, [(*LAND, props)])
    fake_store(ind.slug, 1.0)
    fake_era5(ind.slug, {0.5: 1.0, 1.0: 1.0})
    with pytest.raises(ValueError, match=r"missing \['data_1c_high'\]"):
        builder(ind.slug, tmp_path / "out.geojsonld")
