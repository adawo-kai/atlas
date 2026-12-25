"""Coordinate systems, areas, lengths, the pedestrian network."""
import numpy as np
import pytest
import shapely

from atlas.geo import crs, network


@pytest.mark.parametrize(("lon", "lat", "srid"), [(74.6, 42.87, 32643), (-74.0, 40.7, 32618), (151.2, -33.9, 32756), (5.3, 60.4, 32632), (15.6, 78.2, 32633), (180, 10, 32660), (-180, 10, 32601)])
def test_metric_zone(lon, lat, srid):
    assert crs.metric_srid_for(lon, lat) == srid


def test_metric_zone_refuses_poles():
    with pytest.raises(ValueError):
        crs.metric_srid_for(0, 88)


def test_area_and_length_survive_the_round_trip():
    square = shapely.box(465000, 4746000, 465100, 4746100)
    back = crs.transform(crs.transform(square, 32643, 4326), 4326, 32643)
    assert back.area == pytest.approx(10_000, abs=0.01)
    assert back.length == pytest.approx(400, abs=0.001)


def test_metric_length_agrees_with_the_ellipsoid():
    from pyproj import Geod
    a, b = (74.57, 42.87), (74.63, 42.87)
    true = Geod(ellps="WGS84").inv(*a, *b)[2]
    assert crs.transform(shapely.LineString([a, b]), 4326, 32643).length == pytest.approx(true, rel=5e-4)


def test_degrees_are_not_metres():
    """The mistake the metric zone exists for: at 43 degrees north Web Mercator doubles areas."""
    square = crs.transform(shapely.box(465000, 4746000, 465100, 4746100), 32643, 4326)
    assert crs.transform(square, 4326, 3857).area > 18_000


def grid(n=10, step=100):
    lines = [np.array([(0, k * step), (n * step, k * step)], float) for k in range(n + 1)] + [np.array([(k * step, 0), (k * step, n * step)], float) for k in range(n + 1)]
    return network.build(lines)


def test_route_follows_streets():
    r = grid().route((0, 0), (300, 400))
    length = r.length_m if hasattr(r, "length_m") else r[0]
    assert length == pytest.approx(700, abs=0.5)


def test_network_size():
    net = grid()
    assert net.length_m == pytest.approx(22_000, abs=1)
    assert net.connected_share == pytest.approx(1)
    assert net.components == 1


def test_separate_parts_are_counted():
    net = network.build([np.array([(0, 0), (1000, 0)], float), np.array([(0, 5000), (500, 5000)], float)])
    assert net.components == 2
    assert net.connected_share == pytest.approx(2 / 3, abs=0.01)


def test_new_path_joins_nearby_streets_and_reports_loose_ends():
    base = [np.array([(0, 0), (1000, 0)], float)]
    joined = network.build(base, [np.array([(500, 20), (500, 300)], float)])
    assert joined.connected_share == pytest.approx(1)
    loose = network.build(base, [np.array([(500, 200), (500, 300)], float)])
    assert loose.unjoined >= 1 and loose.connected_share < 1


@pytest.mark.parametrize(("kind", "props", "ok"), [("residential", {}, True), ("motorway", {}, False), ("footway", {"access": "private"}, False), ("service", {"access": "private", "foot": "yes"}, True), ("path", {"foot": "no"}, False)])
def test_walkable(kind, props, ok):
    assert network.is_walkable(kind, props) is ok
