"""Speed on a whole city (run it with the Python of backend/.venv):

    python scripts/big_city.py make [buildings]    an artificial city of 25 x 25 km in the TEST database, 200,000 buildings by default
    python scripts/big_city.py map                 times map tiles, lists and search
    python scripts/big_city.py work [m2 | all]     times calculations in a part of the city or in all of it
    python scripts/big_city.py new [all]           times the calculations of the second version and the check of data quality
    python scripts/big_city.py plan                adds a park in a scenario and compares it with the present state

The next run of the backend tests empties the test database again.
"""
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]

import shapely
from conftest import (  # sets the test database before atlas is loaded
    SRID,
    X0,
    Y0,
    Person,
    finish,
    ll,
    new_client,
)
from geoalchemy2.shape import from_shape
from sqlalchemy import text

from atlas.db import engine, new_session
from atlas.jobs import run_pending_jobs
from atlas.models import Dataset, DatasetVersion, Workspace

SIDE = 25_000
STATE = ROOT / ".local" / "big-city.json"

INSERT = "insert into features(id, version_id, category, kind, name, source_ref, props, origin, geom) select gen_random_uuid(), :v, {category}, {kind}, {name}, {ref}, {props}, 'imported', ST_Transform(ST_SetSRID({geom}, :srid), 4326) from {source}"
ROWS = {
    # An L-shaped house of 7 points, turned by a random angle.
    "building": dict(category="'building'", kind="'yes'", name="case when i % 50 = 0 then 'House ' || i end", ref="'way/' || i", props="case when i % 3 = 0 then jsonb_build_object('building:levels', (1 + i % 9)::text) else '{}'::jsonb end",
                     geom="ST_Translate(ST_Rotate(ST_GeomFromText('POLYGON((0 0,18 0,18 9,9 9,9 14,0 14,0 0))'), a), :x + x, :y + y)", source="(select i, random() * :side x, random() * :side y, random() * 6.28 a from generate_series(1, :n) i) q"),
    # Streets every 125 m, cut at the crossings, with a small bend in the middle.
    "road": dict(category="'road'", kind="case when r % 8 = 0 then 'primary' else 'residential' end", name="'Street ' || r", ref="null", props="'{}'::jsonb",
                 geom="case when h then ST_MakeLine(array[ST_MakePoint(:x + c * 125, :y + r * 125), ST_MakePoint(:x + c * 125 + 60, :y + r * 125 + 4), ST_MakePoint(:x + c * 125 + 125, :y + r * 125)]) else ST_MakeLine(array[ST_MakePoint(:x + r * 125, :y + c * 125), ST_MakePoint(:x + r * 125 + 4, :y + c * 125 + 60), ST_MakePoint(:x + r * 125, :y + c * 125 + 125)]) end",
                 source="generate_series(0, 200) r, generate_series(0, 199) c, (values (true), (false)) z(h)"),
    "park": dict(category="'park'", kind="'park'", name="'Park ' || i", ref="'park/' || i", props="'{}'::jsonb", geom="ST_Buffer(ST_MakePoint(:x + random() * :side, :y + random() * :side), 40 + random() * 200, 16)", source="generate_series(1, 900) i"),
    "points": dict(category="(array['school', 'healthcare', 'transit_stop', 'tree'])[1 + i % 4]", kind="'x'", name="'Place ' || i", ref="'node/' || i", props="'{}'::jsonb", geom="ST_MakePoint(:x + random() * :side, :y + random() * :side)", source="generate_series(1, 6000) i"),
    "boundary": dict(category="'boundary'", kind="'district'", name="'District ' || a || '-' || b", ref="null", props="'{}'::jsonb", geom="ST_MakeEnvelope(:x + a * 5000, :y + b * 5000, :x + a * 5000 + 5000, :y + b * 5000 + 5000)", source="generate_series(0, 4) a, generate_series(0, 4) b"),
}


def build(org_id: str, n: int) -> tuple[str, str]:
    with new_session() as s:
        s.execute(text("set local statement_timeout = 0"))
        ws = Workspace(org_id=uuid.UUID(org_id), name="Big city", city="Big", extent=from_shape(ll(shapely.box(0, 0, SIDE, SIDE)).envelope, 4326), metric_srid=SRID)
        s.add(ws)
        s.flush()
        d = Dataset(org_id=ws.org_id, workspace_id=ws.id, name="Big city", category="mixed", is_synthetic=True, provider="ATLAS tests", license="CC0")
        s.add(d)
        s.flush()
        v = DatasetVersion(dataset_id=d.id, number=1)
        s.add(v)
        s.flush()
        for key, row in ROWS.items():
            q = INSERT.format(**row)
            values = {"v": v.id, "srid": SRID, "x": X0, "y": Y0, "side": SIDE, "n": n}
            s.execute(text(q), {k: x for k, x in values.items() if f":{k}" in q})
            print(f"  {key} made", flush=True)
        v.feature_count = s.scalar(text("select count(*) from features where version_id = :v"), {"v": v.id})
        d.active_version_id = v.id
        s.flush()
        from atlas.geo.ingest import add_layers
        add_layers(s, ws, d, ["building", "road", "park", "school", "healthcare", "transit_stop", "tree", "boundary"])
        s.commit()
    with engine().connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("set statement_timeout = 0"))
        c.execute(text("vacuum analyze features"))
    return str(ws.id), str(v.id)


def timed(label, call, repeat=1):
    for i in range(repeat):
        t = time.perf_counter()
        try:
            r = call()
            note = r if isinstance(r, str) else ""
        except AssertionError as e:
            note = "FAILED " + str(e)[:200]
        print(f"{(time.perf_counter() - t) * 1000:8.0f} ms  {label}{' again' if i else ''}  {note}", flush=True)


def tiles_of(z):
    """The tile in the middle of the city."""
    import math
    lon, lat = ll(shapely.Point(SIDE / 2, SIDE / 2)).coords[0]
    n = 2**z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def make(n=200_000):
    p = Person("Load")
    org = p.post("/organizations", {"name": "Load"})["id"]
    t = time.perf_counter()
    ws, version = build(org, n)
    STATE.write_text(json.dumps({"ws": ws, "version": version, "session": p.http.cookies["atlas_session"]}))
    print(f"city of {n} buildings made in {time.perf_counter() - t:.0f} s")


class Known(Person):
    """The person who made the city, signed in by the saved session."""

    def __init__(self, session):
        self.http = new_client()
        self.http.cookies.set("atlas_session", session)


def measure(what, size="part"):
    known = json.loads(STATE.read_text())
    p, base, version = Known(known["session"]), f"/workspaces/{known['ws']}", known["version"]
    if what == "map":
        for z in (9, 10, 11, 12, 13, 14, 15):
            x, y = tiles_of(z)
            for c in ("building", "road"):
                timed(f"tile {c} z{z}", lambda: f"{len(p.get(f'{base}/tiles/{version}/{c}/{z}/{x}/{y}').content) // 1024} KB", 2)
        for path in ("/overview", "/layers", "/areas", "/datasets", "/features/search?q=House 1200", "/features/search?q=street"):
            timed(path, lambda: p.get(base + path) and None, 2)
        return
    area = {} if size == "all" else {"area": {"type": "polygon", "geometry": shapely.geometry.mapping(ll(shapely.box(10000, 10000, 13000, 13000)))}}
    if what == "new":
        def check():
            p.post(f"{base}/quality", {}, 202)
            run_pending_jobs(("quality",))
            r = p.get(f"{base}/quality")["items"][0]["report"]
            return f"{r['status']} {r['error'] or ''} {r['objects']} objects, {r['errors']} errors, {r['warnings']} warnings"
        timed("check of data quality, whole city", check)
    if what == "plan":
        def compare():
            plan = p.post(f"{base}/scenarios", {"name": f"Measured {time.time():.0f}"})
            p.post(f"{base}/scenarios/{plan['id']}/changes", {"op": "add", "category": "park", "name": "New park", "geometry": shapely.geometry.mapping(ll(shapely.box(12000, 12000, 12400, 12400)))})
            run = p.post(f"{base}/analyses", {"kind": "scenario_comparison", "params": {}, "scenario_version_id": p.get(f"{base}/scenarios/{plan['id']}")["current"]["id"]}, 202)
            finish(run["job_id"])
            r = p.get(f"{base}/analyses/{run['id']}")
            return f"{r['status']} {r.get('error') or ''}"
        timed("a park is added and compared, whole city", compare)
        return
    for kind in ("district_profile", "underserved", "detour") if what == "new" else ("building_density", "green_space", "accessibility", "network_check", "facility_coverage"):
        def go():
            run = p.post(f"{base}/analyses", {"kind": kind, "params": area | ({"category": "park"} if kind == "facility_coverage" else {})}, 202)
            finish(run["job_id"])
            r = p.get(f"{base}/analyses/{run['id']}")
            return f"{r['status']} {r.get('error') or ''}"
        timed(f"{kind}, {'whole city' if size == 'all' else '3 x 3 km'}", go)


if __name__ == "__main__":
    if sys.argv[1:2] == ["make"]:
        make(*map(int, sys.argv[2:3]))
    elif sys.argv[1:2] in (["map"], ["work"], ["new"], ["plan"]):
        measure(*sys.argv[1:3])
    else:
        sys.exit(__doc__)
