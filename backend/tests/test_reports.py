"""Every kind of report: built, shown, exported as PDF, HTML and CSV; charts say what the tables say."""
import csv
import io
import uuid

import pytest
import shapely
from conftest import add_dataset, finish, ll, square

from atlas.db import new_session
from atlas.models import Workspace
from atlas.reports import render


def make(team, locale="en", **body):
    r = team.owner.post(f"{team.base}/reports", {"locale": locale, **body}, 202)
    assert finish(r["job_id"]) == "succeeded"
    return team.owner.get(f"{team.base}/reports/{r['id']}")


def export(team, report, fmt):
    r = team.owner.http.get(f"/api/v1{team.base}/reports/{report['id']}/export/{fmt}")
    assert r.status_code == 200, r.text[:300]
    return r


def plan(team, name, x):
    s = team.owner.post(f"{team.base}/scenarios", {"name": name})
    team.owner.post(f"{team.base}/scenarios/{s['id']}/changes", {"op": "add", "category": "park", "name": name, "geometry": shapely.geometry.mapping(ll(square(x, 810, 90)))})
    return s["versions"][0]["id"]


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_districts(team, locale):
    r = make(team, locale, kind="districts")
    v = r["view"]
    assert len(v["sections"]) == 2 and v["summary"] and v["sources"]
    profile = v["sections"][0]
    assert profile["charts"] and all(len(c["rows"]) >= 2 for c in profile["charts"])
    table = profile["tables"][0]
    for c in profile["charts"]:
        i = [x["label"] for x in table["columns"]].index(c["title"])
        assert {x["label"]: x["text"] for x in c["rows"]} == {row[0]: row[i] for row in table["rows"] if row[i] != "—"}
        assert max(x["share"] for x in c["rows"]) == 100
    assert export(team, r, "pdf").content.startswith(b"%PDF")
    html = export(team, r, "html").text
    assert 'class="bars"' in html and profile["charts"][0]["title"] in html


def test_two_scenarios(team):
    a, b = plan(team, "Park west", 100), plan(team, "Park east", 800)
    p = f"{team.base}/reports"
    assert team.owner.post(p, {"kind": "plans", "scenario_version_id": a}, 422)["error"]["code"] == "same_scenario"
    assert team.owner.post(p, {"kind": "plans", "scenario_version_id": a, "other": a}, 422)["error"]["code"] == "same_scenario"
    team.owner.post(p, {"kind": "plans", "scenario_version_id": a, "other": str(uuid.uuid4())}, 404)
    r = make(team, kind="plans", scenario_version_id=a, other=b)
    assert r["view"]["scenario_text"] == "Park west, version 1; Park east, version 1"
    html = export(team, r, "html").text
    assert "Park west" in html and "Park east" in html and "not a forecast" in html
    assert export(team, r, "pdf").content.startswith(b"%PDF")


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_data_quality(team, locale):
    house = ll(square(300, 300, 20))
    with new_session() as s:
        add_dataset(s, s.get(Workspace, uuid.UUID(team.ws)), "=Twice", [("building", "yes", "A", "1", house), ("building", "yes", "B", "2", house)])
        s.commit()
    r = make(team, locale, kind="data_quality")
    v = r["view"]
    s = v["sections"][0]
    assert sorted(x["name"] for x in v["sources"]) == ["=Twice", "Grid"] and s["metrics"][0]["value"] == "2" and s["map"] is None
    assert [row for row in s["tables"][1]["rows"] if row[1] == "=Twice" and row[3] == "1"]
    assert any("=Twice" in x for x in v["summary"]) and len(v["limitations"]) == 2
    assert export(team, r, "pdf").content.startswith(b"%PDF") and "=Twice" in export(team, r, "html").text
    rows = list(csv.DictReader(io.StringIO(export(team, r, "csv").text.lstrip("\ufeff"))))
    twice = next(x for x in rows if x["rule"] == "same_geometry")
    assert twice["dataset"] == "'=Twice" and twice["objects"] == "2" and twice["without_remarks"] == "1" and twice["count"] == "1"
    assert team.owner.get(f"{team.base}/reports/{r['id']}/export/geojson", 422)["error"]["code"] == "report_without_map"


def test_the_quality_report_knows_an_edited_source(team):
    d = team.owner.get(f"{team.base}/datasets")["items"][0]
    first = make(team, kind="data_quality")
    team.owner.call("PATCH", f"{team.base}/datasets/{d['id']}", 200, json={"license": None})
    again = make(team, kind="data_quality")
    assert not any("licence" in x for x in first["view"]["summary"]) and any("licence" in x for x in again["view"]["summary"])


def test_bars_only_for_what_can_be_compared():
    metric = lambda key, unit: {"key": key, "unit": unit, "label": key}  # noqa: E731
    columns = [{"key": "metric", "label": "m"}, {"key": "Now", "label": "Now"}, {"key": "Plan", "label": "Plan"}, {"key": "difference", "label": "d"}, {"key": "change_pct", "label": "c"}]
    t = {"key": "scenario_comparison", "columns": columns, "rows": [[metric("green", "pct"), 10, 20, 10, 100], [metric("same", "pct"), 30, 30, 0, 0], [metric("houses", "count"), 5, 6, 1, 20], [metric("gone", "pct"), None, 4, None, None]]}
    found = render.charts(t, "en")
    assert [c["title"] for c in found] == ["green"] and [x["share"] for x in found[0]["rows"]] == [50, 100]


def test_a_wide_table_is_continued_below():
    t = {"title": "T", "columns": [{"label": str(i), "number": i > 0} for i in range(10)], "rows": [[str(i) for i in range(10)]]}
    parts = render._narrow(t)
    assert [p["title"] for p in parts] == ["T", None] and all(len(p["columns"]) <= 7 and p["columns"][0]["label"] == "0" for p in parts)
    assert [c["label"] for p in parts for c in p["columns"][1:]] == [str(i) for i in range(1, 10)]


def test_every_word_of_a_result_is_translated():
    """A key without a text is shown as it is, which nobody notices until it is printed."""
    import re
    from pathlib import Path

    from atlas import texts
    code = "\n".join(p.read_text(encoding="utf-8") for p in (Path(texts.__file__).parent / "analytics").glob("*.py"))
    for call, words in (("assume", texts.ASSUMPTIONS), ("limit", texts.LIMITATIONS), ("complete", texts.COMPLETENESS), ("metric", texts.METRICS), ("table", texts.TABLES)):
        used = set(re.findall(rf'env\.{call}\("([a-z_]+)"', code))
        assert used and used <= set(words), (call, used - set(words))
