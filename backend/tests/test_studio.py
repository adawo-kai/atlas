"""Scenario Studio and Layer Manager: several people at once, history, undo, comparison, saved settings."""
import threading
import uuid

import pytest
import shapely
from conftest import ll, square


def geo(x, y, size=20):
    return shapely.geometry.mapping(ll(square(x, y, size)))


@pytest.fixture
def studio(team):
    s = team.owner.post(f"{team.base}/scenarios", {"name": "Plan"})
    return team, f"{team.base}/scenarios/{s['id']}", s


def house(p, base, x=810, name="House", **more):
    return p.post(f"{base}/changes", {"op": "add", "category": "building", "name": name, "props": {"levels": 3}, "geometry": geo(x, 810), **more})["change"]


def code(answer):
    return answer["error"]["code"]


def test_two_people_move_the_same_outline(studio):
    team, base, _ = studio
    ann, bob = team.owner, team.join("editor")
    c = house(ann, base)
    path = f"{base}/changes/{c['id']}"
    ann.call("PATCH", path, json={"geometry": geo(820, 810), "was": {"shape": c["shape"]}})
    r = bob.call("PATCH", path, 409, json={"geometry": geo(830, 810), "was": {"shape": c["shape"]}})
    assert code(r) == "changed_elsewhere" and list(r["error"]["details"]["now"]) == ["shape"]
    # Another field of the same object is not in the way.
    now = bob.call("PATCH", path, json={"name": "Tower", "was": {"name": "House"}})["change"]
    assert now["name"] == "Tower" and now["geometry"]["coordinates"][0][0] == pytest.approx(geo(820, 810)["coordinates"][0][0], abs=1e-6)
    assert now["created_by"] == "Olga" and now["updated_by"] == "Editor"
    bob.call("DELETE", f"{path}?state={c['state']}", 409)
    bob.call("DELETE", f"{path}?state={now['state']}", 204)


def test_save_restore_and_delete_see_the_same_scenario(studio):
    team, base, s = studio
    ann, bob = team.owner, team.join("planner")
    c = house(ann, base)
    seen = ann.get(base)["revision"]
    house(bob, base, 910, "Second")
    for path in ("/save", f"/restore/{s['versions'][0]['id']}", "/undo"):
        r = ann.post(base + path, {"revision": seen}, 409)
        assert code(r) == "scenario_moved" and r["error"]["details"]["by"] == "Planner"
    ann.call("DELETE", f"{base}?revision={seen}", 409)
    saved = ann.post(f"{base}/save", {"revision": ann.get(base)["revision"]}, 200)
    assert saved["versions"][0]["changes"] == 2 and saved["current"]["changes"][0]["key"] == c["key"]
    assert code(ann.post(f"{base}/save", {}, 409)) == "nothing_to_save"


def test_undo_and_redo(studio):
    team, base, _ = studio
    p = team.owner
    assert code(p.post(f"{base}/undo", {}, 409)) == "nothing_to_undo"
    c = house(p, base)
    p.call("PATCH", f"{base}/changes/{c['id']}", json={"name": "Tower", "props": {"levels": 9, "note": "why"}, "geometry": geo(830, 830)})
    states = [p.get(base)["current"]["changes"]]
    p.call("DELETE", f"{base}/changes/{p.get(base)['current']['changes'][0]['id']}", 204)
    now = p.get(base)
    assert now["current"]["changes"] == [] and now["undo"]["action"] == "reverted" and now["redo"] is None

    def facts(changes):
        return [{k: x[k] for k in ("key", "name", "props", "shape", "created_by", "created_at", "state")} for x in changes]

    back = p.post(f"{base}/undo", {}, 200)
    assert facts(back["current"]["changes"]) == facts(states[0]) and back["redo"]["action"] == "reverted"
    back = p.post(f"{base}/undo", {}, 200)
    assert facts(back["current"]["changes"]) == facts([c])
    back = p.post(f"{base}/undo", {}, 200)
    assert back["current"]["changes"] == [] and back["undo"] is None
    again = p.post(f"{base}/redo", {}, 200)
    again = p.post(f"{base}/redo", {}, 200)
    assert facts(again["current"]["changes"]) == facts(states[0])
    # A new step closes the way forward.
    house(p, base, 910, "Other")
    assert code(p.post(f"{base}/redo", {}, 409)) == "nothing_to_redo"
    assert [e["action"] for e in p.get(f"{base}/history")["items"]][:3] == ["add", "redone", "redone"]


def test_people_undo_only_their_own_steps(studio):
    team, base, _ = studio
    ann, bob = team.owner, team.join("editor")
    c = house(ann, base)
    assert code(bob.post(f"{base}/undo", {}, 409)) == "nothing_to_undo"
    bob.call("PATCH", f"{base}/changes/{c['id']}", json={"name": "Bobs"})
    assert code(ann.post(f"{base}/undo", {}, 409)) == "undo_conflict"  # Bob has built on it
    assert ann.get(base)["current"]["changes"][0]["name"] == "Bobs"
    bob.post(f"{base}/undo", {}, 200)
    assert ann.post(f"{base}/undo", {}, 200)["current"]["changes"] == []


def test_restoring_a_version_can_be_undone(studio):
    team, base, _ = studio
    p = team.owner
    house(p, base)
    v1 = p.post(f"{base}/save", {"note": "one"}, 200)["versions"][0]
    house(p, base, 910, "Second")
    out = p.post(f"{base}/restore/{v1['id']}", {}, 200)
    assert [c["name"] for c in out["current"]["changes"]] == ["House"]
    out = p.post(f"{base}/undo", {}, 200)
    assert {c["name"] for c in out["current"]["changes"]} == {"House", "Second"}
    old = p.get(f"{base}/versions/{v1['id']}")
    assert [c["name"] for c in old["changes"]] == ["House"] and old["baseline"][0]["version"] == 1


def test_original_is_kept_and_the_data_is_not_touched(studio):
    team, base, _ = studio
    p = team.owner
    f = p.get(f"{team.base}/features/search", params={"q": "B8-8"})["items"][0]
    c = p.post(f"{base}/changes", {"op": "modify", "target_id": f["id"], "props": {"levels": 5, "note": "taller"}, "geometry": geo(840, 840, 30)})["change"]
    assert c["original"]["name"] == "B8-8" and c["original"]["measures"]["area_m2"] == pytest.approx(400, rel=1e-2) and c["measures"]["area_m2"] == pytest.approx(900, rel=1e-2)
    assert c["original"]["props"]["levels"] is None and c["props"] == {"levels": "5", "note": "taller"}
    assert p.get(f"{team.base}/features/{f['id']}")["measures"]["area_m2"] == pytest.approx(400, rel=1e-2)
    p.call("PATCH", f"{base}/changes/{c['id']}", 422, json={"geometry": {"type": "Polygon", "coordinates": [[[74.57, 42.86], [74.58, 42.87], [74.58, 42.86], [74.57, 42.87], [74.57, 42.86]]]}})


def test_status(studio):
    team, base, _ = studio
    p, editor, planner = team.owner, team.join("editor"), team.join("planner")
    c = house(editor, base)
    editor.call("PATCH", base, json={"status": "review"})
    editor.call("PATCH", base, 403, json={"status": "approved"})
    assert code(planner.call("PATCH", base, 409, json={"status": "approved"})) == "save_first"
    planner.post(f"{base}/save", {}, 200)
    assert planner.call("PATCH", base, json={"status": "approved"})["status"] == "approved"
    for call in (lambda: editor.post(f"{base}/changes", {"op": "add", "category": "building", "geometry": geo(710, 710)}, 409), lambda: editor.call("PATCH", f"{base}/changes/{c['id']}", 409, json={"name": "x"}),
                 lambda: editor.call("DELETE", f"{base}/changes/{c['id']}", 409), lambda: editor.call("PATCH", base, 409, json={"name": "x"}), lambda: editor.post(f"{base}/undo", {}, 409)):
        assert code(call()) == "scenario_locked"
    editor.call("PATCH", base, 403, json={"status": "draft"})
    editor.call("DELETE", base, 403)
    p.call("PATCH", base, json={"status": "draft"})
    house(editor, base, 910)
    assert "status" in [e["action"] for e in p.get(f"{base}/history")["items"]]


def test_compare_two_scenarios(studio):
    team, base, s = studio
    p = team.owner
    same, moved = house(p, base, 810, "Same"), house(p, base, 710, "Moved")
    left = p.post(f"{base}/save", {}, 200)["versions"][0]["id"]
    other = p.post(f"{base}/duplicate", {"name": "Second plan"})
    b2 = f"{team.base}/scenarios/{other['id']}"
    changes = {c["key"]: c for c in p.get(b2)["current"]["changes"]}
    assert set(changes) == {same["key"], moved["key"]}
    p.call("PATCH", f"{b2}/changes/{changes[moved['key']]['id']}", json={"geometry": geo(720, 720)})
    house(p, b2, 610, "New")
    out = p.get(f"{team.base}/scenarios/compare", params={"left": left, "right": p.get(b2)["versions"][0]["id"]})
    assert (out["left"]["name"], out["right"]["name"]) == ("Plan", "Second plan")
    assert out["same"] == 1 and out["different"][0]["fields"] == ["shape"] and [c["name"] for c in out["only_right"]] == ["New"] and out["only_left"] == []


def test_many_writers_lose_nothing(studio):
    team, base, _ = studio
    people = [team.owner, team.join("editor"), team.join("planner")]
    before = team.owner.get(base)["revision"]
    threads = [threading.Thread(target=house, args=(p, base, 100 * i + 10, f"{n}-{i}")) for n, p in enumerate(people) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    now = team.owner.get(base)
    assert len(now["current"]["changes"]) == 12 and now["revision"] == before + 12 and len(now["versions"]) == 1


# ——— layers
def stack(p, team):
    return p.get(f"{team.base}/layers")["items"]


def test_layer_settings_of_two_people(team):
    ann, bob = team.owner, team.join("editor")
    x = next(x for x in team.add_layers() if x["category"] == "building")
    assert x["geometry"] == {"polygon": 99} and x["count"] == 99
    path = f"{team.base}/layers/{x['id']}"
    a = ann.call("PATCH", path, json={"style": {"color": "#112233"}, "min_zoom": 12, "was": {"style": x["style"], "min_zoom": 0}})
    assert a["min_zoom"] == 12 and a["revision"] == x["revision"] + 1
    r = bob.call("PATCH", path, 409, json={"style": {"color": "#445566"}, "was": {"style": x["style"]}})
    assert r["error"]["details"]["now"]["style"] == {"color": "#112233"}
    assert bob.call("PATCH", path, json={"opacity": 0.4, "was": {"opacity": x["opacity"]}})["style"] == {"color": "#112233"}
    assert code(bob.call("PATCH", path, 422, json={"max_zoom": 5})) == "zoom_range"
    bob.call("DELETE", f"{path}?revision={x['revision']}", 409)
    team.join("analyst").call("PATCH", path, 403, json={"visible": False})


def test_layer_order_of_two_people(team):
    ann, bob = team.owner, team.join("editor")
    was = [x["id"] for x in team.add_layers()]
    ann.call("PUT", f"{team.base}/layers/order", 204, json={"ids": was[::-1], "was": was})
    r = bob.call("PUT", f"{team.base}/layers/order", 409, json={"ids": [was[1], was[0], *was[2:]], "was": was})
    assert code(r) == "order_changed" and r["error"]["details"]["now"] == was[::-1]
    assert [x["id"] for x in stack(bob, team)] == was[::-1]
    ann.call("PUT", f"{team.base}/layers/order", 409, json={"ids": was[1:]})
    ann.call("PUT", f"{team.base}/layers/order", 409, json={"ids": [*was, was[0]]})


def test_layer_sets(team):
    p, base = team.owner, team.base
    first = team.add_layers()
    kept = p.post(f"{base}/layer-sets", {"name": "As it was"})
    assert code(p.post(f"{base}/layer-sets", {"name": "As it was"}, 409)) == "name_taken"
    p.call("PUT", f"{base}/layers/order", 204, json={"ids": [x["id"] for x in first[::-1]]})
    p.call("PATCH", f"{base}/layers/{first[0]['id']}", json={"visible": not first[0]["visible"], "style": {"color": "#000000"}, "name": "Other", "filter": {"kinds": ["park"]}})
    twin = p.post(f"{base}/layers/{first[1]['id']}/duplicate", {"name": "Twin"})
    p.call("DELETE", f"{base}/layers/{first[2]['id']}", 204)
    p.post(f"{base}/layer-sets/{kept['id']}/apply", {"seen": {x["id"]: x["revision"] for x in first}}, 409)
    out = p.post(f"{base}/layer-sets/{kept['id']}/apply", {"seen": {x["id"]: x["revision"] for x in stack(p, team)}}, 200)
    assert out == {"applied": len(first) - 1, "missing": [first[2]["name"]], "later": 1}
    now = stack(p, team)
    assert [x["id"] for x in now] == [x["id"] for x in first if x["id"] != first[2]["id"]] + [twin["id"]]
    keep = ("name", "style", "visible", "opacity", "filter")
    assert {k: now[0][k] for k in keep} == {k: first[0][k] for k in keep}
    copy = p.post(f"{base}/layer-sets/{kept['id']}/duplicate", {"name": "Copy"})
    p.call("PATCH", f"{base}/layer-sets/{copy['id']}", json={"name": "Renamed", "capture": True, "revision": copy["revision"]})
    p.call("PATCH", f"{base}/layer-sets/{copy['id']}", 409, json={"name": "Again", "revision": copy["revision"]})
    p.call("DELETE", f"{base}/layer-sets/{copy['id']}", 204)
    assert [x["name"] for x in p.get(f"{base}/layer-sets")["items"]] == ["As it was"]


def a_building(p, team):
    return next(x for x in p.get(f"{team.base}/datasets/{p.get(f'{team.base}/datasets')['items'][0]['id']}/features?limit=200")["items"] if x["category"] == "building")


def modified(p, base, target, name):
    return p.post(f"{base}/changes", {"op": "modify", "target_id": target, "category": "building", "name": name, "geometry": geo(810, 810)})["change"]


def test_one_object_never_has_two_changes(studio):
    team, base, _ = studio
    ann, bob = team.owner, team.join("editor")
    t = a_building(ann, team)["id"]
    modified(ann, base, t, "First")
    ann.post(f"{base}/undo", {}, 200)
    modified(ann, base, t, "Second")
    ann.post(f"{base}/undo", {}, 200)
    back = ann.post(f"{base}/redo", {}, 200)
    assert [c["name"] for c in back["current"]["changes"]] == ["Second"] and back["redo"] is None  # not the discarded first one
    assert code(ann.post(f"{base}/redo", {}, 409)) == "nothing_to_redo"
    # Ann takes her change back, Bob changes the same object, Ann wants hers again.
    ann.call("DELETE", f"{base}/changes/{back['current']['changes'][0]['id']}", 204)
    modified(bob, base, t, "Bobs")
    assert code(ann.post(f"{base}/undo", {}, 409)) == "undo_conflict"
    assert [c["name"] for c in ann.get(base)["current"]["changes"]] == ["Bobs"]


def test_a_discarded_step_does_not_come_back(studio):
    team, base, _ = studio
    p = team.owner
    c = house(p, base)
    for name in ("One", "Two"):
        p.call("PATCH", f"{base}/changes/{c['id']}", json={"name": name})
        p.post(f"{base}/undo", {}, 200)
    out = p.post(f"{base}/redo", {}, 200)
    assert out["current"]["changes"][0]["name"] == "Two" and out["redo"] is None


def test_drafts_follow_a_correction_and_the_way_back(studio):
    from sqlalchemy import text

    from atlas.db import new_session
    from atlas.geo.effective import load_state, materialize
    from atlas.jobs import run_pending_jobs
    from atlas.models import Workspace
    team, base, s = studio
    p = team.owner
    d = p.get(f"{team.base}/datasets")["items"][0]["id"]
    with new_session() as db:
        db.execute(text("update features set name = '  Two   spaces ' where id = (select id from features where version_id = (select active_version_id from datasets where id = :d) and category = 'park' limit 1)"), {"d": d})
        db.commit()
    t = a_building(p, team)["id"]
    modified(p, base, t, "Taller")
    saved = p.post(f"{base}/save", {"note": "one"}, 200)["versions"][0]["id"]
    p.call("PATCH", f"{base}/changes/{p.get(base)['current']['changes'][0]['id']}", json={"name": "Tallest"})
    other = p.post(f"{team.base}/scenarios", {"name": "Second"})["id"]
    modified(p, f"{team.base}/scenarios/{other}", t, "Lower")
    p.post(f"{team.base}/scenarios/{other}/undo", {}, 200)

    def buildings(version):
        with new_session() as db:
            ws = db.get(Workspace, uuid.UUID(team.ws))
            return materialize(db, load_state(db, ws, version and uuid.UUID(version)), "eff_t", ["building"])
    n = buildings(None)
    old = p.get(f"{team.base}/datasets/{d}")["versions"][0]["id"]
    p.post(f"{team.base}/quality", {}, 202)
    run_pending_jobs(("quality",))
    report = p.get(f"{team.base}/quality")["items"][0]["report"]["id"]
    p.post(f"{team.base}/quality/{report}/correct", {"codes": ["untidy_name"]}, 202)
    run_pending_jobs(("correction", "quality"))
    now = p.get(base)["current"]
    assert now["missing_targets"] == 0 and now["changes"][0]["target_id"] != t and buildings(now["id"]) == n == buildings(saved)
    assert p.get(f"{base}/versions/{saved}")["missing_targets"] == 0  # it keeps the data it was built on
    # What was undone before the correction can still be done again, and a draft from the old saved version finds the present objects.
    again = p.post(f"{team.base}/scenarios/{other}/redo", {}, 200)["current"]
    assert again["missing_targets"] == 0 and buildings(again["id"]) == n
    assert p.post(f"{base}/restore/{saved}", {}, 200)["current"]["missing_targets"] == 0
    copy = p.post(f"{base}/duplicate", {"name": "Copy", "version_id": saved})["id"]
    assert p.get(f"{team.base}/scenarios/{copy}")["current"]["missing_targets"] == 0
    # The way back: the drafts return with the data, and the same correction is not made twice.
    p.post(f"{team.base}/datasets/{d}/activate", {"version_id": old}, 200)
    now = p.get(base)["current"]
    assert now["missing_targets"] == 0 and now["changes"][0]["target_id"] == t and buildings(now["id"]) == n
    assert code(p.post(f"{team.base}/quality/{report}/correct", {"codes": ["untidy_name"]}, 409)) == "correction_exists"


def test_a_change_without_its_object_counts_nothing(studio):
    from sqlalchemy import text

    from atlas.db import new_session
    from atlas.geo.effective import load_state, materialize
    from atlas.models import Workspace
    team, base, _ = studio
    p = team.owner
    modified(p, base, a_building(p, team)["id"], "Taller")
    v = uuid.UUID(p.get(base)["current"]["id"])
    with new_session() as db:
        ws = db.get(Workspace, uuid.UUID(team.ws))
        n = materialize(db, load_state(db, ws), "eff_a", ["building"])
        db.execute(text("update scenario_changes set target_ref = gen_random_uuid() where version_id = :v"), {"v": v})  # as after an import of other data
        assert materialize(db, load_state(db, ws, v), "eff_b", ["building"]) == n


def test_a_saved_scenario_keeps_its_drawn_object(studio):
    team, base, _ = studio
    p = team.owner
    f = p.post(f"{team.base}/features", {"category": "building", "name": "Drawn", "geometry": geo(810, 810)})["id"]
    p.post(f"{base}/changes", {"op": "remove", "target_id": f})
    saved = p.post(f"{base}/save", {"note": "one"}, 200)["versions"][0]["id"]
    for x in (850, 890):
        p.post(f"{team.base}/features", {"category": "building", "name": "More", "geometry": geo(x, 810)})
    old = p.get(f"{base}/versions/{saved}")
    assert old["missing_targets"] == 0 and old["changes"][0]["target_id"] != f
    draft = p.post(f"{base}/restore/{saved}", {}, 200)["current"]
    assert draft["missing_targets"] == 0 and draft["changes"][0]["target_id"] == f
