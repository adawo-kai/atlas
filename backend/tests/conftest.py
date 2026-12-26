"""Tests run on a real PostGIS database, atlas_test. Each test makes its own organization, so they can run in parallel."""
import os
import re
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _test_url() -> str:
    if url := os.environ.get("ATLAS_TEST_DATABASE_URL"):
        return url
    line = next(x for x in (ROOT / ".env").read_text("utf-8").splitlines() if x.startswith("ATLAS_DATABASE_URL="))
    return re.sub(r"/atlas$", "/atlas_test", line.split("=", 1)[1].strip())


# Set before atlas is imported. The guard below makes sure that tests never touch the working database.
os.environ["ATLAS_DATABASE_URL"] = _test_url()
os.environ["ATLAS_ENV"] = "test"
os.environ["ATLAS_AI_PROVIDER"] = "local"
os.environ["ATLAS_SECRET_KEYS"] = "dGVzdC1rZXktdGVzdC1rZXktdGVzdC1rZXktdGVzdCE="  # only for tests
os.environ["ATLAS_BACKUP_KEY"] = "YmFja3VwLWtleS1iYWNrdXAta2V5LWJhY2t1cC1rZXk="
os.environ["ATLAS_BACKUP_DIR"] = tempfile.mkdtemp(prefix="atlas-test-backup-")
os.environ["ATLAS_BACKUP_HOURS"] = "0"
os.environ["ATLAS_STORAGE_DIR"] = tempfile.mkdtemp(prefix="atlas-test-")
assert os.environ["ATLAS_DATABASE_URL"].split("?")[0].endswith("_test")

import pytest
import shapely
from fastapi.testclient import TestClient
from geoalchemy2.shape import from_shape
from sqlalchemy import text

from atlas import jobs
from atlas.db import engine, new_session
from atlas.geo import crs
from atlas.main import app
from atlas.models import Base, Dataset, DatasetVersion, Feature, Organization, Workspace

SRID = 32643
X0, Y0 = 465000.0, 4746000.0  # south-west corner of the synthetic city, metres


def _migration_round_trip(cfg, command):
    """The newest migrations go back and forth over existing rows. A secret written before encryption is closed, and opened again on the way back."""
    from atlas import vault
    user, secret = uuid.uuid4(), "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

    def stored():
        with engine().connect() as c:
            return c.execute(text("select totp_secret from users where id = :i"), {"i": user}).scalar_one()

    engine().dispose()
    command.downgrade(cfg, "0002")
    with engine().begin() as c:
        c.execute(text("insert into users(id, email, name, password_hash, totp_secret, locale, units, timezone) values (:i, :e, 'Old', 'x', :s, 'en', 'metric', 'UTC')"), {"i": user, "e": f"{user}@example.test", "s": secret})
    engine().dispose()
    command.upgrade(cfg, "head")
    assert vault.is_sealed(stored()) and vault.reveal(stored(), f"totp:{user}") == secret
    command.downgrade(cfg, "0002")
    assert stored() == secret
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        return  # only the main process prepares the database
    import logging
    logging.getLogger("alembic").setLevel(logging.WARNING)
    from alembic.config import Config

    from alembic import command
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    command.upgrade(cfg, "head")
    empty = text("truncate " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " restart identity cascade")
    with engine().begin() as c:
        c.execute(empty)  # a test may have left secrets closed with a key that is gone
    _migration_round_trip(cfg, command)
    with engine().begin() as c:
        c.execute(empty)
    engine().dispose()


# ——— the synthetic city: 1 km x 1 km, streets every 100 m, one 20 x 20 m building in the middle of every block, a park in the south-west block
def ll(geom):
    return crs.transform(shapely.transform(geom, lambda p: p + [X0, Y0]), SRID, 4326)


def square(x, y, size):
    return shapely.box(x, y, x + size, y + size)


def city_objects() -> list[tuple]:
    out = [("park", "park", "Old park", "park/1", ll(square(0, 0, 100)))]
    out += [("building", "yes", f"B{i}-{j}", f"way/{i * 10 + j}", ll(square(40 + 100 * i, 40 + 100 * j, 20))) for i in range(10) for j in range(10) if (i, j) != (0, 0)]
    for k in range(11):
        out.append(("road", "residential", f"EW{k}", None, ll(shapely.LineString([(100 * i, 100 * k) for i in range(11)]))))
        out.append(("road", "residential", f"NS{k}", None, ll(shapely.LineString([(100 * k, 100 * i) for i in range(11)]))))
    out.append(("school", "school", "School", "node/1", ll(shapely.Point(500, 500))))
    out.append(("boundary", "district", "West", "rel/1", ll(shapely.box(0, 0, 500, 1000))))
    out.append(("boundary", "district", "East", "rel/2", ll(shapely.box(500, 0, 1000, 1000))))
    return out


def add_dataset(db, ws, name, objects, observed_on=None, dataset=None, activate=True, **meta):
    ds = dataset or Dataset(org_id=ws.org_id, workspace_id=ws.id, name=name, category="mixed", is_synthetic=True, provider="ATLAS tests", license="CC0", **meta)
    db.add(ds)
    db.flush()
    number = (db.scalar(text("select max(number) from dataset_versions where dataset_id = :d"), {"d": ds.id}) or 0) + 1
    v = DatasetVersion(dataset_id=ds.id, number=number, observed_on=observed_on, feature_count=len(objects))
    db.add(v)
    db.flush()
    db.add_all(Feature(version_id=v.id, category=c, kind=k, name=n, source_ref=r, geom=from_shape(g, 4326), props={}) for c, k, n, r, g in objects)
    if activate:
        ds.active_version_id = v.id
    db.flush()
    return ds, v


def make_city(db, org=None, objects=None):
    if org is None:
        org = Organization(name=f"org-{uuid.uuid4().hex[:8]}")
        db.add(org)
        db.flush()
    ws = Workspace(org_id=org.id, name="Grid city", city="Grid", extent=from_shape(ll(shapely.box(0, 0, 1000, 1000)).envelope, 4326), metric_srid=SRID)
    db.add(ws)
    db.flush()
    from datetime import date
    add_dataset(db, ws, "Grid", objects or city_objects(), date(2026, 1, 1))
    return ws


AREA = {"type": "polygon", "geometry": shapely.geometry.mapping(ll(shapely.box(0, 0, 1000, 1000)))}


@pytest.fixture
def db():
    s = new_session()
    yield s
    s.rollback()
    s.close()


@pytest.fixture
def city(db):
    return make_city(db)


# ——— API clients
def new_client() -> TestClient:
    n = uuid.uuid4().int
    return TestClient(app, headers={"X-Atlas-Request": "1"}, client=(f"10.{n % 250}.{n // 250 % 250}.{n // 62500 % 250}", 50000))


class Person:
    def __init__(self, name="Ann", invitation=None, email=None):
        self.http = new_client()
        self.email = email or f"{name.lower()}-{uuid.uuid4().hex[:10]}@example.test"
        self.password = uuid.uuid4().hex
        r = self.http.post("/api/v1/auth/register", json={"email": self.email, "name": name, "password": self.password, "invitation": invitation})
        assert r.status_code == 201, r.text
        self.me = r.json()

    def call(self, method, path, expect=200, **kw):
        r = self.http.request(method, f"/api/v1{path}", **kw)
        assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text[:500]}"
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r

    def get(self, path, expect=200, **kw):
        return self.call("GET", path, expect, **kw)

    def post(self, path, json=None, expect=201, **kw):
        return self.call("POST", path, expect, json=json, **kw)


def finish(job_id: str) -> str:
    """Do the work of one queued job in this process."""
    claimed = jobs.claim(only=uuid.UUID(job_id))
    assert claimed, "the job is not in the queue"
    return jobs.run_job(*claimed)


class Team:
    """An organization with an owner and a synthetic city."""

    def __init__(self):
        self.owner = Person("Olga")
        self.org = self.owner.post("/organizations", {"name": "Team " + uuid.uuid4().hex[:6]})["id"]
        with new_session() as s:
            ws = make_city(s, s.get(Organization, uuid.UUID(self.org)))
            self.ws = str(ws.id)
            s.commit()
        self.base = f"/workspaces/{self.ws}"

    def join(self, role: str) -> Person:
        email = f"{role}-{uuid.uuid4().hex[:10]}@example.test"
        inv = self.owner.post(f"/organizations/{self.org}/invitations", {"email": email, "role": role})
        return Person(role.title(), inv["token"], email)

    def add_layers(self) -> list[dict]:
        d = self.owner.get(f"{self.base}/datasets")["items"][0]
        for c in ("boundary", "park", "road", "building"):
            self.owner.post(f"{self.base}/layers", {"name": c.title(), "dataset_id": d["id"], "category": c})
        return self.owner.get(f"{self.base}/layers")["items"]

    def analyse(self, kind, params=None, version=None, who=None):
        who = who or self.owner
        run = who.post(f"{self.base}/analyses", {"kind": kind, "params": params or {}, "scenario_version_id": version}, 202)
        finish(run["job_id"])
        return who.get(f"{self.base}/analyses/{run['id']}")


@pytest.fixture
def team():
    return Team()
