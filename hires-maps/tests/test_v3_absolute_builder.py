"""Tests for `build_v3_absolute`: a live change map republished absolute, on the live 0.2° grid."""

import pytest
from conftest import LAND, all_props, read_features, ring_extent

from hires_maps.config import V3_STEP_DEG
from hires_maps.geojson import build_v3_absolute
from hires_maps.indicators import require

IND = require("total-annual-precipitation")  # 40601


def test_adds_the_absolute_baseline_back_to_every_level(live_export, tmp_path):
    # The live shape: an absolute baseline of 1000 alongside changes of +12.
    live_export(IND.live_id, [(*LAND, all_props(IND, 12.0, baseline=1000.0))])
    path, n = build_v3_absolute(IND.slug, tmp_path / "out.geojsonld")
    [feature] = read_features(path)
    props = feature["properties"]
    assert n == 1
    assert [props[f"data_{p}_mid"] for p in ("baseline", "1c", "3c")] == [1000, 1012, 1012]


def test_emits_cells_on_the_live_grid(live_export, tmp_path):
    live_export(IND.live_id, [(*LAND, all_props(IND, 5.0, baseline=100.0))])
    path, _ = build_v3_absolute(IND.slug, tmp_path / "out.geojsonld")
    w, s, e, n = ring_extent(read_features(path)[0])
    assert (e - w, n - s) == pytest.approx((V3_STEP_DEG, V3_STEP_DEG))
    assert ((w + e) / 2, (s + n) / 2) == pytest.approx(LAND[::-1])


def test_needs_a_live_export(live_export, tmp_path):
    with pytest.raises(FileNotFoundError):
        build_v3_absolute(IND.slug, tmp_path / "out.geojsonld")
