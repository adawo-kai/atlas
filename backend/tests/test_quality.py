"""Every rule finds exactly what was planted, a check changes nothing, a correction is a new version."""
import csv
import io
import uuid

import pytest
import shapely
from conftest import add_dataset, finish, ll, make_city, square
from sqlalchemy import func, select, text

from atlas import quality, texts
from atlas.db import new_session
from atlas.jobs import run_pending_jobs
from atlas.models import Dataset, DatasetVersion, Feature, QualityReport, Workspace


def turned(g):
    return shapely.transform(g, lambda p: p[:, ::-1])


HOUSE = ll(square(100, 100, 20))
PLANTED = [
    ("building", "yes", "Good", "way/1", HOUSE), ("building", "yes", "Good again", "way/2", HOUSE), ("building", "yes", None, "way/3", shapely.reverse(HOUSE)),  # one shape three times
    ("building", "yes", "On top", "way/4", ll(square(105, 100, 20))), ("building", "yes", "Beside", "way/5", ll(square(130, 100, 20))),
    ("building", "yes", "Crumb", "way/6", ll(square(300, 300, 1))), ("building", "yes", "Giant", "way/7", ll(square(400, 400, 500))),
    ("road", "service", "Dot", "way/8", ll(shapely.Point(10, 10))), ("school", "school", "Turned", "node/1", turned(ll(shapely.Point(500, 100)))),
    ("school", "school", "Far", "node/2", shapely.Point(10, 50)), ("school", "school", None, "node/3", ll(shapely.Point(600, 100))),
    ("park", "park", "  Two   spaces ", "node/4", ll(square(700, 100, 50))), ("park", "park", "ÐŸÐ°Ñ€Ðº", None, ll(square(800, 100, 50))), ("tree", None, None, "node/9", ll(shapely.Point(50, 50))), ("tree", None, None, "node/9", ll(shapely.Point(60, 50))),
    ("tree", "tree", "Nowhere", "node/10", shapely.from_wkt("POINT EMPTY")),
]
EXPECTED = {"same_geometry": 2, "overlapping_buildings": 3, "tiny": 1, "huge": 1, "wrong_shape": 1, "swapped_coordinates": 1, "outside_workspace": 1, "no_name": 1, "untidy_name": 1, "garbled_text": 1, "no_ref": 1,
            "repeated_ref": 2, "no_attributes": 2, "empty_geometry": 1, "unreadable_levels": 1, "no_date": 1}


@pytest.fixture
def spoiled(db):
    ws = make_city(db)
    ds, v = add_dataset(db, ws, "Spoiled", PLANTED)
    db.execute(text("""update features set props = '{"building:levels": "five"}' where version_id = :v and name = 'Beside'"""), {"v": v.id})
    return ws, ds, v


def checked(db, ws, ds):
    r = QualityReport(workspace_id=ws.id, dataset_id=ds.id, version_id=ds.active_version_id)
    db.add(r)
    db.flush()
    quality.check(db, ws, r)
    db.flush()
    return r, {x["code"]: x["count"] for x in r.summary["issues"]}


def digest(db, version_id):
    return db.scalar(text("select md5(string_agg(concat_ws('~', id, name, source_ref, ST_AsText(geom)), '|' order by id)) from features where version_id = :v"), {"v": version_id})


def test_every_rule_finds_what_was_planted(db, spoiled):
    ws, ds, v = spoiled
    before = digest(db, v.id)
    r, found = checked(db, ws, ds)
    assert found == EXPECTED
    assert r.objects == len(PLANTED) and r.status == "succeeded" and digest(db, v.id) == before
    assert r.clean in (1, 2)  # the unnamed school, and one of the two houses that lie on each other: which one is marked depends on their ids
    assert 0 < r.summary["facts"]["extent_share"] < 100  # one object far away does not make the data cover the city
    for lang in ("en", "ru"):
        assert all(texts.quality(c, lang)["title"] for c in quality.GROUPS)
    assert set(texts.QUALITY) == set(quality.GROUPS) and {c for c, x in texts.QUALITY.items() if x[2]} == set(quality.FIXES)


def test_clean_data_has_no_remarks(db, city):
    ds = db.scalar(select(Dataset).where(Dataset.workspace_id == city.id))
    r, found = checked(db, city, ds)
    assert set(found) == {"no_ref"} and r.clean == r.objects and r.errors == r.warnings == 0


def test_a_correction_is_a_new_version(db, spoiled):
    ws, ds, v = spoiled
    before = digest(db, v.id)
    r, _ = checked(db, ws, ds)
    new, done = quality.fix(db, ws, r, list(quality.FIXES), None)
    assert (done["removed"], done["moved"], done["renamed"]) == (4, 1, 1)
    assert ds.active_version_id == new.id and new.made_from == v.id and new.feature_count == len(PLANTED) - 4 and digest(db, v.id) == before
    _, after = checked(db, ws, ds)
    assert not set(after) & set(quality.FIXES)
    names = set(db.scalars(select(Feature.name).where(Feature.version_id == new.id)))
    assert "Two spaces" in names and "Good" in names and "Good again" not in names and "Far" not in names
    assert db.scalar(text("select ST_Intersects(f.geom, w.extent) from features f, workspaces w where f.version_id = :v and f.name = 'Turned' and w.id = :w"), {"v": new.id, "w": ws.id})


def test_the_center_from_the_outside(team):
    with new_session() as s:
        ws = s.get(Workspace, uuid.UUID(team.ws))
        ds, v = add_dataset(s, ws, "=Spoiled", PLANTED)
        dataset, version = str(ds.id), str(v.id)
        s.commit()
    q = f"{team.base}/quality"
    assert len(team.owner.post(q, {}, 202)["started"]) == 2
    assert team.owner.post(q, {}, 202)["started"] == []  # they are already waiting
    run_pending_jobs(("quality",))
    row = next(x for x in team.owner.get(q)["items"] if x["id"] == dataset)
    assert row["report"]["status"] == "succeeded" and not row["outdated"]
    rid = row["report"]["id"]
    full = team.owner.get(f"{q}/{rid}")
    assert {x["code"]: x["count"] for x in full["summary"]["issues"]} == {k: n for k, n in EXPECTED.items() if k != "unreadable_levels"} and full["previous"] is None
    one = team.owner.get(f"{q}/{rid}/issues?code=swapped_coordinates")["items"]
    assert [x["name"] for x in one] == ["Turned"] and one[0]["feature_id"] and one[0]["at"]
    r = team.owner.http.get(f"/api/v1{q}/{rid}/export")
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert r.status_code == 200 and rows[0]["dataset"] == "'=Spoiled" and {x["rule"] for x in rows} == set(EXPECTED) - {"unreadable_levels"}

    analyst = team.join("analyst")
    job = team.owner.post(f"{q}/{rid}/correct", {"codes": ["same_geometry", "untidy_name"]}, 202)
    assert team.owner.post(f"{q}/{rid}/correct", {"codes": ["same_geometry"]}, 409)["error"]["code"] == "correction_running"
    finish(job["id"])
    run_pending_jobs(("quality",))
    d = analyst.get(f"{team.base}/datasets/{dataset}")
    assert len(d["versions"]) == 2 and d["versions"][0]["active"] and d["versions"][0]["made_from"] == version and d["versions"][0]["corrections"]["removed"] == 2
    row = next(x for x in team.owner.get(q)["items"] if x["id"] == dataset)
    now = team.owner.get(f"{q}/{row['report']['id']}")
    assert now["previous"]["issues"]["same_geometry"] == 2 and "same_geometry" not in {x["code"] for x in now["summary"]["issues"]} and len(now["history"]) == 2
    assert team.owner.post(f"{q}/{rid}/correct", {"codes": ["same_geometry"]}, 409)["error"]["code"] == "report_outdated"
    # The way back is the earlier version.
    team.owner.post(f"{team.base}/datasets/{dataset}/activate", {"version_id": version}, 200)
    assert next(x for x in team.owner.get(q)["items"] if x["id"] == dataset)["outdated"]
    assert any(x["action"] == "dataset.corrected" for x in team.owner.get(f"/organizations/{team.org}/audit?limit=50")["items"])


def test_one_dataset_of_another_team_is_not_checked(team):
    from conftest import Team
    other = Team()
    theirs = other.owner.get(f"{other.base}/datasets")["items"][0]["id"]
    team.owner.post(f"{team.base}/quality", {"dataset_ids": [theirs]}, 404)


def test_the_history_of_checks_does_not_grow_for_ever(db, city):
    ds = db.scalar(select(Dataset).where(Dataset.workspace_id == city.id))
    db.add_all(QualityReport(workspace_id=city.id, dataset_id=ds.id, version_id=ds.active_version_id, status="succeeded") for _ in range(quality.HISTORY + 5))
    db.flush()
    quality.request(db, city, ds, None)
    assert db.scalar(select(func.count()).select_from(QualityReport).where(QualityReport.dataset_id == ds.id)) == quality.HISTORY + 1
    assert db.scalar(select(func.count()).select_from(DatasetVersion).where(DatasetVersion.dataset_id == ds.id)) == 1


def test_checks_of_drawn_objects_stay_after_the_next_drawing(team):
    p, q = team.owner, f"{team.base}/quality"
    draw = lambda x: p.post(f"{team.base}/features", {"category": "building", "name": "Drawn", "geometry": shapely.geometry.mapping(ll(square(x, 810, 20)))})  # noqa: E731
    d = draw(810)["dataset"]["id"]
    p.post(q, {"dataset_ids": [d]}, 202)
    run_pending_jobs(("quality",))
    row = next(x for x in p.get(q)["items"] if x["id"] == d)
    draw(850)
    after = next(x for x in p.get(q)["items"] if x["id"] == d)
    assert after["report"]["id"] == row["report"]["id"] and after["outdated"]
    full = p.get(f"{q}/{row['report']['id']}")
    assert full["outdated"] and full["version"] == 2 and p.http.get(f"/api/v1{q}/{row['report']['id']}/export").status_code == 200
    # A check that waits while somebody draws looks at the present objects.
    p.post(q, {"dataset_ids": [d]}, 202)
    draw(890)
    run_pending_jobs(("quality",))
    now = next(x for x in p.get(q)["items"] if x["id"] == d)
    assert now["report"]["status"] == "succeeded" and now["report"]["objects"] == 3 and not now["outdated"]


def test_a_question_does_not_wait_for_large_checks(db, city, monkeypatch):
    from atlas.reports import dataquality
    monkeypatch.setattr(dataquality, "AT_ONCE", 1)
    for _ in range(2):
        assert dataquality.current(db, city, None, wait=False) == []
    assert db.scalar(select(func.count()).select_from(QualityReport).where(QualityReport.workspace_id == city.id, QualityReport.status == "queued")) == 1  # asked for once
    assert len(dataquality.current(db, city, None)) == 1
