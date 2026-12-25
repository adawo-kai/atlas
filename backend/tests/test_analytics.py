"""Results on the synthetic city are compared with numbers worked out by hand."""
import math
from datetime import UTC, date, datetime

import pytest
import shapely
from conftest import AREA, add_dataset, city_objects, ll, make_city, square
from geoalchemy2.shape import from_shape
from sqlalchemy import select

from atlas.analytics.registry import execute
from atlas.errors import AtlasError
from atlas.models import Feature, Scenario, ScenarioChange, ScenarioVersion


def values(db, ws, kind, params=None, version=None):
    out = execute(db, ws, kind, {"area": AREA, **(params or {})} if kind not in ("area_comparison",) else params, version)
    return {m["key"]: m["value"] for m in out["result"]["metrics"]}, out


def test_building_density(db, city):
    v, out = values(db, city, "building_density")
    assert v["building_count"] == 99
    assert v["building_footprint_area"] == pytest.approx(99 * 400, rel=1e-4)
    assert v["building_coverage"] == pytest.approx(3.96, abs=0.01)
    assert v["building_median_footprint"] == pytest.approx(400, abs=0.1)
    assert out["sources"][0]["features_used"] >= 99 and out["sources"][0]["observed_on"] == "2026-01-01"
    assert any(x["code"] == "synthetic_data" for x in out["result"]["limitations"])


def test_overlapping_buildings_are_not_counted_twice(db):
    objects = [("building", "yes", None, None, ll(square(100, 100, 100))), ("building", "yes", None, None, ll(square(150, 100, 100)))]
    v, _ = values(db, make_city(db, objects=objects), "building_density")
    assert v["building_footprint_area"] == pytest.approx(15_000, rel=1e-3)


def test_green_space(db, city):
    v, _ = values(db, city, "green_space")
    assert v["green_area"] == pytest.approx(10_000, rel=1e-4)
    assert v["green_share"] == pytest.approx(1.0, abs=0.01)
    assert v["park_count"] == 1


def test_no_data_is_not_zero(db):
    ws = make_city(db, objects=[o for o in city_objects() if o[0] == "building"])
    with pytest.raises(AtlasError) as e:
        execute(db, ws, "green_space", {"area": AREA})
    assert e.value.code == "no_data"


def test_straight_line_coverage(db, city):
    """Buildings whose middle is within 260 m of the park square."""
    near = sum(math.hypot(max(0, 50 + 100 * i - 100), max(0, 50 + 100 * j - 100)) <= 260 for i in range(10) for j in range(10) if (i, j) != (0, 0))
    v, _ = values(db, city, "facility_coverage", {"category": "park", "mode": "straight", "distance_m": 260})
    assert v["buildings_total"] == 99
    assert v["buildings_covered"] == near
    assert v["coverage_share"] == pytest.approx(100 * near / 99, abs=0.01)


def test_walking_is_never_shorter_than_a_straight_line(db, city):
    walk, _ = values(db, city, "facility_coverage", {"category": "park", "minutes": 5})
    line, _ = values(db, city, "facility_coverage", {"category": "park", "mode": "straight", "distance_m": 400})
    assert 0 < walk["buildings_covered"] < line["buildings_covered"]


def test_more_time_never_reduces_coverage(db, city):
    shares = [values(db, city, "facility_coverage", {"category": "school", "minutes": m})[0]["coverage_share"] for m in (3, 6, 12, 20)]
    assert shares == sorted(shares) and shares[-1] == pytest.approx(100)


def test_route(db, city):
    a, b = (list(shapely.get_coordinates(ll(shapely.Point(p)))[0]) for p in ((0, 0), (300, 400)))
    v, out = values(db, city, "route", {"start": a, "end": b})
    assert v["network_distance"] == pytest.approx(700, abs=1)
    assert v["straight_distance"] == pytest.approx(500, abs=1)
    assert v["walking_time"] == pytest.approx(700 / 80, abs=0.05)  # 4.8 km/h = 80 m/min


def test_network_length(db, city):
    v, _ = values(db, city, "network_check")
    assert v["network_length"] == pytest.approx(22_000, rel=1e-3)


def test_area_comparison(db, city):
    ids = db.scalars(select(Feature.id).where(Feature.category == "boundary", Feature.name.in_(("West", "East"))).join(Feature.__table__.metadata.tables["dataset_versions"], isouter=False).order_by(Feature.created_at.desc()).limit(2)).all()
    out = execute(db, city, "area_comparison", {"areas": [{"type": "feature", "id": str(i)} for i in ids]})
    rows = {r[0]["key"]: r[1:] for r in out["result"]["tables"][0]["rows"]}
    assert sorted(rows["building_count"]) == [49, 50]
    assert sorted(round(x, 1) for x in rows["green_share"]) == [0.0, 2.0]


def scenario(db, ws, changes, saved=False, baseline=None):
    s = Scenario(workspace_id=ws.id, name="S")
    db.add(s)
    db.flush()
    v = ScenarioVersion(scenario_id=s.id, number=1, baseline=baseline, saved_at=datetime.now(UTC) if saved else None)
    db.add(v)
    db.flush()
    for op, category, geom, target in changes:
        db.add(ScenarioChange(version_id=v.id, op=op, category=category, geom=from_shape(ll(geom), 4326) if geom is not None else None, target_ref=target))
    db.flush()
    return v.id


def delta(out):
    return {r[0]["key"]: (r[1], r[2], r[3]) for r in out["result"]["tables"][0]["rows"]}


def building(db, ws, name):
    from atlas.models import Dataset
    return db.scalar(select(Feature.id).join(Dataset, Dataset.active_version_id == Feature.version_id).where(Dataset.workspace_id == ws.id, Feature.name == name))


def test_scenario_changes_only_what_it_should(db, city):
    sv = scenario(db, city, [("add", "park", square(900, 900, 100), None), ("remove", "building", None, building(db, city, "B9-9")), ("modify", "building", square(520, 520, 40), building(db, city, "B5-5"))])
    before, _ = values(db, city, "building_density")
    _, out = values(db, city, "scenario_comparison", {"minutes": 5}, sv)
    d = delta(out)
    assert d["building_count"] == (99, 98, -1)
    assert d["building_footprint_area"][2] == pytest.approx(-400 + (1600 - 400), abs=1)
    assert d["green_area"][2] == pytest.approx(10_000, rel=1e-3)
    assert d["park_count"] == (1, 2, 1)
    assert d["access:park"][1] > d["access:park"][0]
    assert d["access:school"][2] == pytest.approx(0, abs=1.5)
    assert any(x["code"] == "hypothetical" for x in out["result"]["limitations"])
    assert values(db, city, "building_density")[0] == before  # the present state is untouched


def test_empty_scenario_changes_nothing(db, city):
    _, out = values(db, city, "scenario_comparison", {}, scenario(db, city, []))
    assert all(not r[2] for r in delta(out).values())


def test_share_is_compared_in_points_not_percent(db, city):
    _, out = values(db, city, "scenario_comparison", {}, scenario(db, city, [("add", "park", square(900, 900, 100), None)]))
    row = next(r for r in out["result"]["tables"][0]["rows"] if r[0]["key"] == "green_share")
    assert row[3] == pytest.approx(1.0, abs=0.01) and row[4] is None


def test_saved_scenario_keeps_its_data(db, city):
    """A new import must not change the result of a saved scenario."""
    from atlas.models import Dataset
    ds = db.scalar(select(Dataset).where(Dataset.workspace_id == city.id))
    sv = scenario(db, city, [("add", "park", square(900, 900, 100), None)], True, {str(ds.id): str(ds.active_version_id)})
    first = delta(values(db, city, "scenario_comparison", {}, sv)[1])
    add_dataset(db, city, "", [o for o in city_objects() if o[2] not in ("B3-3", "B4-4")], date(2026, 6, 1), ds)
    assert values(db, city, "building_density")[0]["building_count"] == 97
    assert delta(values(db, city, "scenario_comparison", {}, sv)[1]) == first


def test_change_over_time(db, city):
    from atlas.models import Dataset, DatasetVersion
    ds = db.scalar(select(Dataset).where(Dataset.workspace_id == city.id))
    old = ds.active_version_id
    objects = [o for o in city_objects() if o[2] != "B1-1"]
    objects = [(c, k, n, r, ll(square(540, 540, 40)) if n == "B5-5" else g) for c, k, n, r, g in objects] + [("building", "yes", "new", "way/999", ll(square(110, 110, 30)))]
    _, new = add_dataset(db, city, "", objects, date(2027, 1, 1), ds)
    v, _ = values(db, city, "temporal_change", {"dataset_id": str(ds.id), "from_version": str(old), "to_version": str(new.id), "area": AREA})
    assert (v["objects_added"], v["objects_removed"]) == (1, 1)
    assert v["objects_reshaped"] == 1
    assert db.get(DatasetVersion, old) is not None


@pytest.mark.parametrize("area", [
    {"type": "polygon", "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [0.1, 0], [0.1, 0.1], [0, 0]]]}}, {"type": "polygon", "geometry": {"type": "Polygon", "coordinates": [[[74.57, 42.86], [74.58, 42.87], [74.58, 42.86], [74.57, 42.87], [74.57, 42.86]]]}}])
def test_wrong_areas_are_refused(db, city, area):
    with pytest.raises(AtlasError) as e:
        execute(db, city, "green_space", {"area": area})
    assert e.value.status == 422


def test_same_input_same_output(db, city):
    a, b = (values(db, city, "accessibility", {"minutes": 10})[1]["result"] for _ in range(2))
    assert a == b


def test_coverage_by_district_adds_up(db, city):
    from atlas.analytics.registry import execute
    out = execute(db, city, "facility_coverage", {"category": "park", "minutes": 5})["result"]
    total = {m["key"]: m["value"] for m in out["metrics"]}
    rows = next(t for t in out["tables"] if t["key"] == "coverage_by_district")["rows"]
    assert [r[0] for r in rows] == ["East", "West"]  # the park stands in the west, so the east comes first
    assert sum(r[1] for r in rows) == total["buildings_total"] and sum(r[2] for r in rows) == total["buildings_uncovered"]
    assert rows[0][3] < rows[1][3]
