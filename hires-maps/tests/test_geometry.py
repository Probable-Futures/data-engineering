"""Tests for the square-cell polygon geometry."""

from hires_maps.geometry import cell_ring


def test_ring_is_a_closed_square_from_the_lower_left_corner():
    # lower-left, lower-right, upper-right, upper-left, back to lower-left; ±0.05 around the centre
    w, s = 35.45, 33.75
    e, n = 35.55, 33.85
    assert cell_ring(35.5, 33.8, half=0.05) == [[w, s], [e, s], [e, n], [w, n], [w, s]]


def test_coordinates_clamped_to_valid_range():
    ring = cell_ring(-179.98, -89.98, half=0.05)
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    assert min(lons) >= -180.0
    assert min(lats) >= -90.0
