"""Every address of the program against a stranger and against each role, secrets at rest, the record of sign-ins, hostile text."""
import re
import time
import uuid

import pytest
from conftest import Person, Team, new_client
from pydantic import SecretStr
from sqlalchemy import text

from atlas import admin, twofactor, vault
from atlas.access import PERMISSIONS
from atlas.config import settings
from atlas.db import new_session
from atlas.main import app

HOSTILE = ["'; drop table users; --", "' or '1'='1", "\") or 1=1 --", "%' union select password_hash from users --", "{{7*7}}", "${7*7}", "<script>alert(1)</script>", "\"><img src=x onerror=alert(1)>", "#read(\"/etc/passwd\")", "../../etc/passwd", "\\"]
OPEN = {("POST", "/auth/register"), ("POST", "/auth/login"), ("GET", "/auth/me"), ("GET", "/invitations/{token}"), ("GET", "/healthz"), ("GET", "/readyz"), ("GET", "/meta"), ("POST", "/auth/logout")}
# Conversations and comments are personal: everybody may delete their own, and the right to delete others' is checked after the comment is found.
VIEWER_MAY = {("DELETE", "/workspaces/{workspace_id}/ai/conversations/{conversation_id}"), ("DELETE", "/workspaces/{workspace_id}/comments/{comment_id}")}


def routes():
    found = {}
    for path, methods in app.openapi()["paths"].items():
        for m in methods:
            found[(m.upper(), path.removeprefix("/api/v1"))] = path
    return sorted(found)


def fill(path, **known):
    return re.sub(r"\{(\w+)\}", lambda m: str(known.get(m[1]) or {"z": 3, "x": 1, "y": 1, "category": "building", "fmt": "pdf", "format": "pdf", "token": "x" * 40}.get(m[1]) or uuid.uuid4()), path)


def test_the_list_of_addresses_is_complete():
    assert len(routes()) > 80


def test_nothing_opens_without_signing_in():
    http = new_client()
    for method, path in routes():
        if (method, path) not in OPEN:
            r = http.request(method, "/api/v1" + fill(path))
            assert r.status_code == 401, (method, path, r.status_code)


def test_a_stranger_gets_not_found_everywhere(team):
    """Real ids of an organization and a workspace, called by a person who is not a member. The answer never tells that they exist."""
    spy = Team().owner
    for method, path in routes():
        if "{workspace_id}" in path or "{org_id}" in path:
            r = spy.http.request(method, "/api/v1" + fill(path, workspace_id=team.ws, org_id=team.org), json={} if method in ("POST", "PATCH", "PUT") else None)
            assert r.status_code == 404, (method, path, r.status_code, r.text[:200])
    assert team.owner.get(team.base)["name"] == "Grid city"


def test_a_viewer_changes_nothing(team):
    viewer = team.join("viewer")
    for method, path in routes():
        if method != "GET" and ("{workspace_id}" in path or "{org_id}" in path) and (method, path) not in VIEWER_MAY:
            r = viewer.http.request(method, "/api/v1" + fill(path, workspace_id=team.ws, org_id=team.org), json={} if method in ("POST", "PATCH", "PUT") else None)
            assert r.status_code == 403, (method, path, r.status_code, r.text[:200])


def test_only_people_who_plan_approve(team):
    assert PERMISSIONS["scenario.approve"] == {"owner", "admin", "planner"}


# ——— hostile text
@pytest.mark.parametrize("bad", HOSTILE)
def test_text_stays_text(team, bad):
    p, base = team.owner, team.base
    assert p.get(f"{base}/features/search", params={"q": bad + "  "[: max(0, 2 - len(bad))]})["items"] == []
    s = p.post(f"{base}/scenarios", {"name": bad, "description": bad})
    assert (s["name"], s["description"]) == (bad, bad)
    v = p.post(f"{base}/layer-sets", {"name": bad})
    assert v["name"] == bad
    layer = team.add_layers()[0]
    assert p.call("PATCH", f"{base}/layers/{layer['id']}", json={"filter": {"name": bad, "kinds": [bad[:80]]}})["filter"]["name"] == bad
    p.http.get(f"/api/v1{base}/tiles/{layer['version_id']}/{bad}/3/1/1")
    r = p.http.post(f"/api/v1{base}/analyses", json={"kind": "spatial_distribution", "params": {"category": bad}})
    assert r.status_code == 422
    r = p.http.get(f"/api/v1{base}/activity", params={"limit": bad})
    assert r.status_code in (200, 422)
    with new_session() as db:
        assert db.scalar(text("select count(*) from users where email = :e"), {"e": p.email}) == 1


# ——— secrets of two-step sign-in
def _two_step(p):
    secret = p.post("/auth/two-step", {"password": p.password}, 200)["secret"]
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(secret, int(time.time()) // twofactor.STEP_S)}, 200)
    return secret


def _stored(p):
    with new_session() as db:
        return db.execute(text("select id, totp_secret from users where email = :e"), {"e": p.email}).one()


def test_secret_is_closed_in_the_database():
    p = Person()
    secret = _two_step(p)
    user, kept = _stored(p)
    assert secret not in kept and vault.is_sealed(kept) and vault.reveal(kept, f"totp:{user}") == secret
    with pytest.raises(vault.VaultError):
        vault.reveal(kept, f"totp:{uuid.uuid4()}")  # moved to another account it does not open
    with pytest.raises(vault.VaultError):
        vault.reveal(kept[:-6] + "AAAAA=", f"totp:{user}")


@pytest.mark.xdist_group("backup")  # an archive made in the middle of this test would hold a secret whose key is gone
def test_keys_can_be_changed(monkeypatch):
    p = Person()
    secret = _two_step(p)
    old, new = settings().secret_keys.get_secret_value(), vault.new_key()
    monkeypatch.setattr(settings(), "secret_keys", SecretStr(f"{new},{old}"))
    user, kept = _stored(p)
    assert vault.reveal(kept, f"totp:{user}") == secret  # the old key still opens
    with new_session() as db:  # what rotate-secrets does to every account, here only to one: other tests use the old key at this moment
        db.execute(text("update users set totp_secret = :s where id = :i"), {"s": vault.seal(secret, f"totp:{user}"), "i": user})
        db.commit()
    monkeypatch.setattr(settings(), "secret_keys", SecretStr(new))
    assert vault.reveal(_stored(p)[1], f"totp:{user}") == secret
    monkeypatch.setattr(settings(), "secret_keys", SecretStr(vault.new_key()))
    with pytest.raises(vault.VaultError):
        vault.reveal(_stored(p)[1], f"totp:{user}")
    assert callable(admin.rotate_secrets)
    with new_session() as db:
        db.execute(text("update users set totp_secret = :s where id = :i"), {"s": kept, "i": user})
        db.commit()


# ——— the record
def test_sign_ins_are_recorded(team):
    p = team.join("editor")
    http = new_client()
    http.post("/api/v1/auth/login", json={"email": p.email, "password": "wrong password"})
    http.post("/api/v1/auth/login", json={"email": p.email, "password": p.password})
    mine = p.get("/auth/activity")["items"]
    assert {"sign_in", "sign_in_failed"} <= {e["kind"] for e in mine}
    with new_session() as db:
        rows = " ".join(str(x) for x in db.execute(text("select data, ip from system_events where user_id = (select id from users where email = :e)"), {"e": p.email}).all())
    assert "wrong password" not in rows and p.password not in rows
    seen = team.owner.get(f"/organizations/{team.org}/administration")["safety"]
    assert any(e["kind"] == "sign_in_failed" and e["user"] == "Editor" for e in seen["events"]) and all("ip" not in e for e in seen["events"])
    # Another organization does not see who failed to sign in here.
    other = Team()
    assert other.owner.get(f"/organizations/{other.org}/administration")["safety"]["events"] == []


def test_a_request_from_another_site_is_refused_and_recorded(team):
    mark = uuid.uuid4().hex[:12]
    r = team.owner.http.post(f"/api/v1{team.base}/scenarios", json={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site", "Origin": f"https://{mark}.example"})
    assert r.status_code == 403
    with new_session() as db:
        assert db.scalar(text("select count(*) from system_events where kind = 'refused_cross_site'")) >= 1
    assert team.owner.get(f"{team.base}/scenarios")["items"] == []


def test_strangers_cannot_push_sign_ins_out_of_the_record(monkeypatch):
    from atlas import events
    monkeypatch.setattr(events, "_minute", {True: [0, 0], False: [0, 0]})
    assert sum(events._room(True) for _ in range(500)) == events.STRANGERS_PER_MINUTE
    assert events._room(False)
