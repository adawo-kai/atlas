"""Scenario Studio. A scenario is a list of versions; the last one is a draft until it is saved, and a saved version never changes.

Every change of the content raises scenarios.revision and leaves an event. A request that says which revision or which state of a change the person saw
stops when somebody else has been there meanwhile. Events of the open draft keep the state before and after, which is what undo and redo use.
"""
import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import shapely
from fastapi import APIRouter
from geoalchemy2.shape import from_shape, to_shape
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select, text
from sqlalchemy import update as update_rows

from ..access import WS, Ctx
from ..analytics.core import check_geometry
from ..errors import AtlasError, not_found
from ..geo.effective import load_state, rebase, stale_targets
from ..models import SCENARIO_STATUS, Dataset, DatasetVersion, Feature, Scenario, ScenarioChange, ScenarioEvent, ScenarioVersion, User
from .common import Body, Limit, Offset, Patch, Text, Title, edits, iso, merge, page
from .maps import Category, measures

router = APIRouter(prefix="/workspaces/{workspace_id}/scenarios", tags=["scenarios"])
MAX_CHANGES = 500
Label = Annotated[str, Field(max_length=300)]
SHAPES = {  # what can be drawn for a category
    **dict.fromkeys(("building", "park", "green", "water", "landuse"), ("Polygon", "MultiPolygon")), **dict.fromkeys(("road", "path"), ("LineString", "MultiLineString")),
    **dict.fromkeys(("transit_stop", "tree"), ("Point",)), "transit_route": ("LineString", "MultiLineString"), "population": (),  # people are data, a plan does not draw them
}
ANY = ("Point", "LineString", "Polygon", "MultiPolygon", "MultiLineString")


class NewScenario(Body):
    name: Title
    description: Text | None = None


class ScenarioPatch(Patch):
    name: Title | None = None
    description: Text | None = None
    status: Literal[SCENARIO_STATUS] | None = None


class Copy(Body):
    name: Title
    version_id: uuid.UUID | None = None  # the newest version when it is not said


class Seen(Body):
    revision: int | None = None  # of the scenario as the person saw it


class Save(Seen):
    note: Label | None = None


class Props(Body):
    """Attributes that calculations use, and a free note."""
    levels: Annotated[float, Field(ge=1, le=200)] | None = None
    note: Annotated[str, Field(max_length=1000)] | None = None


class NewChange(Body):
    op: Literal["add", "modify", "remove"]
    category: Category | None = None
    kind: Annotated[str, Field(max_length=80)] | None = None
    name: Label | None = None
    props: Props = Props()
    target_id: uuid.UUID | None = None
    geometry: dict | None = None

    @field_validator("geometry")
    @classmethod
    def _geometry(cls, v):
        return check_geometry(v, ANY, 20000) if v is not None else None

    @model_validator(mode="after")
    def _consistent(self):
        if self.op == "add" and (self.target_id or not self.geometry or not self.category):
            raise ValueError("a new object needs a category and a geometry")
        if self.op != "add" and not self.target_id:
            raise ValueError("choose the object to change")
        return self


class ChangePatch(Patch):
    name: Label | None = None
    kind: Annotated[str, Field(max_length=80)] | None = None
    props: Props | None = None
    geometry: dict | None = None

    @field_validator("geometry")
    @classmethod
    def _geometry(cls, v):
        return check_geometry(v, ANY, 20000) if v is not None else None


def _versions(ctx: Ctx, scenario_id: uuid.UUID) -> list[ScenarioVersion]:
    return list(ctx.db.scalars(select(ScenarioVersion).where(ScenarioVersion.scenario_id == scenario_id).order_by(ScenarioVersion.number.desc())))


def _names(ctx: Ctx, ids: set) -> dict:
    return dict(ctx.db.execute(select(User.id, User.name).where(User.id.in_(ids - {None}))).all()) if ids - {None} else {}


def _summary(ctx: Ctx, s: Scenario, versions: list[ScenarioVersion]) -> dict:
    counts = dict(ctx.db.execute(select(ScenarioChange.version_id, func.count()).where(ScenarioChange.version_id.in_([v.id for v in versions])).group_by(ScenarioChange.version_id)).all())
    names = _names(ctx, {s.created_by, *(v.saved_by for v in versions)})
    return {"id": str(s.id), "name": s.name, "description": s.description, "status": s.status, "revision": s.revision, "created_at": iso(s.created_at), "updated_at": iso(s.updated_at), "created_by": names.get(s.created_by),
            "copied_from": str(s.copied_from) if s.copied_from else None,
            "versions": [{"id": str(v.id), "number": v.number, "note": v.note, "draft": v.saved_at is None, "saved_at": iso(v.saved_at), "saved_by": names.get(v.saved_by), "changes": counts.get(v.id, 0)} for v in versions]}


def _digest(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _snapshot(c: ScenarioChange) -> dict:
    """The whole state of a change. Two equal snapshots are the same state."""
    return {"op": c.op, "category": c.category, "kind": c.kind, "name": c.name, "props": c.props, "target": str(c.target_ref) if c.target_ref else None, "original": c.original, "warnings": c.warnings,
            "geometry": shapely.geometry.mapping(to_shape(c.geom)) if c.geom is not None else None, "created_by": str(c.created_by) if c.created_by else None, "created_at": iso(c.created_at)}


def _plain(snapshot: dict | None) -> dict | None:
    return json.loads(json.dumps(snapshot))  # tuples of coordinates become lists, as in the database


def _attributes(props: dict) -> dict:
    return {"levels": props.get("building:levels"), "note": props.get("note")}


def _show_change(ctx: Ctx, c: ScenarioChange, names: dict | None = None) -> dict:
    names = _names(ctx, {c.created_by, c.updated_by}) if names is None else names
    geom, snap = to_shape(c.geom) if c.geom is not None else None, _plain(_snapshot(c))
    was = c.original
    return {"id": str(c.id), "key": str(c.key), "op": c.op, "category": c.category, "kind": c.kind, "name": c.name, "props": _attributes(c.props), "target_id": str(c.target_ref) if c.target_ref else None,
            "geometry": json.loads(shapely.to_geojson(geom)) if geom else None, "measures": measures(ctx, geom) if geom else None, "warnings": c.warnings,
            "original": was and {"name": was["name"], "kind": was["kind"], "category": was["category"], "props": _attributes(was["props"] or {}), "geometry": was["geometry"], "measures": measures(ctx, shapely.geometry.shape(was["geometry"]))},
            "created_at": iso(c.created_at), "created_by": names.get(c.created_by), "updated_at": iso(c.updated_at), "updated_by": names.get(c.updated_by),
            "state": _digest(snap), "shape": _digest(snap["geometry"])}


def _changes(ctx: Ctx, version_id: uuid.UUID) -> list[ScenarioChange]:
    return list(ctx.db.scalars(select(ScenarioChange).where(ScenarioChange.version_id == version_id).order_by(ScenarioChange.created_at, ScenarioChange.id)))


def _show_version(ctx: Ctx, v: ScenarioVersion) -> dict:
    rows = _changes(ctx, v.id)
    names = _names(ctx, {x for c in rows for x in (c.created_by, c.updated_by)})
    # Outlines of the present objects that are changed or removed, so that the map can show what was there.
    before = [{"type": "Feature", "geometry": c.original["geometry"], "properties": {"id": str(c.target_ref), "name": c.original["name"], "category": c.original["category"]}} for c in rows if c.original]
    baseline = [{"dataset": n, "version": x, "observed_on": o.isoformat() if o else None} for n, x, o in ctx.db.execute(
        select(Dataset.name, DatasetVersion.number, DatasetVersion.observed_on).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
        .where(Dataset.workspace_id == ctx.workspace.id, DatasetVersion.id.in_([uuid.UUID(x) for x in v.baseline.values()])).order_by(Dataset.name))] if v.baseline else []
    return {"id": str(v.id), "scenario_id": str(v.scenario_id), "number": v.number, "note": v.note, "draft": v.saved_at is None, "saved_at": iso(v.saved_at), "changes": [_show_change(ctx, c, names) for c in rows],
            "before": {"type": "FeatureCollection", "features": before}, "missing_targets": stale_targets(ctx.db, load_state(ctx.db, ctx.workspace, v.id)), "baseline": baseline}


def _copy_changes(ctx: Ctx, source: uuid.UUID, target: uuid.UUID) -> None:
    ctx.db.execute(text("""insert into scenario_changes(id, version_id, op, category, kind, name, props, target_ref, geom, warnings, key, original, created_by, created_at, updated_by, updated_at)
        select gen_random_uuid(), :new, op, category, kind, name, props, target_ref, geom, warnings, key, original, created_by, created_at, updated_by, updated_at from scenario_changes where version_id = :old"""), {"new": target, "old": source})


def _lock(ctx: Ctx, s: Scenario, seen: int | None = None, content: bool = True) -> Scenario:
    """Take the scenario for this request. Everybody else waits, so what is compared here is still true when it is written."""
    ctx.db.refresh(s, with_for_update=True)
    if seen is not None and seen != s.revision:
        last = ctx.db.execute(select(ScenarioEvent.action, ScenarioEvent.created_at, User.name).outerjoin(User, User.id == ScenarioEvent.user_id).where(ScenarioEvent.scenario_id == s.id).order_by(ScenarioEvent.id.desc()).limit(1)).first()
        raise AtlasError("scenario_moved", "Somebody has changed the scenario since you opened it", 409, {"revision": s.revision, "by": last[2] if last else None, "action": last[0] if last else None, "at": iso(last[1]) if last else None})
    if content and s.status in ("approved", "archived"):
        raise AtlasError("scenario_locked", "An approved or archived scenario is not changed. Return it to work first.", 409)
    return s


def _draft(ctx: Ctx, s: Scenario) -> ScenarioVersion:
    """The draft to write into, of a locked scenario. After a save, the first change opens the next draft with a copy of the saved changes."""
    last = _versions(ctx, s.id)[0]
    if last.saved_at is None:
        return last
    v = ScenarioVersion(scenario_id=s.id, number=last.number + 1)
    ctx.db.add(v)
    ctx.db.flush()
    _copy_changes(ctx, last.id, v.id)
    rebase(ctx.db, ctx.workspace, last, v)
    return v


def _event(ctx: Ctx, s: Scenario, v: ScenarioVersion | None, action: str, key: uuid.UUID | None = None, before: dict | None = None, after: dict | None = None, **data) -> None:
    if v and action in UNDOABLE:  # a new step closes the way to what this person has undone before
        ctx.db.execute(update_rows(ScenarioEvent).where(ScenarioEvent.version_id == v.id, ScenarioEvent.user_id == ctx.user.id, ScenarioEvent.undone).values(closed=True))
    ctx.db.add(ScenarioEvent(scenario_id=s.id, version_id=v.id if v else None, user_id=ctx.user.id, action=action, key=key, before=_plain(before), after=_plain(after), data=data))
    s.revision += 1
    s.updated_at = datetime.now(UTC)
    ctx.db.flush()


def _check(ctx: Ctx, version: ScenarioVersion, op: str, category: str, geom, target: uuid.UUID | None, own: uuid.UUID | None = None) -> list[dict]:
    """Errors stop the change, warnings travel with it. They are geometric checks, not a planning approval."""
    if geom is None:
        return []
    if not geom.is_valid:
        raise AtlasError("geometry_invalid", "The outline crosses itself", 422)
    if geom.geom_type not in SHAPES.get(category, ANY):
        raise AtlasError("geometry_type", "This kind of object needs another shape", 422, {"allowed": list(SHAPES.get(category, ANY))})
    extent = to_shape(ctx.workspace.extent)
    if not geom.intersects(extent):
        raise AtlasError("outside_workspace", "The object is outside the workspace", 422)
    warnings = []
    if not geom.within(extent):
        warnings.append({"code": "partly_outside"})
    size = measures(ctx, geom)
    if size.get("area_m2", 1e9) < 10 or size.get("length_m", 1e9) < 3:
        warnings.append({"code": "very_small"})
    if op == "remove" or geom.geom_type not in ("Polygon", "MultiPolygon"):
        return warnings
    versions = list(load_state(ctx.db, ctx.workspace, version.id).versions.values())
    hits = dict(ctx.db.execute(text("""
        select f.category, count(*) from features f
         where f.version_id = any(cast(:v as uuid[])) and f.category in ('building', 'water', 'road') and ST_Intersects(f.geom, ST_GeomFromWKB(:g, 4326)) and f.id is distinct from cast(:t as uuid)
           and not exists (select 1 from scenario_changes c where c.version_id = :sv and c.target_ref = f.id) group by 1"""), {"v": versions, "g": shapely.to_wkb(geom), "t": target, "sv": version.id}).all())
    for key, code in (("building", "covers_buildings"), ("water", "covers_water"), ("road", "crosses_roads")):
        if hits.get(key) and key != category:
            warnings.append({"code": code, "count": hits[key]})
        elif hits.get(key) and key == "building":
            warnings.append({"code": "overlaps_buildings", "count": hits[key]})
    other = ctx.db.scalar(text("""select count(*) from scenario_changes where version_id = :sv and op <> 'remove' and id is distinct from cast(:own as uuid) and ST_Dimension(geom) = 2
        and ST_Area(ST_Intersection(geom, ST_GeomFromWKB(:g, 4326))) > 1e-12"""), {"sv": version.id, "own": own, "g": shapely.to_wkb(geom)})
    if other:
        warnings.append({"code": "overlaps_changes", "count": other})
    return warnings


def _stored_props(p: Props, base: dict | None = None) -> dict:
    out = dict(base or {})
    if p.levels is not None:
        out["building:levels"] = f"{p.levels:g}"
    if p.note:
        out["note"] = p.note
    return out


@router.get("")
def scenarios(ctx: WS()):
    found = ctx.db.scalars(select(Scenario).where(Scenario.workspace_id == ctx.workspace.id).order_by(Scenario.updated_at.desc())).all()
    return {"items": [_summary(ctx, s, _versions(ctx, s.id)) for s in found]}


@router.post("", status_code=201)
def create(body: NewScenario, ctx: WS("scenario.edit")):
    s = Scenario(workspace_id=ctx.workspace.id, created_by=ctx.user.id, revision=0, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    v = ScenarioVersion(scenario_id=s.id, number=1)
    ctx.db.add(v)
    ctx.db.flush()
    _event(ctx, s, v, "created")
    ctx.audit("scenario.created", s, name=s.name)
    return _summary(ctx, s, _versions(ctx, s.id))


def _version(ctx: Ctx, version_id: uuid.UUID, scenario: Scenario | None = None) -> tuple[Scenario, ScenarioVersion]:
    v = ctx.db.get(ScenarioVersion, version_id)
    s = scenario or (ctx.db.get(Scenario, v.scenario_id) if v else None)
    if not v or v.scenario_id != s.id or s.workspace_id != ctx.workspace.id:
        raise not_found("Version")
    return s, v


@router.get("/compare")
def compare(left: uuid.UUID, right: uuid.UUID, ctx: WS()):
    """What two versions have in common and where they differ. They may belong to one scenario or to two."""
    sides = [_version(ctx, x) for x in (left, right)]
    a, b = ([_show_change(ctx, c, {}) for c in _changes(ctx, v.id)] for _, v in sides)
    facts = lambda c: {k: c[k] for k in ("op", "category", "kind", "name", "props", "target_id", "shape")}  # noqa: E731
    pairs, rest = [], list(b)
    # The same change is found by its key, then by the object it is about, then by an equal shape of the same category.
    for same in (lambda x, y: x["key"] == y["key"], lambda x, y: x["target_id"] and x["target_id"] == y["target_id"], lambda x, y: x["op"] == y["op"] == "add" and (x["category"], x["shape"]) == (y["category"], y["shape"])):
        for x in [x for x in a if not any(x is p[0] for p in pairs)]:
            if y := next((y for y in rest if same(x, y)), None):
                pairs.append((x, y))
                rest.remove(y)
    paired = [p[0] for p in pairs]
    return {"left": _head(*sides[0]), "right": _head(*sides[1]), "same": sum(facts(x) == facts(y) for x, y in pairs),
            "different": [{"left": x, "right": y, "fields": [k for k in facts(x) if facts(x)[k] != facts(y)[k]]} for x, y in pairs if facts(x) != facts(y)],
            "only_left": [x for x in a if not any(x is p for p in paired)], "only_right": rest}


def _head(s: Scenario, v: ScenarioVersion) -> dict:
    return {"scenario_id": str(s.id), "name": s.name, "status": s.status, "version_id": str(v.id), "number": v.number, "draft": v.saved_at is None, "note": v.note}


@router.get("/{scenario_id}")
def read(scenario_id: uuid.UUID, ctx: WS()):
    s = ctx.get(Scenario, scenario_id)
    versions = _versions(ctx, s.id)
    step = lambda e: e and {"action": e.action, "name": ((e.after or e.before) or {}).get("name"), "category": ((e.after or e.before) or {}).get("category")}  # noqa: E731
    return _summary(ctx, s, versions) | {"current": _show_version(ctx, versions[0]), "undo": step(_last_done(ctx, versions[0])), "redo": step(_first_undone(ctx, versions[0]))}


@router.get("/{scenario_id}/versions/{version_id}")
def read_version(scenario_id: uuid.UUID, version_id: uuid.UUID, ctx: WS()):
    return _show_version(ctx, _version(ctx, version_id, ctx.get(Scenario, scenario_id))[1])


@router.get("/{scenario_id}/history")
def history(scenario_id: uuid.UUID, ctx: WS(), limit: Limit = 50, offset: Offset = 0):
    s = ctx.get(Scenario, scenario_id)
    q = select(ScenarioEvent, User.name.label("user_name"), ScenarioVersion.number).outerjoin(User, User.id == ScenarioEvent.user_id).outerjoin(ScenarioVersion, ScenarioVersion.id == ScenarioEvent.version_id).where(
        ScenarioEvent.scenario_id == s.id).order_by(ScenarioEvent.id.desc())

    def show(r):
        e, user, number = r
        a, b = e.before or {}, e.after or {}
        about = b or a
        fields = []
        if a and b and "all" not in a:
            fields = [k for k in ("name", "kind", "geometry") if a.get(k) != b.get(k)] + [k for k, v in _attributes(a["props"]).items() if v != _attributes(b["props"])[k]]
        return {"id": e.id, "action": e.action, "user": user, "version": number, "name": about.get("name"), "category": about.get("category"), "op": about.get("op"), "fields": fields, "undone": e.undone, "data": e.data, "created_at": iso(e.created_at)}
    return page(ctx.db, q, limit, offset, show)


@router.patch("/{scenario_id}")
def update(scenario_id: uuid.UUID, body: ScenarioPatch, ctx: WS("scenario.edit")):
    s = _lock(ctx, ctx.get(Scenario, scenario_id), content=False)
    values = {k: v for k, v in edits(ctx.db, s, body).items() if v is not None or k == "description"}
    before = {k: getattr(s, k) for k in values}
    if "status" in values and values["status"] != s.status:
        if "approved" in (values["status"], s.status):
            ctx.need("scenario.approve")
        if values["status"] == "approved" and _versions(ctx, s.id)[0].saved_at is None:
            raise AtlasError("save_first", "Save the draft before it is approved", 409)
    if s.status in ("approved", "archived") and values.get("status", s.status) == s.status and values:
        raise AtlasError("scenario_locked", "An approved or archived scenario is not changed. Return it to work first.", 409)
    changed = {k: v for k, v in values.items() if v != before[k]}
    for k, v in changed.items():
        setattr(s, k, v)
    if "status" in changed:
        _event(ctx, s, None, "status", before=None, after=None, was=before["status"], now=s.status)
        ctx.audit("scenario.status", s, name=s.name, was=before["status"], now=s.status)
    if set(changed) - {"status"}:
        _event(ctx, s, None, "described", fields=sorted(set(changed) - {"status"}))
    ctx.db.flush()
    ctx.db.refresh(s)
    return _summary(ctx, s, _versions(ctx, s.id))


@router.delete("/{scenario_id}", status_code=204)
def remove(scenario_id: uuid.UUID, ctx: WS("scenario.edit"), revision: int | None = None):
    s = _lock(ctx, ctx.get(Scenario, scenario_id), revision, content=False)
    if s.status == "approved":
        ctx.need("scenario.approve")
    ctx.audit("scenario.deleted", s, name=s.name)
    ctx.db.delete(s)


@router.post("/{scenario_id}/duplicate", status_code=201)
def duplicate(scenario_id: uuid.UUID, body: Copy, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    source = _version(ctx, body.version_id, s)[1] if body.version_id else _versions(ctx, s.id)[0]
    copy = Scenario(workspace_id=ctx.workspace.id, name=body.name, description=s.description, copied_from=s.id, created_by=ctx.user.id, revision=0)
    ctx.db.add(copy)
    ctx.db.flush()
    v = ScenarioVersion(scenario_id=copy.id, number=1)
    ctx.db.add(v)
    ctx.db.flush()
    _copy_changes(ctx, source.id, v.id)
    rebase(ctx.db, ctx.workspace, source, v)
    _event(ctx, copy, v, "copied", source=s.name, version=source.number)
    ctx.audit("scenario.duplicated", copy, name=copy.name, source=s.name)
    return _summary(ctx, copy, _versions(ctx, copy.id))


@router.post("/{scenario_id}/save")
def save(scenario_id: uuid.UUID, body: Save, ctx: WS("scenario.edit")):
    """Fix the draft: its changes and the versions of data it was made on."""
    s = _lock(ctx, ctx.get(Scenario, scenario_id), body.revision)
    v = _versions(ctx, s.id)[0]
    if v.saved_at:
        raise AtlasError("nothing_to_save", "There are no changes after the last saved version", 409)
    if not ctx.db.scalar(select(func.count()).select_from(ScenarioChange).where(ScenarioChange.version_id == v.id)):
        raise AtlasError("scenario_empty", "Add at least one change first", 409)
    v.baseline = {str(d): str(a) for d, a in load_state(ctx.db, ctx.workspace).versions.items()}
    v.note, v.saved_at, v.saved_by = body.note, datetime.now(UTC), ctx.user.id
    _event(ctx, s, v, "saved", version=v.number, note=body.note)
    ctx.audit("scenario.saved", s, name=s.name, version=v.number)
    return read(scenario_id, ctx)


@router.post("/{scenario_id}/restore/{version_id}")
def restore(scenario_id: uuid.UUID, version_id: uuid.UUID, ctx: WS("scenario.edit"), body: Seen | None = None):
    """Start a draft from an older version. The changes of an unsaved draft are replaced; undo brings them back."""
    s = _lock(ctx, ctx.get(Scenario, scenario_id), body.revision if body else None)
    source = _version(ctx, version_id, s)[1]
    if source.saved_at is None:
        raise not_found("Version")
    d = _draft(ctx, s)
    before = _all(ctx, d)
    _put_all(ctx, d, _all(ctx, source))
    rebase(ctx.db, ctx.workspace, source, d)
    _event(ctx, s, d, "restored", before={"all": before}, after={"all": _all(ctx, d)}, version=source.number)
    ctx.audit("scenario.restored", s, name=s.name, version=source.number)
    return read(scenario_id, ctx)


# ——— undo and redo
UNDOABLE = ("add", "modify", "remove", "edited", "reverted", "restored")


def _all(ctx: Ctx, v: ScenarioVersion) -> dict:
    return {str(c.key): _plain(_snapshot(c)) for c in _changes(ctx, v.id)}


def _put(ctx: Ctx, v: ScenarioVersion, key: uuid.UUID, snap: dict | None) -> None:
    """Bring one change of the draft to a stored state."""
    c = ctx.db.scalar(select(ScenarioChange).where(ScenarioChange.version_id == v.id, ScenarioChange.key == key))
    if snap is None:
        if c:
            ctx.db.delete(c)
        ctx.db.flush()
        return
    if not c:
        author = uuid.UUID(snap["created_by"]) if snap["created_by"] else None
        c = ScenarioChange(version_id=v.id, key=key, op=snap["op"], created_at=datetime.fromisoformat(snap["created_at"]), created_by=author if author and ctx.db.get(User, author) else None)
        ctx.db.add(c)
    c.category, c.kind, c.name, c.props, c.original, c.warnings = snap["category"], snap["kind"], snap["name"], snap["props"], snap["original"], snap["warnings"]
    c.target_ref = uuid.UUID(snap["target"]) if snap["target"] else None
    c.geom = from_shape(shapely.geometry.shape(snap["geometry"]), 4326) if snap["geometry"] else None
    c.updated_at, c.updated_by = datetime.now(UTC), ctx.user.id
    ctx.db.flush()


def _put_all(ctx: Ctx, v: ScenarioVersion, snaps: dict) -> None:
    for c in _changes(ctx, v.id):
        ctx.db.delete(c)
    ctx.db.flush()
    for key, snap in snaps.items():
        _put(ctx, v, uuid.UUID(key), snap)


def _own(ctx: Ctx, v: ScenarioVersion):
    return select(ScenarioEvent).where(ScenarioEvent.version_id == v.id, ScenarioEvent.user_id == ctx.user.id, ScenarioEvent.action.in_(UNDOABLE), ~ScenarioEvent.closed)


def _last_done(ctx: Ctx, v: ScenarioVersion) -> ScenarioEvent | None:
    return None if v.saved_at else ctx.db.scalar(_own(ctx, v).where(~ScenarioEvent.undone).order_by(ScenarioEvent.id.desc()).limit(1))


def _first_undone(ctx: Ctx, v: ScenarioVersion) -> ScenarioEvent | None:
    if v.saved_at:
        return None
    return ctx.db.scalar(_own(ctx, v).where(ScenarioEvent.undone).order_by(ScenarioEvent.id).limit(1))


def _step(ctx: Ctx, scenario_id: uuid.UUID, seen: int | None, back: bool) -> dict:
    """People undo only their own steps, and only while nobody has built on them."""
    s = _lock(ctx, ctx.get(Scenario, scenario_id), seen)
    v = _versions(ctx, s.id)[0]
    e = _last_done(ctx, v) if back else _first_undone(ctx, v)
    if not e:
        raise AtlasError("nothing_to_undo" if back else "nothing_to_redo", "There is nothing to undo" if back else "There is nothing to redo", 409)
    here, there = (e.after, e.before) if back else (e.before, e.after)
    if e.key:
        draft = _all(ctx, v)
        # While this change was away, somebody may have changed the same object in another one.
        taken = there and there["target"] and any(c["target"] == there["target"] for k, c in draft.items() if k != str(e.key))
        if draft.get(str(e.key)) != here or taken:
            raise AtlasError("undo_conflict", "Somebody else has changed this object after you", 409)
        _put(ctx, v, e.key, there)
    else:
        if _all(ctx, v) != here["all"]:
            raise AtlasError("undo_conflict", "Somebody else has changed the draft after you", 409)
        _put_all(ctx, v, there["all"])
    e.undone = back
    about = there or here
    _event(ctx, s, v, "undone" if back else "redone", what=e.action, name=about.get("name"), category=about.get("category"))
    return read(scenario_id, ctx)


@router.post("/{scenario_id}/undo")
def undo(scenario_id: uuid.UUID, ctx: WS("scenario.edit"), body: Seen | None = None):
    return _step(ctx, scenario_id, body.revision if body else None, True)


@router.post("/{scenario_id}/redo")
def redo(scenario_id: uuid.UUID, ctx: WS("scenario.edit"), body: Seen | None = None):
    return _step(ctx, scenario_id, body.revision if body else None, False)


# ——— changes
@router.post("/{scenario_id}/changes", status_code=201)
def add_change(scenario_id: uuid.UUID, body: NewChange, ctx: WS("scenario.edit")):
    s = _lock(ctx, ctx.get(Scenario, scenario_id))
    v = _draft(ctx, s)
    if ctx.db.scalar(select(func.count()).select_from(ScenarioChange).where(ScenarioChange.version_id == v.id)) >= MAX_CHANGES:
        raise AtlasError("too_many", f"A scenario can hold at most {MAX_CHANGES} changes", 422)
    geom = shapely.from_geojson(json.dumps(body.geometry)) if body.geometry else None
    category, kind, name, base, original = body.category, body.kind, body.name, None, None
    if body.target_id:
        f = ctx.db.scalar(select(Feature).join(Dataset, Dataset.active_version_id == Feature.version_id).where(Feature.id == body.target_id, Dataset.workspace_id == ctx.workspace.id))
        if not f:
            raise not_found("Object")
        if ctx.db.scalar(select(ScenarioChange.id).where(ScenarioChange.version_id == v.id, ScenarioChange.target_ref == f.id)):
            raise AtlasError("already_changed", "The scenario already changes this object", 409)
        category, kind, name, base = category or f.category, kind or f.kind, name or f.name, f.props
        there = to_shape(f.geom)
        original = {"name": f.name, "kind": f.kind, "category": f.category, "props": f.props, "geometry": shapely.geometry.mapping(there)}
        if geom is None and body.op == "modify":
            geom = there
    if body.op == "remove":
        geom = None
    c = ScenarioChange(version_id=v.id, op=body.op, category=category, kind=kind, name=name, props=_stored_props(body.props, base if body.op == "modify" else None), target_ref=body.target_id, original=original, key=uuid.uuid4(),
                       geom=from_shape(geom, 4326) if geom is not None else None, warnings=_check(ctx, v, body.op, category, geom, body.target_id), created_by=ctx.user.id)
    ctx.db.add(c)
    ctx.db.flush()
    ctx.db.refresh(c)
    _event(ctx, s, v, body.op, c.key, None, _snapshot(c))
    ctx.audit("scenario.changed", s, name=s.name, op=body.op, category=category)
    return {"change": _show_change(ctx, c), "version_id": str(v.id), "number": v.number, "revision": s.revision}


def _change(ctx: Ctx, s: Scenario, change_id: uuid.UUID) -> tuple[ScenarioVersion, ScenarioChange]:
    v = _draft(ctx, s)
    c = ctx.db.get(ScenarioChange, change_id)
    if c and c.version_id != v.id:
        # The id may come from the version that was saved a moment ago: its copy in the new draft has the same key.
        ours = ctx.db.get(ScenarioVersion, c.version_id).scenario_id == s.id
        c = ctx.db.scalar(select(ScenarioChange).where(ScenarioChange.version_id == v.id, ScenarioChange.key == c.key)) if ours else None
    if not c:
        raise not_found("Change")
    ctx.db.refresh(c)
    return v, c


@router.patch("/{scenario_id}/changes/{change_id}")
def edit_change(scenario_id: uuid.UUID, change_id: uuid.UUID, body: ChangePatch, ctx: WS("scenario.edit")):
    # The scenario is locked, so nobody else writes between the comparison and the end of the request.
    s = _lock(ctx, ctx.get(Scenario, scenario_id))
    v, c = _change(ctx, s, change_id)
    if c.op == "remove" and (body.geometry is not None or body.name is not None or body.kind is not None):
        raise AtlasError("nothing_to_edit", "A removal has only a reason to edit", 409)
    before = _snapshot(c)
    values = {k: getattr(body, k) for k in ("name", "kind") if k in body.model_fields_set}
    if body.props is not None:
        values |= {"levels": f"{body.props.levels:g}" if body.props.levels is not None else None, "note": body.props.note}
    now = {"name": c.name, "kind": c.kind, **_attributes(c.props)}
    geom = shapely.from_geojson(json.dumps(body.geometry)) if body.geometry is not None else None
    if geom is not None:
        # An outline is compared by its digest: the person sends the digest of the outline they saw.
        values["shape"], now["shape"] = _digest(_plain(shapely.geometry.mapping(geom))), _digest(_plain(before["geometry"]))
    if body.was is not None:
        values = merge(values, body.was, now)
    c.name, c.kind = values.get("name", c.name), values.get("kind", c.kind)
    props = dict(c.props)
    for key, stored in (("levels", "building:levels"), ("note", "note")):
        if key in values:
            props.pop(stored, None)
            if values[key]:
                props[stored] = values[key]
    c.props = props
    if "shape" in values:
        c.warnings = _check(ctx, v, c.op, c.category, geom, c.target_ref, c.id)
        c.geom = from_shape(geom, 4326)
    ctx.db.flush()
    ctx.db.refresh(c)
    after = _snapshot(c)
    if _plain(before) != _plain(after):
        c.updated_at, c.updated_by = datetime.now(UTC), ctx.user.id
        _event(ctx, s, v, "edited", c.key, before, after)
    return {"change": _show_change(ctx, c), "version_id": str(v.id), "number": v.number, "revision": s.revision}


@router.delete("/{scenario_id}/changes/{change_id}", status_code=204)
def delete_change(scenario_id: uuid.UUID, change_id: uuid.UUID, ctx: WS("scenario.edit"), state: str | None = None):
    """Take a change back. `state` is the state of the change that the person saw."""
    s = _lock(ctx, ctx.get(Scenario, scenario_id))
    v, c = _change(ctx, s, change_id)
    before = _plain(_snapshot(c))
    if state is not None and state != _digest(before):
        raise AtlasError("changed_elsewhere", "Somebody else has changed this meanwhile", 409, {"now": {}, "state": _digest(before)})
    ctx.db.delete(c)
    ctx.db.flush()
    _event(ctx, s, v, "reverted", c.key, before, None)
