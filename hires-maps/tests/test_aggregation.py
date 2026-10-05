"""Tests for moving values between grids: area-weighted block means, and parent lookup."""

import numpy as np

from hires_maps.aggregation import block_centres, block_weighted_mean, coarsen, upsample


def test_factor_one_is_identity():
    a = {"x": np.arange(8, dtype="float32").reshape(2, 4)}
    lat = np.array([1.0, 2.0])
    lon = np.array([10.0, 11.0, 12.0, 13.0])
    out, la, lo = coarsen(a, lat, lon, 1)
    assert out is a and np.array_equal(la, lat) and np.array_equal(lo, lon)


def test_block_mean_near_equator_is_plain_average():
    a = np.array([[10.0, 20.0], [30.0, 40.0]], dtype="float32")
    out = block_weighted_mean(a, np.array([0.1, 0.0]), 2)
    assert out.shape == (1, 1)
    assert abs(float(out[0, 0]) - 25.0) < 0.05


def test_nan_cells_are_ignored():
    a = np.array([[10.0, np.nan], [np.nan, 30.0]], dtype="float32")
    out = block_weighted_mean(a, np.array([0.1, 0.0]), 2)
    assert abs(float(out[0, 0]) - 20.0) < 0.05  # mean of the two finite cells


def test_all_nan_block_stays_nan():
    a = np.full((2, 2), np.nan, dtype="float32")
    assert np.isnan(block_weighted_mean(a, np.array([0.1, 0.0]), 2)[0, 0])


def test_block_centres():
    np.testing.assert_allclose(block_centres(np.array([0.0, 0.1, 0.2, 0.3]), 2), [0.05, 0.25])


def test_trim_handles_odd_dimensions():
    # 3x3 at factor 2 keeps the top-left 2x2 block; the 99s are dropped.
    a = np.array([[10.0, 20.0, 99.0], [30.0, 40.0, 99.0], [99.0, 99.0, 99.0]], dtype="float32")
    out = block_weighted_mean(a, np.array([0.2, 0.1, 0.0]), 2)
    assert out.shape == (1, 1)
    assert abs(float(out[0, 0]) - 25.0) < 0.1


def test_upsample_copies_each_fine_cells_parent():
    coarse = np.arange(6, dtype="float32").reshape(2, 3)
    out = upsample(coarse, np.array([0, 0, 1]), np.array([2, 0, 1, 1]))
    assert out.tolist() == [[2, 0, 1, 1], [2, 0, 1, 1], [5, 3, 4, 4]]


def test_upsample_turns_a_missing_parent_into_nan_not_an_edge_value():
    coarse = np.arange(4, dtype="float32").reshape(2, 2)
    out = upsample(coarse, np.array([-1, 1]), np.array([0, -1]))
    assert np.isnan(out[0]).all()  # no parent row
    assert np.isnan(out[:, 1]).all()  # no parent column
    assert out[1, 0] == coarse[1, 0]
