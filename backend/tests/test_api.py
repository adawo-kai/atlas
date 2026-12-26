"""The HTTP interface: sign-in, roles, isolation between organizations, files, scenarios, reports, comments."""
import base64
import gzip
import json
import math
import time
import uuid

import pytest
import shapely
from conftest import AREA, Person, Team, finish, ll, new_client, square
from sqlalchemy import text

from atlas import admin, twofactor
from atlas.api import maps
from atlas.db import new_session
from atlas.models import Workspace

POINT = {"type": "Point", "coordinates": [74.5735, 42.8665]}


def collection(*names, geometry=None, **props):
    return json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "id": n, "properties": {"name": n, **props}, "geometry": geometry or POINT} for n in names]}).encode()


def upload(team, content=None, name="places.geojson", dataset=None, expect=202, **form):
    """Send a file; returns the answer with the job inside."""
    path = f"/datasets/{dataset}/versions" if dataset else "/datasets/import"
    data = {"observed_on": "2026-03-01", **({} if dataset else {"name": "Places", "license": "CC0", "provider": "City"}), **form}
    return team.owner.call("POST", team.base + path, expect, files={"file": (name, content or collection("a", "b"), "application/octet-stream")}, data=data)


def find(team, q):
    return team.owner.get(f"{team.base}/features/search", params={"q": q})["items"]


# ——— sign-in
def test_registration_sign_in_and_sign_out():
    p = Person()
    assert p.get("/auth/me")["user"]["email"] == p.email
    cookie = next(c for c in p.http.cookies.jar if c.name == "atlas_session")
    assert cookie.has_nonstandard_attr("HttpOnly") and cookie.get_nonstandard_attr("SameSite").lower() == "lax"
    token = p.http.cookies["atlas_session"]
    p.post("/auth/logout", {}, 204)
    p.http.cookies.set("atlas_session", token)
    p.get("/auth/me", 401)  # the server forgot the session, a copied cookie does not work
    p.http.cookies.clear()
    p.post("/auth/login", {"email": p.email, "password": "wrong-password"}, 401)
    p.post("/auth/login", {"email": p.email.upper(), "password": p.password}, 200)
    p.get("/auth/me")


def test_sign_in_does_not_reveal_who_is_registered():
    p, http = Person(), new_client()
    a = http.post("/api/v1/auth/login", json={"email": p.email, "password": "wrong-password"})
    b = http.post("/api/v1/auth/login", json={"email": "nobody-" + p.email, "password": "wrong-password"})
    assert (a.status_code, a.json()) == (b.status_code, b.json())


def test_password_guessing_is_slowed_down():
    p, http = Person(), new_client()
    codes = [http.post("/api/v1/auth/login", json={"email": p.email, "password": "wrong-password"}).status_code for _ in range(25)]
    assert codes[0] == 401 and codes[-1] == 429


def _now():
    return int(time.time()) // twofactor.STEP_S


def test_codes_follow_the_standard():
    """The test values of RFC 6238, appendix B, cut to six digits."""
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert [twofactor.code_at(secret, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)] == ["287082", "081804", "005924", "353130"]


def test_two_step_sign_in(team):
    p, elsewhere = team.owner, new_client()
    login = {"email": p.email, "password": p.password}

    def enter(status, code=None):
        return _answer(new_client().post("/api/v1/auth/login", json=login | ({"code": code} if code else {})), status)

    elsewhere.post("/api/v1/auth/login", json=login)
    p.post("/auth/two-step", {"password": "wrong-password"}, 403)
    p.post("/auth/two-step/confirm", {"code": "123456"}, 409)
    offer = p.post("/auth/two-step", {"password": p.password}, 200)
    now = _now()  # taken once: the next code may begin while the test runs
    used, later = twofactor.code_at(offer["secret"], now), twofactor.code_at(offer["secret"], now + 1)
    assert offer["secret"] in offer["uri"] and offer["qr"].startswith("data:image/svg+xml")
    enter(200)  # an offer that was not confirmed changes nothing
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(offer["secret"], now + 9)}, 403)
    codes = p.post("/auth/two-step/confirm", {"code": used}, 200)["recovery_codes"]
    assert len(set(codes)) == 10 and p.get("/auth/me")["user"]["two_step"] is True
    assert elsewhere.get("/api/v1/auth/me").status_code == 401  # other devices are signed out
    p.post("/auth/two-step", {"password": p.password}, 409)  # the secret of an account cannot be replaced from an open session

    assert enter(401)["error"]["code"] == "code_required"
    assert _answer(new_client().post("/api/v1/auth/login", json=login | {"password": "wrong-password", "code": codes[0]}), 401)["error"]["code"] == "bad_credentials"
    assert enter(401, used)["error"]["code"] == "bad_code"  # the code that turned it on was used
    enter(200, later)
    enter(401, later)  # each code works once
    enter(200, codes[0].upper())
    enter(401, codes[0])
    assert p.get("/auth/me")["user"]["recovery_left"] == 9
    with new_session() as s:
        stored = str(s.execute(text("select recovery_hashes from users where email = :e"), {"e": p.email}).scalar())
    assert not any(c in stored or c.replace("-", "") in stored for c in codes)
    p.post("/auth/two-step/off", {"password": p.password, "code": codes[0]}, 403)
    p.post("/auth/two-step/off", {"password": p.password, "code": codes[1]}, 204)
    enter(200)
    actions = {a["action"] for a in p.get(f"/organizations/{team.org}/audit")["items"]}
    assert {"user.two_step_on", "user.two_step_off"} <= actions


def _answer(response, status):
    assert response.status_code == status, response.text
    return response.json()


def test_guessing_codes_is_slowed_down():
    p = Person()
    secret = p.post("/auth/two-step", {"password": p.password}, 200)["secret"]
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(secret, _now())}, 200)

    def guess(code):
        return new_client().post("/api/v1/auth/login", json={"email": p.email, "password": p.password, "code": code}).status_code

    assert [guess("abcdef") for _ in range(9)][-1] == 401
    assert guess(twofactor.code_at(secret, _now() + 1)) == 429  # even the right code has to wait now


def test_the_server_administrator_can_turn_two_step_sign_in_off():
    p = Person()
    secret = p.post("/auth/two-step", {"password": p.password}, 200)["secret"]
    p.post("/auth/two-step/confirm", {"code": "кодкод"}, 403)  # letters outside of ASCII are a wrong code, not a failure of the server
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(secret, _now())}, 200)
    assert admin.reset_two_step(p.email.upper()) and not admin.reset_two_step("nobody-" + p.email)
    p.get("/auth/me", 401)
    p.post("/auth/login", {"email": p.email, "password": p.password}, 200)


def test_password_and_session_are_not_stored_as_text():
    p = Person()
    with new_session() as s:
        dump = str(s.execute(text("select u.password_hash, x.* from users u join user_sessions x on x.user_id = u.id where u.email = :e"), {"e": p.email}).all())
    assert p.password not in dump and p.http.cookies["atlas_session"] not in dump and "$argon2id$" in dump


@pytest.mark.parametrize(("headers", "status"), [({}, 403), ({"X-Atlas-Request": "1", "Sec-Fetch-Site": "cross-site"}, 403), ({"X-Atlas-Request": "1", "Origin": "https://evil.example"}, 403), ({"X-Atlas-Request": "1", "Origin": "http://testserver"}, 401)])
def test_requests_of_other_sites_are_refused(headers, status):
    http = new_client()
    del http.headers["X-Atlas-Request"]
    assert http.post("/api/v1/auth/login", json={"email": "a@example.test", "password": "wrong-password"}, headers=headers).status_code == status


def test_security_headers_and_error_shape():
    r = new_client().get("/api/v1/auth/me")
    assert r.status_code == 401 and set(r.json()["error"]) == {"code", "message", "details"}
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY" and "access-control-allow-origin" not in r.headers


def test_big_and_broken_bodies():
    p = Person()
    assert p.http.post("/api/v1/organizations", content=b"x" * (5 << 20), headers={"content-type": "application/json"}).status_code == 413
    assert p.http.post("/api/v1/organizations", content=(b"x" * (1 << 20) for _ in range(6)), headers={"content-type": "application/json"}).status_code == 413
    assert p.http.post("/api/v1/organizations", content=b"{", headers={"content-type": "application/json"}).status_code == 422
    assert p.post("/organizations", {"name": "A b", "surprise": 1}, 422)["error"]["code"] == "validation_error"


# ——— isolation
def test_another_organization_sees_nothing(team):
    """Every address with an id of the first organization, called by a member of another one."""
    other = Team()
    run = team.analyse("green_space")
    sc = team.owner.post(f"{team.base}/scenarios", {"name": "Plan"})
    ds = team.owner.get(f"{team.base}/datasets")["items"][0]
    f = find(team, "Old park")[0]
    spy = other.owner
    for path in ("", "/overview", "/datasets", f"/datasets/{ds['id']}", "/analyses", f"/analyses/{run['id']}", "/scenarios", f"/scenarios/{sc['id']}", "/reports", "/comments", "/jobs", "/activity", "/layers", "/features/search?q=park", "/areas", f"/features/{f['id']}", "/ai/conversations", "/ai/missions"):
        assert spy.get(team.base + path, 404)["error"]["code"] == "not_found", path
    spy.get(f"/organizations/{team.org}", 404)
    # Own workspace in the address, someone else's object in the path or in the body.
    for path in (f"/datasets/{ds['id']}", f"/analyses/{run['id']}", f"/scenarios/{sc['id']}", f"/features/{f['id']}"):
        spy.get(other.base + path, 404)
    v = sc["versions"][0]["id"]
    spy.post(f"{other.base}/analyses", {"kind": "scenario_comparison", "scenario_version_id": v}, 404)
    spy.post(f"{other.base}/analyses", {"kind": "green_space", "params": {"area": {"type": "feature", "id": f["id"]}}}, 404)
    spy.post(f"{other.base}/comments", {"subject_type": "scenario", "subject_id": sc["id"], "body": "hi"}, 404)
    mine = spy.post(f"{other.base}/scenarios", {"name": "Mine"})
    spy.post(f"{other.base}/scenarios/{mine['id']}/changes", {"op": "remove", "target_id": f["id"]}, 404)
    spy.post(f"{other.base}/scenarios/{mine['id']}/restore/{v}", {}, 404)
    v1 = ds["active_version_id"]
    spy.get(f"{other.base}/tiles/{v1}/building/14/11585/6000", 404)
    upload(other, dataset=ds["id"], expect=404)


@pytest.mark.parametrize(("role", "allowed"), [
    ("viewer", set()), ("analyst", {"analysis", "ai"}), ("editor", {"analysis", "ai", "import", "scenario"}), ("planner", {"analysis", "ai", "import", "scenario"}), ("admin", {"import", "analysis", "scenario", "ai", "invite", "delete"})])
def test_roles(team, role, allowed):
    p = team.join(role)
    p.get(f"{team.base}/overview")
    calls = {
        "import": lambda: p.http.post(f"/api/v1{team.base}/datasets/import", files={"file": ("a.geojson", collection(uuid.uuid4().hex))}, data={"name": "x", "license": "CC0"}),
        "analysis": lambda: p.http.post(f"/api/v1{team.base}/analyses", json={"kind": "green_space"}),
        "scenario": lambda: p.http.post(f"/api/v1{team.base}/scenarios", json={"name": "S"}),
        "ai": lambda: p.http.post(f"/api/v1{team.base}/ai/ask", json={"text": "What data is there?"}),
        "invite": lambda: p.http.post(f"/api/v1/organizations/{team.org}/invitations", json={"email": f"{uuid.uuid4().hex}@example.test", "role": "viewer"}),
        "delete": lambda: p.http.post(f"/api/v1{team.base}/delete", json={"name": "Grid city"}),
    }
    for name, call in calls.items():
        status = call().status_code
        assert (status < 300) if name in allowed else status == 403, (role, name, status)


def test_admin_cannot_make_an_owner(team):
    admin = team.join("admin")
    admin.post(f"/organizations/{team.org}/invitations", {"email": "x@example.test", "role": "owner"}, 422)


def test_removed_member_loses_access_at_once(team):
    p = team.join("analyst")
    member = next(m for m in team.owner.get(f"/organizations/{team.org}/members")["items"] if m["email"] == p.email)
    team.owner.call("DELETE", f"/organizations/{team.org}/members/{member['user_id']}", 204)
    p.get(f"{team.base}/overview", 404)


def test_last_owner_stays(team):
    me = team.owner.get("/auth/me")["user"]["id"]
    team.owner.call("DELETE", f"/organizations/{team.org}/members/{me}", 409)


def test_invitation_works_once_and_only_for_its_address(team):
    inv = team.owner.post(f"/organizations/{team.org}/invitations", {"email": "right@example.test", "role": "viewer"})
    r = new_client().post("/api/v1/auth/register", json={"email": f"wrong-{uuid.uuid4().hex}@example.test", "name": "W", "password": uuid.uuid4().hex, "invitation": inv["token"]})
    assert r.status_code >= 400


# ——— data
def test_import_explains_what_was_left_out(team):
    body = json.loads(collection("ok", "same"))
    body["features"].append({"type": "Feature", "properties": {}, "geometry": None})
    sent = upload(team, json.dumps(body).encode(), category="custom")
    assert finish(sent["job"]["id"]) == "succeeded"
    ds = team.owner.get(f"{team.base}/datasets/{sent['dataset_id']}")
    assert ds["license"] == "CC0" and ds["provider"] == "City"
    v = ds["versions"][0]
    assert (v["feature_count"], v["rejected_count"], v["observed_on"]) == (2, 1, "2026-03-01") and len(v["file_sha256"]) == 64
    assert team.owner.get(f"{team.base}/jobs/{sent['job']['id']}/errors")["items"][0]["code"] == "geometry_missing"
    assert len(find(team, "same")) == 1


def test_new_version_and_the_same_file_twice(team):
    first, second = collection("a"), collection("a", "b")
    sent = upload(team, first)
    finish(sent["job"]["id"])
    again = upload(team, second, dataset=sent["dataset_id"], observed_on="2026-05-01")
    finish(again["job"]["id"])
    ds = team.owner.get(f"{team.base}/datasets/{sent['dataset_id']}")
    assert [v["number"] for v in ds["versions"]] == [2, 1] and ds["versions"][0]["active"]
    assert upload(team, second, dataset=sent["dataset_id"], expect=409)["error"]["code"] == "same_file"
    team.owner.post(f"{team.base}/datasets/{sent['dataset_id']}/activate", {"version_id": ds["versions"][1]["id"]}, 200)
    assert team.owner.get(f"{team.base}/datasets/{sent['dataset_id']}")["versions"][1]["active"]


def test_broken_file_fails_and_changes_nothing(team):
    sent = upload(team, b"{broken")
    assert finish(sent["job"]["id"]) == "failed"
    shown = team.owner.get(f"{team.base}/jobs/{sent['job']['id']}")
    assert shown["error_code"] == "json_invalid" and shown["can_retry"] and "Traceback" not in json.dumps(shown)
    assert team.owner.get(f"{team.base}/datasets/{sent['dataset_id']}")["active_version_id"] is None


def test_file_name_is_only_a_label(team):
    sent = upload(team, name="../../../evil<script>.geojson")
    assert "/" not in sent["job"]["file_name"] and finish(sent["job"]["id"]) == "succeeded"


def test_sql_in_text_is_text(team):
    assert find(team, "x'); drop table features; --") == []
    assert find(team, "%%%") == []
    assert len(find(team, "Old park")) == 1


def test_drawn_object(team):
    p = team.owner
    shape = shapely.geometry.mapping(ll(square(200, 200, 100)))
    a = p.post(f"{team.base}/features", {"category": "park", "name": "Pocket park", "geometry": shape})
    p.post(f"{team.base}/features", {"category": "park", "name": "Second", "geometry": shape})
    found = find(team, "Pocket park")
    assert len(found) == 1 and p.get(f"{team.base}/features/{found[0]['id']}")["origin"] == "manual"
    assert p.get(f"{team.base}/features/{found[0]['id']}")["measures"]["area_m2"] == pytest.approx(10_000, rel=1e-3)
    p.call("DELETE", f"{team.base}/features/{found[0]['id']}", 204)
    assert not find(team, "Pocket park") and len(find(team, "Second")) == 1 and a
    p.call("DELETE", f"{team.base}/features/{find(team, 'Old park')[0]['id']}", 409)  # imported objects are not edited


def test_an_edit_does_not_replace_the_edit_of_somebody_else(team):
    p, base = team.owner, team.base
    was = {"name": "Grid city", "city": "Grid", "description": None}
    p.call("PATCH", base, json={"name": "Grid city", "city": "Grid", "description": "First", "was": was})
    # The second person still sees the old values. The field they did not touch keeps the first edit, their own field is written.
    second = p.call("PATCH", base, json={"name": "New name", "city": "Grid", "description": None, "was": was})
    assert (second["name"], second["description"]) == ("New name", "First")
    # The same field: nothing is written, and the answer says what is there now.
    r = p.call("PATCH", base, 409, json={"name": "Third name", "description": "Third", "was": was})["error"]
    assert r["code"] == "changed_elsewhere" and r["details"]["now"] == {"name": "New name", "description": "First"}
    assert p.get(base)["name"] == "New name"
    assert p.call("PATCH", base, json={"name": "Third name", "was": was | r["details"]["now"]})["name"] == "Third name"

    ds = p.get(f"{base}/datasets")["items"][0]
    p.call("PATCH", f"{base}/datasets/{ds['id']}", json={"license": "CC BY", "was": {"license": "CC0"}})
    p.call("PATCH", f"{base}/datasets/{ds['id']}", 409, json={"license": "ODbL", "was": {"license": "CC0"}})
    p.call("PATCH", f"/organizations/{team.org}", 409, json={"retention_days": 90, "was": {"retention_days": 30}})
    s = p.post(f"{base}/scenarios", {"name": "Plan"})
    p.call("PATCH", f"{base}/scenarios/{s['id']}", 409, json={"name": "Mine", "was": {"name": "Older"}})
    c = p.post(f"{base}/scenarios/{s['id']}/changes", {"op": "add", "category": "building", "name": "House", "props": {"levels": 3}, "geometry": geo(810, 810, 20)})["change"]
    change = f"{base}/scenarios/{s['id']}/changes/{c['id']}"
    seen = {"name": "House", "levels": c["props"]["levels"], "note": None}
    p.call("PATCH", change, json={"name": "House", "props": {"levels": 5}, "was": seen})
    r = p.call("PATCH", change, json={"name": "Tall house", "props": {"levels": 3, "note": "corner"}, "was": seen})["change"]
    assert (r["name"], r["props"]) == ("Tall house", {"levels": "5", "note": "corner"})
    p.call("PATCH", change, 409, json={"props": {"levels": 7}, "was": seen})


def test_slow_tiles_are_kept_and_leave_with_their_version(team, monkeypatch):
    monkeypatch.setattr(maps, "SLOW_TILE_S", -1)
    p, ds = team.owner, team.owner.get(f"{team.base}/datasets")["items"][0]
    n = 2**11
    lon, lat = shapely.get_coordinates(ll(shapely.Point(500, 500)))[0]
    x, y = int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    path = f"/api/v1{team.base}/tiles/{ds['active_version_id']}/road/11/{x}/{y}"

    def count():
        return _scalar("select count(*) from tile_cache where version_id = :v", v=ds["active_version_id"])

    first = p.http.get(path).content
    assert b"NS3" in first and count() == 1
    with new_session() as s:
        s.execute(text("update tile_cache set data = :d where version_id = :v"), {"v": ds["active_version_id"], "d": gzip.compress(b"kept")})
        s.commit()
    assert p.http.get(path).content == b"kept"
    assert Team().owner.http.get(path).status_code == 404  # a ready tile is not shown to a stranger either
    monkeypatch.setattr(maps, "TILE_RULES", maps.TILE_RULES + 1)
    assert p.http.get(path).content == first and count() == 1
    p.call("DELETE", f"{team.base}/datasets/{ds['id']}", 204)
    assert count() == 0


def _scalar(sql, **values):
    with new_session() as s:
        return s.execute(text(sql), values).scalar()


def test_map_tiles(team):
    vid = team.owner.get(f"{team.base}/datasets")["items"][0]["active_version_id"]
    import math
    lon, lat = shapely.get_coordinates(ll(shapely.Point(500, 500)))[0]
    z = 14
    x, y = int((lon + 180) / 360 * 2**z), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**z)
    r = team.owner.http.get(f"/api/v1{team.base}/tiles/{vid}/building/{z}/{x}/{y}")
    assert r.status_code == 200 and len(r.content) > 200 and "mapbox-vector-tile" in r.headers["content-type"]
    plain = team.owner.http.get(f"/api/v1{team.base}/tiles/{vid}/building/{z}/{x}/{y}", headers={"Accept-Encoding": "identity"})
    assert r.headers["content-encoding"] == "gzip" and "content-encoding" not in plain.headers and plain.content == r.content
    assert team.owner.http.get(f"/api/v1{team.base}/tiles/{vid}/building/{z}/-1/0").status_code in (404, 422)


# ——— scenario from the first change to the comparison
def geo(x, y, size):
    return shapely.geometry.mapping(ll(square(x, y, size)))


def test_scenario_lab(team):
    p, base = team.owner, f"{team.base}/scenarios"
    s = p.post(base, {"name": "New park"})
    assert p.post(f"{base}/{s['id']}/save", {}, 409)["error"]["code"] == "scenario_empty"
    c = p.post(f"{base}/{s['id']}/changes", {"op": "add", "category": "park", "name": "North park", "geometry": geo(800, 800, 100)})
    assert {"code": "covers_buildings", "count": 1} in c["change"]["warnings"]
    assert c["change"]["measures"]["area_m2"] == pytest.approx(10_000, rel=1e-3)
    house = find(team, "B8-8")[0]
    p.post(f"{base}/{s['id']}/changes", {"op": "remove", "target_id": house["id"]})
    assert p.post(f"{base}/{s['id']}/changes", {"op": "remove", "target_id": house["id"]}, 409)["error"]["code"] == "already_changed"
    saved = p.post(f"{base}/{s['id']}/save", {"note": "first"}, 200)
    v1 = saved["versions"][0]
    assert v1["draft"] is False and v1["changes"] == 2 and saved["current"]["before"]["features"][0]["properties"]["name"] == "B8-8"
    # A change after saving opens a new draft, the saved version stays as it was.
    p.call("PATCH", f"{base}/{s['id']}/changes/{c['change']['id']}", json={"name": "Renamed"})
    now = p.get(f"{base}/{s['id']}")
    assert [v["number"] for v in now["versions"]] == [2, 1] and now["versions"][0]["draft"]
    old = p.get(f"{base}/{s['id']}/versions/{v1['id']}")
    assert {x["name"] for x in old["changes"]} == {"North park", "B8-8"}
    run = team.analyse("scenario_comparison", {"minutes": 5}, v1["id"])
    rows = {r[0]["key"]: r for r in run["result"]["tables"][0]["rows"]}
    assert run["status"] == "succeeded" and rows["building_count"][3] == -1 and rows["park_count"][3] == 1
    assert run["scenario"]["name"] == "New park" and any(x["code"] == "hypothetical" for x in run["result"]["limitations"])
    copy = p.post(f"{base}/{s['id']}/duplicate", {"name": "Copy"})
    assert copy["versions"][0]["changes"] == 2
    p.post(f"{base}/{s['id']}/restore/{v1['id']}", {}, 200)
    p.call("DELETE", f"{base}/{s['id']}", 204)
    p.get(f"{base}/{s['id']}", 404)
    p.get(f"{base}/{copy['id']}")


@pytest.mark.parametrize(("change", "status"), [
    ({"op": "add", "category": "park", "geometry": {"type": "Point", "coordinates": [74.575, 42.868]}}, 422), ({"op": "add", "category": "park", "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}}, 422),
    ({"op": "add", "category": "spaceport", "geometry": POINT}, 422), ({"op": "remove"}, 422), ({"op": "remove", "target_id": str(uuid.uuid4())}, 404), ({"op": "add", "category": "building", "props": {"levels": -4}, "geometry": POINT}, 422)])
def test_wrong_changes_are_refused(team, change, status):
    s = team.owner.post(f"{team.base}/scenarios", {"name": "S"})
    team.owner.post(f"{team.base}/scenarios/{s['id']}/changes", change, status)


# ——— copilot, reports, comments, activity
def test_ask_report_and_history(team):
    p = team.owner
    a = p.post(f"{team.base}/ai/ask", {"text": "Which buildings are far from parks?"})
    assert a["message"]["evidence"]["runs"]
    colleague = team.join("analyst")
    colleague.get(f"{team.base}/ai/conversations/{a['conversation']['id']}", 404)  # conversations are personal
    r = p.post(f"{team.base}/reports", {"kind": "green_space", "locale": "ru"}, 202)
    p.get(f"{team.base}/reports/{r['id']}/export/pdf", 409)
    assert finish(r["job_id"]) == "succeeded"
    pdf = p.get(f"{team.base}/reports/{r['id']}/export/pdf")
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    html = p.get(f"{team.base}/reports/{r['id']}/export/html").text
    assert "<script" not in html and "Grid" in html
    assert p.get(f"{team.base}/reports/{r['id']}/export/csv").text and p.http.get(f"/api/v1{team.base}/reports/{r['id']}/export/geojson").json()["type"] == "FeatureCollection"
    p.post(f"{team.base}/comments", {"subject_type": "report", "subject_id": r["id"], "body": "<b>Check</b> the park"})
    colleague.post(f"{team.base}/comments", {"subject_type": "report", "subject_id": r["id"], "body": "Done"})
    notes = p.get("/notifications")["items"]
    assert any(n["code"] == "comment_added" for n in notes) and any(n["code"] == "report_done" for n in notes)
    actions = {x["action"] for x in p.get(f"{team.base}/activity")["items"]}
    assert {"report.created", "report.exported", "comment.added", "ai.asked"} <= actions


def test_exported_table_cannot_run_formulas(team):
    trap = "=HYPERLINK(\"http://evil.example\")"
    j = upload(team, collection(trap, geometry=shapely.geometry.mapping(ll(square(0, 0, 900))), boundary="administrative"), category="boundary")
    assert finish(j["job"]["id"]) == "succeeded"
    ids = [a["id"] for a in team.owner.get(f"{team.base}/areas")["items"] if a["name"] in (trap, "West")]
    run = team.analyse("area_comparison", {"areas": [{"type": "feature", "id": i} for i in ids]})
    csv = team.owner.get(f"{team.base}/analyses/{run['id']}/export/csv").text
    assert "HYPERLINK" in csv and "\n=HYPER" not in csv and ',=HYPER' not in csv and ',"=HYPER' not in csv


def test_locale(team):
    en = team.owner.http.get(f"/api/v1{team.base}/analyses/catalog").json()["items"]
    ru = team.owner.http.get(f"/api/v1{team.base}/analyses/catalog", headers={"x-atlas-locale": "ru"}).json()["items"]
    assert len(en) == len(ru) >= 10 and all(a["title"] != b["title"] for a, b in zip(en, ru))


def test_job_of_a_dead_worker_is_taken_again(team):
    from atlas import jobs
    run = team.owner.post(f"{team.base}/analyses", {"kind": "green_space", "params": {"area": AREA}}, 202)
    jid = uuid.UUID(run["job_id"])
    first = jobs.claim(only=jid)
    assert first and jobs.claim(only=jid) is None  # nobody else can take it while the lease holds
    with new_session() as s:
        s.execute(text("update jobs set leased_until = now() - interval '1 second' where id = :i"), {"i": jid})
        s.commit()
    second = jobs.claim(only=jid)
    assert second and second[1] == first[1] + 1
    assert jobs.run_job(*first) != "succeeded"  # the first worker came back late and must not write
    assert jobs.run_job(*second) == "succeeded"
    assert team.owner.get(f"{team.base}/analyses/{run['id']}")["status"] == "succeeded"


def test_delete_needs_the_name(team):
    team.owner.post(f"{team.base}/delete", {"name": "wrong"}, 422)
    team.owner.post(f"{team.base}/delete", {"name": "Grid city"}, 204)
    team.owner.get(f"{team.base}/overview", 404)


def test_password_reset_by_the_server_administrator(team):
    from atlas.admin import reset_password
    assert reset_password("nobody@example.com") is None
    new = reset_password(team.owner.email.upper())
    team.owner.get("/auth/me", 401)  # old sessions end
    team.owner.http.cookies.clear()
    team.owner.post("/auth/login", {"email": team.owner.email, "password": team.owner.password}, 401)
    team.owner.post("/auth/login", {"email": team.owner.email, "password": new}, 200)
    assert any(x["action"] == "user.password_reset" for x in team.owner.get(f"/organizations/{team.org}/audit")["items"])


# ——— found by the security review of 26 December 2026
def test_a_person_invited_again_does_not_get_the_old_role_back(team):
    p = team.join("analyst")
    who = next(m for m in team.owner.get(f"/organizations/{team.org}/members")["items"] if m["email"] == p.email)["user_id"]
    with new_session() as s:
        s.execute(text("insert into workspace_members(workspace_id, user_id, role) values (:w, :u, 'admin')"), {"w": team.ws, "u": who})
        s.commit()
    assert p.get(team.base)["role"] == "admin"
    team.owner.call("DELETE", f"/organizations/{team.org}/members/{who}", 204)
    inv = team.owner.post(f"/organizations/{team.org}/invitations", {"email": p.email, "role": "viewer"})
    p.post(f"/invitations/{inv['token']}/accept", expect=200)
    assert p.get(team.base)["role"] == "viewer"


def test_unstorable_text_is_refused_and_not_logged(team, caplog):
    email = f"nul-{uuid.uuid4().hex}@example.test"
    r = new_client().post("/api/v1/auth/register", json={"email": email, "name": "a\x00b", "password": uuid.uuid4().hex})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_value"
    team.owner.post(f"{team.base}/scenarios", {"name": "a\x00b"}, 422)
    assert email not in caplog.text and "argon2" not in caplog.text


def test_report_with_a_broken_area(team):
    team.owner.post(f"{team.base}/reports", {"kind": "green_space", "area": {"type": "polygon"}}, 422)


def test_address_of_the_visitor():
    from starlette.requests import Request

    from atlas.access import client_ip

    def ip(peer, forwarded=None):
        return client_ip(Request({"type": "http", "client": (peer, 1), "headers": [(b"x-forwarded-for", forwarded.encode())] if forwarded else []}))
    assert ip("203.0.113.5", "1.2.3.4") == "203.0.113.5"  # not a trusted proxy
    assert ip("127.0.0.1", "1.2.3.4, 198.51.100.7") == "198.51.100.7"
    assert ip("2001:db8:1:2::5") == ip("2001:db8:1:2:ffff::9") != ip("2001:db8:1:3::5")


def test_many_requests_at_once_do_not_block_each_other(team):
    """Many people at once in one event loop, as in the real server. Requests that waited for a connection once held every thread, so nobody could finish."""
    import asyncio
    import time

    import httpx

    from atlas.main import app
    people = ["; ".join(f"{k}={v}" for k, v in team.join("analyst").http.cookies.items()) for _ in range(8)]

    async def flood():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://testserver", headers={"X-Atlas-Request": "1"}, timeout=40) as c:
            return await asyncio.gather(*(c.post(f"/api/v1{team.base}/analyses", json={"kind": "nope"}, headers={"Cookie": p}) for _ in range(10) for p in people))
    started = time.monotonic()
    assert {r.status_code for r in asyncio.run(flood())} == {404} and time.monotonic() - started < 15



def test_the_start_screen_counts_within_the_border_of_the_city(team):
    from conftest import add_dataset
    team.analyse("green_space")
    seen = team.owner.get(f"{team.base}/overview")
    assert seen["city"] is None and "green_space" in seen["latest"]
    with new_session() as s:
        add_dataset(s, s.get(Workspace, uuid.UUID(team.ws)), "Border", [("boundary", "city", "Whole", "rel/9", ll(shapely.box(0, 0, 1000, 950)))])
        s.commit()
    seen = team.owner.get(f"{team.base}/overview")
    assert seen["city"]["name"] == "Whole" and "green_space" not in seen["latest"]  # the earlier figures were about more than the city
    for params in ({"area": {"type": "feature", "id": seen["city"]["id"]}}, {}):  # chosen by name, and as the whole area
        run = team.analyse("green_space", params)
        assert team.owner.get(f"{team.base}/overview")["latest"]["green_space"]["id"] == run["id"]


def test_report_of_what_is_missing_nearby(team):
    report = team.owner.post(f"{team.base}/reports", {"kind": "service_gaps", "minutes": 5}, 202)
    finish(report["job"]["id"] if "job" in report else report["job_id"])
    done = team.owner.get(f"{team.base}/reports/{report['id']}")
    assert done["status"] == "succeeded", done
