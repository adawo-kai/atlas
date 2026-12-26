"""Residents, places for new services, public transport, the border of the city."""
import json

import numpy as np
import pytest
import shapely
from conftest import add_dataset, city_objects, ll, make_city, square
from sqlalchemy import text
from geoalchemy2.shape import from_shape
from test_analytics import table, values

from atlas.analytics import people, registry, sites
from atlas.errors import AtlasError
from atlas.geo.effective import load_state, resolve_area
from atlas.models import AnalysisRun, Scenario, ScenarioChange, ScenarioVersion


def with_people(db, ws, cells):
    """cells: (x, y, size, people)"""
    add_dataset(db, ws, "People", [("population", None, str(n), f"cell/{x}/{y}", ll(square(x, y, size))) for x, y, size, n in cells])
    db.execute(text("update features set props = jsonb_build_object('people', name) where category = 'population'"))


def plan(db, ws, category, shapes):
    s = Scenario(workspace_id=ws.id, name="Plan")
    db.add(s)
    db.flush()
    v = ScenarioVersion(scenario_id=s.id, number=1)
    db.add(v)
    db.flush()
    db.add_all(ScenarioChange(version_id=v.id, op="add", category=category, geom=from_shape(g, 4326)) for g in shapes)
    db.flush()
    return v.id


@pytest.fixture
def lived_in(db):
    ws = make_city(db, objects=[*city_objects(), ("healthcare", "clinic", "Clinic", "node/2", ll(shapely.Point(10, 990)))])
    with_people(db, ws, [(100 * i, 100 * j, 100, 5 + i + j) for i in range(10) for j in range(10)])
    return ws


def test_people_are_spread_by_floor_area_and_none_is_lost(db):
    homes = [("building", "house", "Small", "way/1", ll(square(10, 10, 10))), ("building", "apartments", "Tall", "way/2", ll(square(50, 50, 10))),
             ("building", "school", "School", "way/3", ll(square(70, 10, 20))), ("building", "yes", "Next", "way/4", ll(square(210, 10, 10)))]
    ws = make_city(db, objects=homes)
    db.execute(text("""update features set props = '{"building:levels": "9"}' where name = 'Tall'"""))
    with_people(db, ws, [(0, 0, 100, 100), (100, 0, 100, 7), (800, 800, 100, 3)])  # the second has no building, the third nobody near
    found = people.residents(db, load_state(db, ws))
    names = dict(db.execute(text("select id::text, name from features where category = 'building'")).all())
    lives = {names[i]: round(n, 6) for i, n in zip(found.ids, found.people)}
    assert lives == {"Small": 10, "Tall": 90, "School": 0, "Next": 7}
    assert found.total == 110 and round(found.unplaced, 6) == 3


def test_storeys_are_taken_from_similar_buildings_only_when_enough_are_known():
    kind, size = np.array(["apartments"] * 30 + ["house"] * 3), np.array([500.0] * 30 + [90.0] * 3)
    known = np.array([5.0] * 25 + [0.0] * 5 + [2.0, 0.0, 0.0])
    assert people.storeys(kind, size, known).tolist() == [5.0] * 30 + [2.0, 1.0, 1.0]


def test_access_counts_residents(db, lived_in):
    m, _ = values(db, lived_in, "facility_coverage", {"category": "school", "minutes": 5})
    assert m["people_total"] == 1400 and m["people_covered"] + m["people_uncovered"] == 1400
    m, out = values(db, lived_in, "accessibility", {"categories": ["school", "park"], "minutes": 5})
    rows = {r["category"]: r for r in table(out, "access_by_category")}
    assert m["people_total"] == 1400 and rows["school"]["people_share"] == pytest.approx(100 - rows["school"]["people_without"] / 14, abs=0.05)
    m, out = values(db, lived_in, "underserved", {"categories": ["school", "park"], "missing": 1, "minutes": 5})
    assert m["people_underserved"] == pytest.approx(sum(r["people"] for r in table(out, "underserved_zones")), abs=60)
    codes = {x["code"] for x in out["result"]["limitations"]}
    assert "population_estimate" in codes and "buildings_not_people" not in codes


def test_without_a_population_grid_nothing_is_said_about_people(db, city):
    m, out = values(db, city, "facility_coverage", {"category": "school"})
    assert not [k for k in m if k.startswith("people")] and "buildings_not_people" in {x["code"] for x in out["result"]["limitations"]}


def test_a_found_place_gives_in_a_scenario_what_was_promised(db, lived_in):
    ask = {"category": "healthcare", "minutes": 4}
    m, _ = values(db, lived_in, "site_search", {**ask, "places": 3})
    run = AnalysisRun(workspace_id=lived_in.id, kind="site_search", params={**ask, "places": 3})
    db.add(run)
    registry.perform(db, lived_in, run)
    before, _ = values(db, lived_in, "facility_coverage", ask)
    planned = plan(db, lived_in, "healthcare", [shapely.from_geojson(json.dumps(g)) for g in run.geo["sites"]])
    after, _ = values(db, lived_in, "facility_coverage", ask, planned)
    assert m["sites_found"] == 3 and m["sites_people_gain"] > 0
    assert after["people_covered"] - before["people_covered"] == pytest.approx(m["sites_people_gain"], abs=2)


def test_the_search_for_places_equals_measuring_every_place(db, lived_in, monkeypatch):
    ask = {"category": "healthcare", "minutes": 4, "places": 4}
    quick = values(db, lived_in, "site_search", ask)[1]
    monkeypatch.setattr(sites, "BATCH", 100_000)
    assert len(table(quick, "sites")) == 4 and table(quick, "sites") == table(values(db, lived_in, "site_search", ask)[1], "sites")


def test_a_person_can_turn_down_a_place_or_give_the_list(db, lived_in):
    ask = {"category": "healthcare", "minutes": 4, "places": 2}
    first, second = table(values(db, lived_in, "site_search", ask)[1], "sites")
    point = lambda row: [row["lon"], row["lat"]]  # noqa: E731
    others = table(values(db, lived_in, "site_search", {**ask, "avoid": [point(first)]})[1], "sites")
    assert others and point(first) not in [point(r) for r in others]
    m, given = values(db, lived_in, "site_search", {**ask, "places": 5, "among": [point(second)]})
    assert m["sites_found"] == 1 and point(table(given, "sites")[0]) == point(second)
    assert "sites_among_left" not in str(given["result"]["limitations"])
    m, none = values(db, lived_in, "site_search", {**ask, "among": [point(first)], "avoid": [point(first)]})
    assert m["sites_found"] == 0 and "sites_among_left" in str(none["result"]["limitations"])


def test_a_bus_takes_people_farther(db, lived_in):
    c = ll(shapely.Point(0, 500))
    ask = {"point": [c.x, c.y], "minutes": 10, "wait_min": 1}
    with pytest.raises(AtlasError) as e:
        values(db, lived_in, "transit_reach", ask)
    assert e.value.code == "no_routes"
    planned = plan(db, lived_in, "transit_route", [ll(shapely.LineString([(0, 500), (1000, 500)]))])
    m, _ = values(db, lived_in, "transit_reach", ask, planned)
    assert m["transit_lines"] == 1 and m["people_by_transit"] > m["people_on_foot"] > 0
    slow, _ = values(db, lived_in, "transit_reach", {**ask, "wait_min": 30}, planned)
    assert slow["people_by_transit"] == slow["people_on_foot"]  # nobody waits longer than the whole trip


def test_a_bus_runs_only_the_way_its_line_is_drawn(db, lived_in):
    c = ll(shapely.Point(950, 500))
    ask = {"point": [c.x, c.y], "minutes": 10, "wait_min": 1}
    there = ll(shapely.LineString([(0, 500), (1000, 500)]))
    tag = text("""update features set props = '{"ref": "7", "oneway": "yes"}' where category = 'transit_route'""")
    add_dataset(db, lived_in, "Line out", [("transit_route", "bus", "7", "bus/7/out", there)])
    db.execute(tag)
    m, _ = values(db, lived_in, "transit_reach", ask)
    assert m["transit_lines"] == 1 and m["people_by_transit"] == m["people_on_foot"]  # this is its last stop
    add_dataset(db, lived_in, "Line back", [("transit_route", "bus", "7", "bus/7/back", there.reverse())])
    db.execute(tag)
    m, _ = values(db, lived_in, "transit_reach", ask)
    assert m["transit_lines"] == 1 and m["people_by_transit"] > m["people_on_foot"]


def test_a_line_that_passes_a_stop_twice_stops_twice():
    from atlas.analytics.transit import _stations
    out_and_back = shapely.LineString([(0, 0), (2000, 0), (2000, 5), (0, 5)])
    at = _stations(out_and_back, np.array([shapely.Point(500, 10), shapely.Point(1200, 10)], dtype=object))
    assert at == pytest.approx([500, 1200, 2805, 3505], abs=40)  # beside a cut of the line a stop may move a little


def test_the_whole_area_is_the_city_and_not_its_margin(db, city):
    whole = resolve_area(db, city, {"type": "workspace"})
    assert whole.name is None and whole.m2 > 990_000
    add_dataset(db, city, "Border", [("boundary", "city", "Whole", "rel/9", ll(shapely.box(0, 0, 1000, 950)))])
    whole = resolve_area(db, city, {"type": "workspace"})
    assert whole.name == "Whole" and whole.m2 == pytest.approx(950_000, rel=0.01)


def test_districts_are_compared_by_residents(db, lived_in):
    out = values(db, lived_in, "facility_coverage", {"category": "school", "minutes": 5})[1]
    m = {x["key"]: x["value"] for x in out["result"]["metrics"]}
    rows = table(out, "coverage_by_district")
    assert rows and set(rows[0]) == {"name", "people", "people_without", "people_share"}
    assert sum(r["people"] for r in rows) == pytest.approx(m["people_total"], abs=2)
    assert sum(r["people_without"] for r in rows) == pytest.approx(m["people_uncovered"], abs=2)


def test_large_numbers_of_a_limitation_stay_whole():
    from types import SimpleNamespace

    from atlas import texts
    from atlas.analytics.core import Env
    env = SimpleNamespace(limitations=[])
    for _ in range(2):  # a combined calculation says the same thing twice
        Env.limit(env, "population_estimate", n=1439336)
    assert len(env.limitations) == 1 and env.limitations[0]["params"]["n"] == 1439336
    assert "1,439,336 people" in texts.limitation(env.limitations[0], "en") and "1\u202f439\u202f336 человек" in texts.limitation(env.limitations[0], "ru")


@pytest.fixture
def served(db):
    """A school, a kindergarten, a pharmacy and a clinic, each in its own corner, and a school with numbers."""
    at = lambda x, y: ll(shapely.Point(x, y))  # noqa: E731
    ws = make_city(db, objects=[*[o for o in city_objects() if o[0] != "school"], ("school", "school", "School 1", "node/1", at(100, 100)), ("school", "school", "School 2", "node/2", at(110, 100)),
                                  ("school", "school", "School 3", "node/3", at(120, 100)), ("school", "kindergarten", "Garden", "node/4", at(900, 900)), ("healthcare", "pharmacy", "Pharmacy", "node/5", at(900, 100)), ("healthcare", "clinic", "Clinic", "node/6", at(100, 900))])
    db.execute(text("""update features set props = cast(case name when 'School 1' then '{"students": "300", "capacity": "200"}' else '{"students": 90, "capacity": 100}' end as jsonb) where name in ('School 1', 'School 2')"""))
    return ws


def test_a_service_is_narrower_than_its_category(db, served):
    counts = {c: values(db, served, "facility_coverage", {"category": c, "minutes": 5})[0]["facility_count"] for c in ("school", "general_school", "kindergarten", "healthcare", "clinic", "pharmacy")}
    assert counts == {"school": 4, "general_school": 3, "kindergarten": 1, "healthcare": 2, "clinic": 1, "pharmacy": 1}
    both = {r[0]: r[1] for r in values(db, served, "accessibility", {"categories": ["school", "general_school", "kindergarten"], "minutes": 5})[1]["result"]["tables"][0]["rows"]}
    assert both == {"school": 4, "general_school": 3, "kindergarten": 1}  # one object answers to both names
    with pytest.raises(AtlasError, match="no data|No data"):
        values(db, served, "facility_coverage", {"category": "family_doctor"})


def test_a_new_school_of_a_plan_is_a_school(db, served):
    before = values(db, served, "facility_coverage", {"category": "general_school", "minutes": 5})[0]
    planned = plan(db, served, "school", [ll(shapely.Point(900, 900))])  # drawn by hand: nobody has said what kind of school
    after = values(db, served, "facility_coverage", {"category": "general_school", "minutes": 5}, planned)[0]
    assert after["facility_count"] == before["facility_count"] + 1 and after["coverage_share"] > before["coverage_share"]
    assert values(db, served, "facility_coverage", {"category": "kindergarten", "minutes": 5}, planned)[0]["facility_count"] == 1
    rows = {r[0]["key"]: r for r in values(db, served, "scenario_comparison", {"minutes": 5, "categories": ["general_school", "kindergarten"]}, planned)[1]["result"]["tables"][0]["rows"]}
    assert rows["access:general_school"][3] > 0 and rows["access:kindergarten"][3] == 0


def test_school_load(db, served, city):
    m, out = values(db, served, "school_load", {})
    assert (m["schools_known"], m["pupils"], m["places_made"], m["school_load"], m["schools_over"], m["places_lacking"]) == (2, 390, 300, 130, 1, 100)
    fullest = next(t for t in out["result"]["tables"] if t["key"] == "fullest_schools")["rows"]
    assert [(r[0], r[4], r[5]) for r in fullest] == [("School 1", 150, 100), ("School 2", 90, 0)]
    assert {f["properties"]["value"] for f in out["geo"]["features"]} == {"full", "enough"}
    assert {"code": "schools_unknown", "params": {"n": 1}} in out["result"]["limitations"]
    with pytest.raises(AtlasError, match="number of pupils"):
        values(db, city, "school_load", {})
