"""Scenario Lab. A scenario is a list of versions; the last one is a draft until it is saved, and a saved version never changes."""
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import shapely
from fastapi import APIRouter
from geoalchemy2.shape import from_shape, to_shape
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select, text

from ..access import WS, Ctx
from ..analytics.core import check_geometry
from ..errors import AtlasError, not_found
from ..geo.effective import load_state, stale_targets
from ..models import Dataset, Feature, Scenario, ScenarioChange, ScenarioVersion, User
from .common import Body, Patch, Text, Title, edits, iso, merge
from .maps import Category, measures

router = APIRouter(prefix="/workspaces/{workspace_id}/scenarios", tags=["scenarios"])
MAX_CHANGES = 500
Label = Annotated[str, Field(max_length=300)]
SHAPES = {  # what can be drawn for a category
    **dict.fromkeys(("building", "park", "green", "water", "landuse"), ("Polygon", "MultiPolygon")), **dict.fromkeys(("road", "path"), ("LineString", "MultiLineString")),
    **dict.fromkeys(("transit_stop", "tree"), ("Point",)),
}
ANY = ("Point", "LineString", "Polygon", "MultiPolygon", "MultiLineString")


class NewScenario(Body):
    name: Title
    description: Text | None = None


class ScenarioPatch(Patch):
    name: Title | None = None
    description: Text | None = None


class Copy(Body):
    name: Title


class Save(Body):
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


def _summary(ctx: Ctx, s: Scenario, versions: list[ScenarioVersion]) -> dict:
    counts = dict(ctx.db.execute(select(ScenarioChange.version_id, func.count()).where(ScenarioChange.version_id.in_([v.id for v in versions])).group_by(ScenarioChange.version_id)).all())
    names = dict(ctx.db.execute(select(User.id, User.name).where(User.id.in_({s.created_by, *(v.saved_by for v in versions)} - {None}))).all())
    return {"id": str(s.id), "name": s.name, "description": s.description, "created_at": iso(s.created_at), "updated_at": iso(s.updated_at), "created_by": names.get(s.created_by),
            "copied_from": str(s.copied_from) if s.copied_from else None,
            "versions": [{"id": str(v.id), "number": v.number, "note": v.note, "draft": v.saved_at is None, "saved_at": iso(v.saved_at), "saved_by": names.get(v.saved_by), "changes": counts.get(v.id, 0)} for v in versions]}


def _show_change(ctx: Ctx, c: ScenarioChange) -> dict:
    geom = to_shape(c.geom) if c.geom is not None else None
    return {"id": str(c.id), "op": c.op, "category": c.category, "kind": c.kind, "name": c.name, "props": {"levels": c.props.get("building:levels"), "note": c.props.get("note")}, "target_id": str(c.target_ref) if c.target_ref else None,
            "geometry": json.loads(shapely.to_geojson(geom)) if geom else None, "measures": measures(ctx, geom) if geom else None, "warnings": c.warnings, "created_at": iso(c.created_at)}


def _show_version(ctx: Ctx, v: ScenarioVersion) -> dict:
    changes = [_show_change(ctx, c) for c in ctx.db.scalars(select(ScenarioChange).where(ScenarioChange.version_id == v.id).order_by(ScenarioChange.created_at, ScenarioChange.id))]
    removed = [uuid.UUID(c["target_id"]) for c in changes if c["target_id"]]
    # Outlines of the present objects that are changed or removed, so that the map can show what was there.
    before = [{"type": "Feature", "geometry": json.loads(g), "properties": {"id": str(i), "name": n, "category": c}} for i, n, c, g in
              ctx.db.execute(select(Feature.id, Feature.name, Feature.category, func.ST_AsGeoJSON(Feature.geom, 7)).where(Feature.id.in_(removed)))] if removed else []
    return {"id": str(v.id), "scenario_id": str(v.scenario_id), "number": v.number, "note": v.note, "draft": v.saved_at is None, "saved_at": iso(v.saved_at), "changes": changes,
            "before": {"type": "FeatureCollection", "features": before}, "missing_targets": stale_targets(ctx.db, load_state(ctx.db, ctx.workspace, v.id))}


def _copy_changes(ctx: Ctx, source: uuid.UUID, target: uuid.UUID) -> None:
    ctx.db.execute(text("""insert into scenario_changes(id, version_id, op, category, kind, name, props, target_ref, geom, warnings, created_by, created_at)
        select gen_random_uuid(), :new, op, category, kind, name, props, target_ref, geom, warnings, created_by, created_at from scenario_changes where version_id = :old"""), {"new": target, "old": source})


def _draft(ctx: Ctx, s: Scenario) -> ScenarioVersion:
    """The draft to write into. After a save, the first change opens the next draft with a copy of the saved changes."""
    ctx.db.execute(text("select 1 from scenarios where id = :s for update"), {"s": s.id})
    last = _versions(ctx, s.id)[0]
    if last.saved_at is None:
        return last
    v = ScenarioVersion(scenario_id=s.id, number=last.number + 1)
    ctx.db.add(v)
    ctx.db.flush()
    _copy_changes(ctx, last.id, v.id)
    return v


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
    s = Scenario(workspace_id=ctx.workspace.id, created_by=ctx.user.id, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    ctx.db.add(ScenarioVersion(scenario_id=s.id, number=1))
    ctx.db.flush()
    ctx.audit("scenario.created", s, name=s.name)
    return _summary(ctx, s, _versions(ctx, s.id))


@router.get("/{scenario_id}")
def read(scenario_id: uuid.UUID, ctx: WS()):
    s = ctx.get(Scenario, scenario_id)
    versions = _versions(ctx, s.id)
    return _summary(ctx, s, versions) | {"current": _show_version(ctx, versions[0])}


@router.get("/{scenario_id}/versions/{version_id}")
def read_version(scenario_id: uuid.UUID, version_id: uuid.UUID, ctx: WS()):
    s = ctx.get(Scenario, scenario_id)
    v = ctx.db.get(ScenarioVersion, version_id)
    if not v or v.scenario_id != s.id:
        raise not_found("Version")
    return _show_version(ctx, v)


@router.patch("/{scenario_id}")
def update(scenario_id: uuid.UUID, body: ScenarioPatch, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    for k, v in edits(ctx.db, s, body).items():
        if v is not None or k == "description":
            setattr(s, k, v)
    ctx.db.flush()
    ctx.db.refresh(s)
    return _summary(ctx, s, _versions(ctx, s.id))


@router.delete("/{scenario_id}", status_code=204)
def remove(scenario_id: uuid.UUID, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    ctx.audit("scenario.deleted", s, name=s.name)
    ctx.db.delete(s)


@router.post("/{scenario_id}/duplicate", status_code=201)
def duplicate(scenario_id: uuid.UUID, body: Copy, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    copy = Scenario(workspace_id=ctx.workspace.id, name=body.name, description=s.description, copied_from=s.id, created_by=ctx.user.id)
    ctx.db.add(copy)
    ctx.db.flush()
    v = ScenarioVersion(scenario_id=copy.id, number=1)
    ctx.db.add(v)
    ctx.db.flush()
    _copy_changes(ctx, _versions(ctx, s.id)[0].id, v.id)
    ctx.audit("scenario.duplicated", copy, name=copy.name, source=s.name)
    return _summary(ctx, copy, _versions(ctx, copy.id))


@router.post("/{scenario_id}/save")
def save(scenario_id: uuid.UUID, body: Save, ctx: WS("scenario.edit")):
    """Fix the draft: its changes and the versions of data it was made on."""
    s = ctx.get(Scenario, scenario_id)
    ctx.db.execute(text("select 1 from scenarios where id = :s for update"), {"s": s.id})
    v = _versions(ctx, s.id)[0]
    if v.saved_at:
        raise AtlasError("nothing_to_save", "There are no changes after the last saved version", 409)
    if not ctx.db.scalar(select(func.count()).select_from(ScenarioChange).where(ScenarioChange.version_id == v.id)):
        raise AtlasError("scenario_empty", "Add at least one change first", 409)
    v.baseline = {str(d): str(a) for d, a in load_state(ctx.db, ctx.workspace).versions.items()}
    v.note, v.saved_at, v.saved_by, s.updated_at = body.note, datetime.now(UTC), ctx.user.id, datetime.now(UTC)
    ctx.audit("scenario.saved", s, name=s.name, version=v.number)
    ctx.db.flush()
    return read(scenario_id, ctx)


@router.post("/{scenario_id}/restore/{version_id}")
def restore(scenario_id: uuid.UUID, version_id: uuid.UUID, ctx: WS("scenario.edit")):
    """Start a draft from an older version. An unsaved draft is replaced."""
    s = ctx.get(Scenario, scenario_id)
    source = ctx.db.get(ScenarioVersion, version_id)
    if not source or source.scenario_id != s.id or source.saved_at is None:
        raise not_found("Version")
    d = _draft(ctx, s)
    ctx.db.execute(text("delete from scenario_changes where version_id = :v"), {"v": d.id})
    _copy_changes(ctx, source.id, d.id)
    s.updated_at = datetime.now(UTC)
    ctx.audit("scenario.restored", s, name=s.name, version=source.number)
    ctx.db.flush()
    return read(scenario_id, ctx)


@router.post("/{scenario_id}/changes", status_code=201)
def add_change(scenario_id: uuid.UUID, body: NewChange, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    v = _draft(ctx, s)
    if ctx.db.scalar(select(func.count()).select_from(ScenarioChange).where(ScenarioChange.version_id == v.id)) >= MAX_CHANGES:
        raise AtlasError("too_many", f"A scenario can hold at most {MAX_CHANGES} changes", 422)
    geom = shapely.from_geojson(json.dumps(body.geometry)) if body.geometry else None
    category, kind, name, base = body.category, body.kind, body.name, None
    if body.target_id:
        f = ctx.db.scalar(select(Feature).join(Dataset, Dataset.active_version_id == Feature.version_id).where(Feature.id == body.target_id, Dataset.workspace_id == ctx.workspace.id))
        if not f:
            raise not_found("Object")
        if ctx.db.scalar(select(ScenarioChange.id).where(ScenarioChange.version_id == v.id, ScenarioChange.target_ref == f.id)):
            raise AtlasError("already_changed", "The scenario already changes this object", 409)
        category, kind, name, base = category or f.category, kind or f.kind, name or f.name, f.props
        if geom is None and body.op == "modify":
            geom = to_shape(f.geom)
    if body.op == "remove":
        geom = None
    c = ScenarioChange(version_id=v.id, op=body.op, category=category, kind=kind, name=name, props=_stored_props(body.props, base if body.op == "modify" else None), target_ref=body.target_id,
                       geom=from_shape(geom, 4326) if geom is not None else None, warnings=_check(ctx, v, body.op, category, geom, body.target_id), created_by=ctx.user.id)
    ctx.db.add(c)
    s.updated_at = datetime.now(UTC)
    ctx.audit("scenario.changed", s, name=s.name, op=body.op, category=category)
    ctx.db.flush()
    return {"change": _show_change(ctx, c), "version_id": str(v.id), "number": v.number}


def _change(ctx: Ctx, s: Scenario, change_id: uuid.UUID) -> tuple[ScenarioVersion, ScenarioChange]:
    v = _draft(ctx, s)
    c = ctx.db.get(ScenarioChange, change_id)
    if c and c.version_id != v.id:
        # The id may come from the version that was saved a moment ago: find its copy in the new draft.
        old = ctx.db.get(ScenarioVersion, c.version_id)
        c = ctx.db.scalar(select(ScenarioChange).where(ScenarioChange.version_id == v.id, ScenarioChange.created_at == c.created_at, ScenarioChange.op == c.op, ScenarioChange.name.is_not_distinct_from(c.name))) if old.scenario_id == s.id else None
    if not c:
        raise not_found("Change")
    return v, c


@router.patch("/{scenario_id}/changes/{change_id}")
def edit_change(scenario_id: uuid.UUID, change_id: uuid.UUID, body: ChangePatch, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    v, c = _change(ctx, s, change_id)
    if c.op == "remove":
        raise AtlasError("nothing_to_edit", "A removal has nothing to edit", 409)
    # The scenario is locked by _draft, so nobody else writes between this comparison and the end of the request.
    ctx.db.refresh(c)
    values = {k: getattr(body, k) for k in ("name", "kind") if k in body.model_fields_set}
    if body.props is not None:
        values |= {"levels": f"{body.props.levels:g}" if body.props.levels is not None else None, "note": body.props.note}
    if body.was is not None:
        values = merge(values, body.was, {"name": c.name, "kind": c.kind, "levels": c.props.get("building:levels"), "note": c.props.get("note")})
    c.name, c.kind = values.get("name", c.name), values.get("kind", c.kind)
    props = dict(c.props)
    for key, stored in (("levels", "building:levels"), ("note", "note")):
        if key in values:
            props.pop(stored, None)
            if values[key]:
                props[stored] = values[key]
    c.props = props
    if body.geometry is not None:
        geom = shapely.from_geojson(json.dumps(body.geometry))
        c.warnings = _check(ctx, v, c.op, c.category, geom, c.target_ref, c.id)
        c.geom = from_shape(geom, 4326)
    s.updated_at = datetime.now(UTC)
    ctx.db.flush()
    ctx.db.refresh(c)
    return {"change": _show_change(ctx, c), "version_id": str(v.id), "number": v.number}


@router.delete("/{scenario_id}/changes/{change_id}", status_code=204)
def delete_change(scenario_id: uuid.UUID, change_id: uuid.UUID, ctx: WS("scenario.edit")):
    s = ctx.get(Scenario, scenario_id)
    _, c = _change(ctx, s, change_id)
    ctx.db.delete(c)
    s.updated_at = datetime.now(UTC)
