"""Results on the synthetic city are compared with numbers worked out by hand."""
import math
import uuid
from datetime import UTC, date, datetime

import pytest
import shapely
from conftest import AREA, add_dataset, city_objects, ll, make_city, square
from geoalchemy2.shape import from_shape
from sqlalchemy import select, text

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
    assert d["access:general_school"][2] == pytest.approx(0, abs=1.5)
    assert any(x["code"] == "hypothetical" for x in out["result"]["limitations"])
    assert values(db, city, "building_density")[0] == before  # the present state is untouched


@pytest.mark.parametrize("category", ["building", "road", "path", "park", "green", "water", "landuse", "school", "healthcare", "transit_stop", "tree", "public_space"])
def test_work_shared_by_both_sides_gives_the_same_result(db, city, monkeypatch, category):
    """A comparison calculates once what the scenario does not touch. Without this shortcut every figure and every cell must be the same."""
    from atlas.analytics import core
    from atlas.geo import network
    shape = shapely.LineString([(505, 0), (505, 1000)]) if category in ("road", "path") else shapely.Point(700, 710) if category in ("school", "healthcare", "transit_stop", "tree") else shapely.box(610, 610, 720, 720)
    plans = [scenario(db, city, [("add", category, shape, None)]), scenario(db, city, [("add", "park", square(900, 900, 90), None)]),
             # An object of the data is turned into one of another category: both categories are touched.
             scenario(db, city, [("modify", category, shape, building(db, city, "B6-6"))])]
    tasks = [("scenario_comparison", {}, v) for v in plans] + [("plans_comparison", {"other": str(plans[1])}, plans[0])]
    params = {"minutes": 5, "categories": ["school", "park", "healthcare", "transit_stop", "public_space"]}
    quick = [execute(db, city, kind, params | more, v) for kind, more, v in tasks]
    monkeypatch.setattr(core.Env, "once", lambda self, key, categories, work: work())
    monkeypatch.setattr(network, "fingerprint", lambda db, state, categories: (uuid.uuid4().hex, state.scenario_version and str(state.scenario_version.id)))
    for (kind, more, v), out in zip(tasks, quick):
        assert execute(db, city, kind, params | more, v) | {"duration_ms": 0} == out | {"duration_ms": 0}, kind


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


def table(out, key):
    t = next(t for t in out["result"]["tables"] if t["key"] == key)
    return [dict(zip([c["key"] for c in t["columns"]], r)) for r in t["rows"]]


def test_district_profile(db, city):
    out = execute(db, city, "district_profile", {"minutes": 5})
    rows = {r["name"]: r for r in table(out, "district_profile")}
    assert set(rows) == {"West", "East"}
    # West: 49 houses of 400 m2 and a park of 1 ha on 50 ha. East: 50 houses and no park.
    assert rows["West"]["buildings"] == 49 and rows["West"]["building_coverage"] == pytest.approx(49 * 400 / 500_000 * 100, rel=1e-3)
    assert rows["West"]["green_share"] == pytest.approx(2, rel=1e-3) and rows["East"]["green_share"] == 0
    assert rows["West"]["access_park"] > rows["East"]["access_park"]
    one = execute(db, city, "area_comparison", {"minutes": 5, "categories": ["school", "park"], "areas": [{"type": "feature", "id": str(i)} for i in db.scalars(select(Feature.id).join(Feature.__table__.metadata.tables["dataset_versions"]).join(Feature.__table__.metadata.tables["datasets"], Feature.__table__.metadata.tables["datasets"].c.active_version_id == Feature.version_id).where(Feature.__table__.metadata.tables["datasets"].c.workspace_id == city.id, Feature.name.in_(("West", "East"))).order_by(Feature.name))]})
    same = {r["metric"]["key"]: r for r in table(one, "area_comparison")}
    both = execute(db, city, "district_profile", {"minutes": 5, "categories": ["school", "park"]})
    for r in table(both, "district_profile"):  # two ways of the program to the same numbers
        assert r["access_all_share"] == pytest.approx(same["access_all_share"][r["name"]], abs=0.01) and r["building_coverage"] == pytest.approx(same["building_coverage"][r["name"]], rel=1e-6)


def test_underserved(db, city):
    p = {"categories": ["school", "park"], "minutes": 5}
    both, one = execute(db, city, "underserved", p | {"missing": 2}), execute(db, city, "underserved", p | {"missing": 1})
    n2, n1 = ({m["key"]: m["value"] for m in x["result"]["metrics"]} for x in (both, one))
    assert 0 < n2["buildings_underserved"] < n1["buildings_underserved"] <= 99
    school, _ = values(db, city, "facility_coverage", {"category": "school", "minutes": 5})
    park, _ = values(db, city, "facility_coverage", {"category": "park", "minutes": 5})
    missing = {r["category"]: r["buildings"] for r in table(both, "missing_by_category")}
    assert missing == {"school": school["buildings_uncovered"], "park": park["buildings_uncovered"]}
    assert n1["buildings_underserved"] + n2["buildings_underserved"] == sum(missing.values())  # either + both
    zones = table(one, "underserved_zones")
    assert zones and zones == sorted(zones, key=lambda z: -z["buildings"]) and {z["place"] for z in zones} <= {"West", "East"}
    with pytest.raises(AtlasError):
        execute(db, city, "underserved", p | {"missing": 3})


def test_detour(db, city):
    v, out = values(db, city, "detour", {"category": "school", "minutes": 5})
    line, _ = values(db, city, "facility_coverage", {"category": "school", "mode": "straight", "distance_m": 400})
    walk, _ = values(db, city, "facility_coverage", {"category": "school", "minutes": 5})
    assert v["coverage_straight"] == pytest.approx(line["coverage_share"]) and v["coverage_network"] == pytest.approx(walk["coverage_share"])
    assert v["buildings_only_straight"] == line["buildings_covered"] - walk["buildings_covered"] > 0
    assert 1 < v["detour_median"] < 1.9 and v["detour_p90"] >= v["detour_median"]


def test_two_scenarios(db, city):
    park, house = shapely.box(810, 810, 910, 910), building(db, city, "B5-5")
    a = scenario(db, city, [("add", "park", park, None)])
    b = scenario(db, city, [("add", "park", park, None), ("remove", "building", None, house)])
    out = execute(db, city, "plans_comparison", {"other": str(a)}, b)
    d = delta(out)
    assert d["building_count"][2] == -1 and d["park_count"] == (2, 2, 0)
    back = delta(execute(db, city, "plans_comparison", {"other": str(b)}, a))
    assert all(back[k][2] == pytest.approx(-d[k][2]) for k in d if d[k][2] is not None)
    with pytest.raises(AtlasError):
        execute(db, city, "plans_comparison", {"other": str(a)}, a)
    with pytest.raises(AtlasError):
        execute(db, city, "plans_comparison", {"other": str(a)})


@pytest.mark.parametrize("lang", ["en", "ru"])
def test_new_results_read_as_sentences(db, city, lang):
    from atlas import texts
    from atlas.ai.narrate import claims
    from atlas.models import AnalysisRun
    a = scenario(db, city, [("add", "park", shapely.box(810, 810, 910, 910), None)])
    b = scenario(db, city, [("add", "school", shapely.Point(100, 900), None)])
    for kind, params, version in (("district_profile", {}, None), ("underserved", {"minutes": 5, "missing": 1}, None), ("detour", {"minutes": 5}, None), ("plans_comparison", {"other": str(a)}, b)):
        out = execute(db, city, kind, params, version)
        run = AnalysisRun(id=uuid.uuid4(), workspace_id=city.id, kind=kind, status="succeeded", params=out["params"], result=out["result"], scenario_version_id=version)
        said = [c["text"] for c in claims(run, lang)]
        assert said and not any("—" in x or "None" in x for x in said), (kind, said)
        shown = texts.localize(out["result"], lang)
        assert all(c["label"] for t in shown["tables"] for c in t["columns"]) and all(x["text"] for x in shown["limitations"])
        assert texts.analysis(kind, lang)["method"]


def test_a_street_drawn_at_the_same_moment_stays_out_of_the_shared_network(db, city, monkeypatch):
    from atlas.geo import network
    from atlas.geo.effective import load_state
    v = scenario(db, city, [("add", "park", shapely.box(810, 810, 910, 910), None)])
    state = load_state(db, city, v)
    seen = network.fingerprint(db, state, ("road", "path"))
    db.execute(text("""insert into scenario_changes(id, version_id, op, category, kind, props, geom, warnings, key)
        select gen_random_uuid(), :v, 'add', 'road', 'residential', '{}', (select geom from features f join datasets d on d.active_version_id = f.version_id where d.workspace_id = :w and f.category = 'road' limit 1), '[]', gen_random_uuid()"""),
               {"v": v, "w": city.id})
    monkeypatch.setattr(network, "fingerprint", lambda *a: seen)  # it was read a moment before the street was added
    shared = network.load(db, state)
    monkeypatch.undo()
    network._cache.clear()
    own = network.load(db, load_state(db, city))
    assert (shared.lines, shared.length_m) == (own.lines, own.length_m) and network.load(db, state).lines == own.lines + 1


def test_two_scenarios_name_the_troubles_of_the_other(db, city):
    a = scenario(db, city, [("remove", "building", None, building(db, city, "B5-5"))])
    b = scenario(db, city, [("add", "park", shapely.box(810, 810, 910, 910), None)])
    db.execute(text("update scenario_changes set target_ref = gen_random_uuid() where version_id = :v"), {"v": a})
    out = execute(db, city, "plans_comparison", {"other": str(a)}, b)
    assert any(x["code"] == "stale_target" for x in out["result"]["limitations"]) and out["sources"]


def test_the_city_is_not_one_of_its_districts(db, city):
    add_dataset(db, city, "City", [("boundary", "city", "Whole", "rel/9", ll(shapely.box(0, 0, 1000, 950)))])
    out = execute(db, city, "district_profile", {"minutes": 5})
    assert [r[0] for r in out["result"]["tables"][0]["rows"]] == ["East", "West"]
    out = execute(db, city, "facility_coverage", {"category": "school", "minutes": 5})
    rows = next(t for t in out["result"]["tables"] if t["key"] == "coverage_by_district")["rows"]
    assert {r[0] for r in rows} == {"East", "West"}
