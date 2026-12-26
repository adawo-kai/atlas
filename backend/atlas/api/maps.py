"""Map workspace: layers, vector tiles, objects, saved views."""
import gzip
import json
import math
import time
import uuid
from collections import OrderedDict
from typing import Annotated, Literal

import shapely
from fastapi import APIRouter, Request, Response
from geoalchemy2.shape import from_shape, to_shape
from pydantic import Field, field_validator
from sqlalchemy import delete, func, or_, select, text

from ..access import WS, Ctx
from ..analytics.core import check_geometry
from ..errors import AtlasError, not_found
from ..geo import crs
from ..geo.effective import resolve_area
from ..geo.ingest import GROUPS, add_layers
from ..models import CATEGORIES, AnalysisRun, Dataset, DatasetVersion, Feature, Layer, LayerSet, MapView, Scenario, ScenarioVersion, User
from .common import Body, Limit, Name, Offset, Patch, Text, Title, iso, merge, page

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["map"])
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Category = Literal[CATEGORIES]


Zoom = Annotated[float, Field(ge=0, le=24)]


class Style(Body):
    color: Color | None = None
    outline: Color | None = None
    width: Annotated[float, Field(ge=0.2, le=12)] | None = None
    radius: Annotated[float, Field(ge=1, le=24)] | None = None
    extrude: bool | None = None  # buildings with known storeys are drawn in 3D
    label: bool | None = None
    dash: bool | None = None


class LayerFilter(Body):
    """Shown objects: those whose type is in the list and whose name contains the text."""
    kinds: Annotated[list[Annotated[str, Field(max_length=80)]], Field(max_length=50)] = []
    name: Annotated[str, Field(max_length=100)] = ""


class LayerPatch(Patch):
    name: Title | None = None
    description: Text | None = None
    group: Literal["urban", "mobility", "environment", "custom"] | None = None
    visible: bool | None = None
    opacity: Annotated[float, Field(ge=0, le=1)] | None = None
    style: Style | None = None
    filter: LayerFilter | None = None
    min_zoom: Zoom | None = None
    max_zoom: Zoom | None = None


class NewLayer(Body):
    name: Title
    dataset_id: uuid.UUID | None = None
    category: Category | None = None
    run_id: uuid.UUID | None = None


class Order(Body):
    ids: Annotated[list[uuid.UUID], Field(max_length=500)]
    was: Annotated[list[uuid.UUID], Field(max_length=500)] | None = None  # the order the person saw


class NewSet(Body):
    name: Name
    description: Text | None = None


class SetPatch(Patch):
    name: Name | None = None
    description: Text | None = None
    capture: bool = False  # replace the stored settings with the present ones
    revision: int | None = None


class Apply(Body):
    seen: Annotated[dict[uuid.UUID, int], Field(max_length=500)] | None = None  # revisions of the layers the person saw


class NewFeature(Body):
    category: Category
    name: Annotated[str, Field(max_length=300)] | None = None
    kind: Annotated[str, Field(max_length=80)] | None = None
    note: Annotated[str, Field(max_length=1000)] | None = None
    geometry: dict

    @field_validator("geometry")
    @classmethod
    def _geometry(cls, v):
        return check_geometry(v, ("Point", "LineString", "Polygon", "MultiPolygon"))


class ViewState(Body):
    center: Annotated[list[float], Field(min_length=2, max_length=2)]
    zoom: Annotated[float, Field(ge=0, le=24)]
    bearing: Annotated[float, Field(ge=-360, le=360)] = 0
    pitch: Annotated[float, Field(ge=0, le=85)] = 0
    basemap: Annotated[str, Field(max_length=30)] = "atlas"
    visible: Annotated[list[uuid.UUID], Field(max_length=500)] = []


class NewView(Body):
    name: Name
    state: ViewState


def show_layer(x: Layer, d: Dataset | None = None) -> dict:
    style = dict(x.style or {})
    return {"id": str(x.id), "name": x.name, "description": x.description, "group": x.group, "category": x.category, "filter": style.pop("filter", None), "style": style, "visible": x.visible, "opacity": x.opacity, "position": x.position,
            "min_zoom": x.min_zoom, "max_zoom": x.max_zoom, "revision": x.revision, "updated_at": iso(x.updated_at),
            "dataset_id": str(x.dataset_id) if x.dataset_id else None, "run_id": str(x.run_id) if x.run_id else None, "version_id": str(d.active_version_id) if d and d.active_version_id else None,
            "source": {"dataset": d.name, "provider": d.provider, "attribution": d.attribution, "license": d.license, "synthetic": d.is_synthetic} if d else None}


# What a version of data holds, by category: {count, kinds, geometry}. A version never changes, so it is counted once in the life of the process.
_contents: OrderedDict[uuid.UUID, dict] = OrderedDict()


def _content(ctx: Ctx, versions: set[uuid.UUID]) -> dict:
    out = {v: _contents[v] for v in versions if v in _contents}
    if missing := versions - set(out):
        for v in missing:
            out[v] = {}
        for v, c, k, dim, n in ctx.db.execute(select(Feature.version_id, Feature.category, Feature.kind, func.ST_Dimension(Feature.geom), func.count()).where(Feature.version_id.in_(missing)).group_by(Feature.version_id, Feature.category, Feature.kind, func.ST_Dimension(Feature.geom))):
            x = out[v].setdefault(c, {"count": 0, "kinds": {}, "geometry": {}})
            x["count"] += n
            x["kinds"][k] = x["kinds"].get(k, 0) + n
            shape = ("point", "line", "polygon")[dim]
            x["geometry"][shape] = x["geometry"].get(shape, 0) + n
        for v in missing:
            for x in out[v].values():
                x["kinds"] = [{"kind": k, "count": n} for k, n in sorted(x["kinds"].items(), key=lambda i: -i[1])[:20]]
            _contents[v] = out[v]
        while len(_contents) > 500:
            _contents.popitem(last=False)
    return out


def _stack(ctx: Ctx) -> list[Layer]:
    return list(ctx.db.scalars(select(Layer).where(Layer.workspace_id == ctx.workspace.id).order_by(Layer.position, Layer.name, Layer.id)))


def _lock_stack(ctx: Ctx) -> list[Layer]:
    """Order and sets concern all layers at once, so such requests wait for each other."""
    ctx.db.execute(text("select 1 from workspaces where id = :w for update"), {"w": ctx.workspace.id})
    return list(ctx.db.scalars(select(Layer).where(Layer.workspace_id == ctx.workspace.id).order_by(Layer.position, Layer.name, Layer.id).with_for_update().execution_options(populate_existing=True)))


@router.get("/layers")
def layers(ctx: WS()):
    rows = ctx.db.execute(select(Layer, Dataset).outerjoin(Dataset, Dataset.id == Layer.dataset_id).where(Layer.workspace_id == ctx.workspace.id).order_by(Layer.position, Layer.name, Layer.id)).all()
    content = _content(ctx, {d.active_version_id for _, d in rows if d and d.active_version_id})
    out = []
    for x, d in rows:
        has = content.get(d.active_version_id, {}).get(x.category, {}) if d else {}
        out.append({**show_layer(x, d), "count": has.get("count", 0) if d else None, "kinds": has.get("kinds", []), "geometry": has.get("geometry", {})})
    return {"items": out}


def _top(ctx: Ctx) -> int:
    return (ctx.db.scalar(select(func.max(Layer.position)).where(Layer.workspace_id == ctx.workspace.id)) or 0) + 1


@router.post("/layers", status_code=201)
def new_layer(body: NewLayer, ctx: WS("map.edit")):
    d = None
    if (body.dataset_id is None) == (body.run_id is None):
        raise AtlasError("layer_source", "A layer shows either a dataset or an analysis result", 422)
    if body.dataset_id:
        d = ctx.get(Dataset, body.dataset_id)
        if not body.category:
            raise AtlasError("layer_source", "Choose a category of the dataset", 422)
    else:
        run = ctx.get(AnalysisRun, body.run_id, "Analysis")
        if not run.geo:
            raise AtlasError("run_without_map", "This analysis has no map result", 422)
    x = Layer(workspace_id=ctx.workspace.id, name=body.name, dataset_id=body.dataset_id, run_id=body.run_id, category=body.category, group="custom" if body.run_id else GROUPS.get(body.category, "custom"), position=_top(ctx), updated_by=ctx.user.id)
    ctx.db.add(x)
    ctx.db.flush()
    ctx.audit("layer.created", x, name=x.name)
    return show_layer(x, d)


@router.post("/layers/{layer_id}/duplicate", status_code=201)
def duplicate_layer(layer_id: uuid.UUID, body: NewSet, ctx: WS("map.edit")):
    """A second layer over the same data, for example with another filter and colour."""
    x = ctx.get(Layer, layer_id)
    copy = Layer(workspace_id=x.workspace_id, dataset_id=x.dataset_id, run_id=x.run_id, name=body.name, description=body.description or x.description, group=x.group, category=x.category, style=dict(x.style or {}),
                 visible=x.visible, opacity=x.opacity, min_zoom=x.min_zoom, max_zoom=x.max_zoom, position=_top(ctx), updated_by=ctx.user.id)
    ctx.db.add(copy)
    ctx.db.flush()
    ctx.audit("layer.created", copy, name=copy.name)
    return show_layer(copy, ctx.db.get(Dataset, copy.dataset_id) if copy.dataset_id else None)


@router.put("/layers/order", status_code=204)
def order(body: Order, ctx: WS("map.edit")):
    """Ids from the bottom layer to the top one."""
    stack = _lock_stack(ctx)
    found = {x.id: x for x in stack}
    if body.was is not None and body.was != list(found):
        raise AtlasError("order_changed", "Somebody else has moved, added or removed layers meanwhile", 409, {"now": [str(i) for i in found]})
    if len(body.ids) != len(found) or set(body.ids) != set(found):
        raise AtlasError("order_incomplete", "The list must contain every layer of the workspace once", 409)
    for i, layer_id in enumerate(body.ids):
        found[layer_id].position = i


@router.patch("/layers/{layer_id}")
def update_layer(layer_id: uuid.UUID, body: LayerPatch, ctx: WS("map.edit")):
    x = ctx.get(Layer, layer_id)
    ctx.db.refresh(x, with_for_update=True)
    if body.was is not None:
        now = show_layer(x)
        values = body.model_dump(exclude_unset=True, exclude={"was"})
        if body.style is not None:
            values["style"] = body.style.model_dump(exclude_none=True)
        if "filter" in values and not (values["filter"] and (values["filter"]["kinds"] or values["filter"]["name"])):
            values["filter"] = None
        values = merge(values, body.was, {k: now[k] for k in values})
    else:
        values = body.model_dump(exclude_unset=True, exclude={"was"})
        if body.style is not None:
            values["style"] = body.style.model_dump(exclude_none=True)
    style = dict(x.style or {})
    if values.get("style") is not None:
        style = {**values["style"], **({"filter": style["filter"]} if "filter" in style else {})}
    if "filter" in values:
        style.pop("filter", None)
        f = values["filter"]
        if f and (f["kinds"] or f["name"]):
            style["filter"] = f
    before = {c.name: getattr(x, c.key) for c in Layer.__mapper__.columns}
    x.style = style
    for k, v in values.items():
        if k not in ("style", "filter") and (v is not None or k == "description"):
            setattr(x, k, v)
    if x.min_zoom >= x.max_zoom:
        raise AtlasError("zoom_range", "The first zoom level must be smaller than the last one", 422)
    changed = [k for k, v in before.items() if getattr(x, k) != v]
    if changed:
        x.revision, x.updated_by = x.revision + 1, ctx.user.id
        if set(changed) - {"visible", "opacity"}:
            ctx.audit("layer.updated", x, name=x.name, fields=changed)
    ctx.db.flush()
    ctx.db.refresh(x)
    return show_layer(x, ctx.db.get(Dataset, x.dataset_id) if x.dataset_id else None)


@router.delete("/layers/{layer_id}", status_code=204)
def delete_layer(layer_id: uuid.UUID, ctx: WS("map.edit"), revision: int | None = None):
    x = ctx.get(Layer, layer_id)
    ctx.db.refresh(x, with_for_update=True)
    if revision is not None and revision != x.revision:
        raise AtlasError("changed_elsewhere", "Somebody else has changed this meanwhile", 409, {"now": {}, "revision": x.revision})
    ctx.audit("layer.deleted", x, name=x.name)
    ctx.db.delete(x)


# ——— saved settings of all layers
KEPT = ("name", "description", "group", "style", "visible", "opacity", "min_zoom", "max_zoom")


def _capture(ctx: Ctx) -> list[dict]:
    return [{"id": str(x.id), **{k: getattr(x, k) for k in KEPT}} for x in _stack(ctx)]


def _show_set(s: LayerSet, author: str | None) -> dict:
    return {"id": str(s.id), "name": s.name, "description": s.description, "revision": s.revision, "layers": [{"id": x["id"], "name": x["name"], "visible": x["visible"]} for x in s.layers], "created_by": author, "updated_at": iso(s.updated_at)}


def _set_name(ctx: Ctx, name: str, own: uuid.UUID | None = None) -> str:
    if ctx.db.scalar(select(LayerSet.id).where(LayerSet.workspace_id == ctx.workspace.id, LayerSet.name == name, LayerSet.id != own if own else LayerSet.id.is_not(None))):
        raise AtlasError("name_taken", "There is already one with this name", 409)
    return name


@router.get("/layer-sets")
def layer_sets(ctx: WS(), limit: Limit = 100, offset: Offset = 0):
    return page(ctx.db, select(LayerSet, User.name.label("author")).outerjoin(User, User.id == LayerSet.created_by).where(LayerSet.workspace_id == ctx.workspace.id).order_by(LayerSet.name), limit, offset, lambda r: _show_set(r[0], r[1]))


@router.post("/layer-sets", status_code=201)
def new_set(body: NewSet, ctx: WS("map.edit")):
    s = LayerSet(workspace_id=ctx.workspace.id, name=_set_name(ctx, body.name), description=body.description, layers=_capture(ctx), created_by=ctx.user.id)
    ctx.db.add(s)
    ctx.db.flush()
    ctx.db.refresh(s)
    ctx.audit("layer_set.created", s, name=s.name)
    return _show_set(s, ctx.user.name)


@router.patch("/layer-sets/{set_id}")
def update_set(set_id: uuid.UUID, body: SetPatch, ctx: WS("map.edit")):
    s = ctx.get(LayerSet, set_id, "Layer settings")
    ctx.db.refresh(s, with_for_update=True)
    if body.revision is not None and body.revision != s.revision:
        raise AtlasError("changed_elsewhere", "Somebody else has changed this meanwhile", 409, {"now": {}, "revision": s.revision})
    values = body.model_dump(exclude_unset=True, include={"name", "description"})
    if body.was is not None:
        values = merge(values, body.was, {k: getattr(s, k) for k in values})
    if values.get("name"):
        s.name = _set_name(ctx, values["name"], s.id)
    if "description" in values:
        s.description = values["description"]
    if body.capture:
        s.layers = _capture(ctx)
        ctx.audit("layer_set.updated", s, name=s.name)
    s.revision += 1
    ctx.db.flush()
    ctx.db.refresh(s)
    return _show_set(s, ctx.db.scalar(select(User.name).where(User.id == s.created_by)))


@router.post("/layer-sets/{set_id}/duplicate", status_code=201)
def duplicate_set(set_id: uuid.UUID, body: NewSet, ctx: WS("map.edit")):
    s = ctx.get(LayerSet, set_id, "Layer settings")
    copy = LayerSet(workspace_id=s.workspace_id, name=_set_name(ctx, body.name), description=body.description or s.description, layers=s.layers, created_by=ctx.user.id)
    ctx.db.add(copy)
    ctx.db.flush()
    ctx.db.refresh(copy)
    ctx.audit("layer_set.created", copy, name=copy.name)
    return _show_set(copy, ctx.user.name)


@router.post("/layer-sets/{set_id}/apply")
def apply_set(set_id: uuid.UUID, ctx: WS("map.edit"), body: Apply | None = None):
    """Bring the layers to the stored state. Layers that were added later stay as they are, above the others; removed ones are not made again."""
    s = ctx.get(LayerSet, set_id, "Layer settings")
    stack = _lock_stack(ctx)
    if body and body.seen is not None and body.seen != {x.id: x.revision for x in stack}:
        raise AtlasError("layers_changed", "Somebody else has changed the layers meanwhile", 409)
    found, stored = {str(x.id): x for x in stack}, list(s.layers)
    known = [x for x in stored if x["id"] in found]
    for kept in known:
        x = found[kept["id"]]
        if any(getattr(x, k) != kept[k] for k in KEPT):
            x.revision, x.updated_by = x.revision + 1, ctx.user.id
            for k in KEPT:
                setattr(x, k, kept[k])
    later = [x for x in stack if str(x.id) not in {k["id"] for k in stored}]
    for i, x in enumerate([*(found[k["id"]] for k in known), *later]):
        x.position = i
    ctx.audit("layer_set.applied", s, name=s.name)
    return {"applied": len(known), "missing": [x["name"] for x in stored if x["id"] not in found], "later": len(later)}


@router.delete("/layer-sets/{set_id}", status_code=204)
def delete_set(set_id: uuid.UUID, ctx: WS("map.edit")):
    s = ctx.get(LayerSet, set_id, "Layer settings")
    ctx.audit("layer_set.deleted", s, name=s.name)
    ctx.db.delete(s)


# How tiles are drawn. This affects only the picture, never calculations. Raise TILE_RULES after a change here: stored tiles of older rules are ignored.
# From far away (zoom < 13) one object cannot be pointed at, so ids are left out and small shapes become rectangles; shapes under a pixel are not drawn.
TILE_RULES = 2
TILE = text("""
with t as (select ST_TileEnvelope(:z, :x, :y) env, ST_Transform(ST_TileEnvelope(:z, :x, :y, margin => 0.03), 4326) box),
f as (select *, case when ST_Dimension(geom) > 0 then greatest(ST_XMax(geom) - ST_XMin(geom), ST_YMax(geom) - ST_YMin(geom)) end as size
        from features, t where version_id = :v and category = :c and geom && t.box),
q as (select case when :z >= 13 then f.id::text end as id, f.name, f.kind,
             -- The name of a large area is written once, in the tile that holds its middle, and not in every tile it crosses.
             case when f.category in ('boundary', 'park') and ST_Contains(ST_Transform(f.env, 4326), ST_PointOnSurface(ST_Intersection(f.geom, (select extent from workspaces where id = :ws)))) then f.name end as label, case when f.category = 'building' and f.props->>'building:levels' ~ '^[0-9]{1,3}(\\.[0-9]+)?$' then (f.props->>'building:levels')::float end as levels,
             ST_AsMVTGeom(ST_Transform(case when :z < 13 and f.size < :px * 3 and ST_Dimension(f.geom) = 2 then ST_Envelope(f.geom) else f.geom end, 3857), f.env, 4096, 96, true) as geom
        from f where :px = 0 or f.size is null or f.size >= :px)
select ST_AsMVT(q, 'data', 4096, 'geom') from q where geom is not null""")
# Streets of a whole city in one tile: the pieces of a street become one line without the bends that no screen can show.
STREETS = text("""
with t as (select ST_TileEnvelope(:z, :x, :y) env, ST_Transform(ST_TileEnvelope(:z, :x, :y, margin => 0.03), 4326) box),
q as (select f.name, f.kind, ST_AsMVTGeom(ST_Simplify(ST_LineMerge(ST_Collect(ST_Transform(f.geom, 3857))), 40075016 / (512 * 2.0 ^ :z) / 2), t.env, 4096, 96, true) as geom
        from features f, t where f.version_id = :v and f.category = :c and f.geom && t.box and ST_Dimension(f.geom) = 1 group by f.kind, f.name, t.env)
select ST_AsMVT(q, 'data', 4096, 'geom') from q where geom is not null""")
SLOW_TILE_S = 0.05


@router.get("/tiles/{version_id}/{category}/{z}/{x}/{y}", response_class=Response)
def tile(version_id: uuid.UUID, category: Category, z: int, x: int, y: int, request: Request, ctx: WS()):
    if not (0 <= z <= 20 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise not_found("Tile")
    if not ctx.db.scalar(select(DatasetVersion.id).join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(DatasetVersion.id == version_id, Dataset.workspace_id == ctx.workspace.id)):
        raise not_found("Tile")
    at = {"z": z, "x": x, "y": y, "v": version_id, "c": category}
    data = ctx.db.scalar(text("select data from tile_cache where version_id = :v and category = :c and z = :z and x = :x and y = :y and rules = :r"), at | {"r": TILE_RULES})
    if data is None:
        started = time.perf_counter()
        if z < 12 and category in ("road", "path"):
            data = ctx.db.scalar(STREETS, at)
        else:
            data = ctx.db.scalar(TILE, at | {"px": 0 if z >= 14 else 360 / (512 * 2**z) * 1.2, "ws": ctx.workspace.id})
        data = gzip.compress(bytes(data or b""), 5)  # stored and sent like this, about a third of the size
        if time.perf_counter() - started > SLOW_TILE_S:
            # Read from the versions once more: this one may have been deleted while the tile was drawn.
            ctx.db.execute(text("""insert into tile_cache(version_id, category, z, x, y, rules, data) select id, :c, :z, :x, :y, :r, :data from dataset_versions where id = :v for key share
                on conflict (version_id, category, z, x, y) do update set rules = excluded.rules, data = excluded.data, created_at = now()"""), at | {"r": TILE_RULES, "data": data})
    headers = {"Cache-Control": "private, max-age=300", "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
    else:
        data = gzip.decompress(data)
    return Response(bytes(data), media_type="application/vnd.mapbox-vector-tile", headers=headers)


# ——— objects
def measures(ctx: Ctx, geom) -> dict:
    m = crs.transform(geom, 4326, ctx.workspace.metric_srid)
    c = geom.representative_point()
    out = {"lon": round(c.x, 6), "lat": round(c.y, 6)}
    if m.area:
        out |= {"area_m2": round(m.area, 1), "perimeter_m": round(m.length, 1)}
    elif m.length:
        out |= {"length_m": round(m.length, 1)}
    return out


@router.get("/features/search")
def search(ctx: WS(), q: Annotated[str, Field(min_length=2, max_length=100)], limit: Limit = 20):
    pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = ctx.db.execute(select(Feature.id, Feature.name, Feature.category, Feature.kind, Dataset.name, func.ST_AsGeoJSON(func.ST_PointOnSurface(Feature.geom), 6), func.ST_AsGeoJSON(func.ST_Envelope(Feature.geom), 6))
                          .join(Dataset, Dataset.active_version_id == Feature.version_id).where(Dataset.workspace_id == ctx.workspace.id, or_(Feature.name.ilike(pattern), Feature.kind.ilike(pattern)))
                          .order_by(func.lower(Feature.name) != q.strip().lower(), func.similarity(Feature.name, q).desc().nulls_last(), Feature.name, Feature.id).limit(limit)).all()
    return {"items": [{"id": str(i), "name": n, "category": c, "kind": k, "dataset": d, "point": json.loads(p)["coordinates"], "bbox": list(shapely.from_geojson(b).bounds)} for i, n, c, k, d, p, b in rows]}


@router.get("/features/{feature_id}")
def read_feature(feature_id: uuid.UUID, ctx: WS()):
    row = ctx.db.execute(select(Feature, DatasetVersion, Dataset).join(DatasetVersion, DatasetVersion.id == Feature.version_id).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                         .where(Feature.id == feature_id, Dataset.workspace_id == ctx.workspace.id)).first()
    if not row:
        raise not_found("Object")
    f, v, d = row
    geom = to_shape(f.geom)
    simple = geom if shapely.get_num_coordinates(geom) < 20000 else geom.simplify(0.00002)
    author = ctx.db.get(User, f.created_by) if f.origin == "manual" and f.created_by else None
    return {"id": str(f.id), "name": f.name, "category": f.category, "kind": f.kind, "source_ref": f.source_ref, "origin": f.origin, "props": f.props, "geometry_type": geom.geom_type, "measures": measures(ctx, geom),
            "geometry": json.loads(shapely.to_geojson(simple)), "created_at": iso(f.created_at), "created_by": author.name if author else None,
            "dataset": {"id": str(d.id), "name": d.name, "provider": d.provider, "source_url": d.source_url, "license": d.license, "attribution": d.attribution, "scale_note": d.scale_note, "limitations": d.limitations, "synthetic": d.is_synthetic},
            "version": {"id": str(v.id), "number": v.number, "observed_on": v.observed_on.isoformat() if v.observed_on else None, "imported_at": iso(v.created_at), "current": v.id == d.active_version_id}}


@router.post("/features", status_code=201)
def add_feature(body: NewFeature, ctx: WS("data.edit")):
    """An object drawn by hand. It goes to its own dataset, so drawn objects are never mixed with imported sources."""
    geom = shapely.from_geojson(json.dumps(body.geometry))
    if not geom.is_valid:
        raise AtlasError("geometry_invalid", "The outline crosses itself", 422)
    if not to_shape(ctx.workspace.extent).intersects(geom):
        raise AtlasError("outside_workspace", "The object is outside the workspace", 422)
    # The workspace row is locked so that two first objects do not create two datasets.
    ctx.db.execute(text("select 1 from workspaces where id = :w for update"), {"w": ctx.workspace.id})
    d = ctx.db.scalar(select(Dataset).where(Dataset.workspace_id == ctx.workspace.id, Dataset.origin == "manual"))
    if not d:
        ru = ctx.org.default_locale == "ru"
        d = Dataset(org_id=ctx.org.id, workspace_id=ctx.workspace.id, name="Нарисовано вручную" if ru else "Drawn by hand", category="mixed", origin="manual", provider=ctx.org.name, created_by=ctx.user.id,
                    description="Объекты, добавленные участниками на карте" if ru else "Objects added on the map by members")
        ctx.db.add(d)
        ctx.db.flush()
        v = DatasetVersion(dataset_id=d.id, number=1, created_by=ctx.user.id)
        ctx.db.add(v)
        ctx.db.flush()
        d.active_version_id = v.id
    v = _next_version(ctx, d)
    f = Feature(version_id=v.id, category=body.category, kind=body.kind, name=body.name, props={"note": body.note} if body.note else {}, origin="manual", geom=from_shape(geom, 4326), created_by=ctx.user.id)
    ctx.db.add(f)
    v.feature_count += 1
    ctx.db.flush()
    add_layers(ctx.db, ctx.workspace, d, [body.category])
    ctx.audit("feature.created", f, name=f.name or body.category)
    return read_feature(f.id, ctx)


def _next_version(ctx: Ctx, d: Dataset) -> DatasetVersion:
    """Start a new version before a change. Tiles, cached networks and saved scenarios refer to versions by id, so a version that was seen never changes.
    The old one stays, with copies of its objects, only when a saved scenario is pinned to it."""
    old = ctx.db.get(DatasetVersion, d.active_version_id)
    fresh = DatasetVersion(dataset_id=d.id, number=old.number + 1, created_by=ctx.user.id, feature_count=old.feature_count, geometry_types=old.geometry_types, attributes=old.attributes)
    ctx.db.add(fresh)
    ctx.db.flush()
    ctx.db.execute(text("update features set version_id = :new where version_id = :old"), {"new": fresh.id, "old": old.id})
    d.active_version_id = fresh.id
    ctx.db.flush()
    if ctx.db.scalar(select(ScenarioVersion.id).join(Scenario, Scenario.id == ScenarioVersion.scenario_id).where(Scenario.workspace_id == ctx.workspace.id, ScenarioVersion.baseline[str(d.id)].astext == str(old.id)).limit(1)):
        ctx.db.execute(text("""insert into features(id, copied_from, version_id, category, kind, name, source_ref, props, origin, geom, created_at, created_by)
            select gen_random_uuid(), id, :old, category, kind, name, source_ref, props, origin, geom, created_at, created_by from features where version_id = :new"""), {"new": fresh.id, "old": old.id})
        # The objects went on to the new version with their ids, the copies stay: saved scenarios built on the old version now mean the copies.
        ctx.db.execute(text("""update scenario_changes c set target_ref = f.id from features f, scenario_versions v
            where f.version_id = :old and f.copied_from = c.target_ref and v.id = c.version_id and v.baseline ->> :d = :o"""), {"old": old.id, "d": str(d.id), "o": str(old.id)})
    else:
        ctx.db.delete(old)
        ctx.db.flush()
    return fresh


@router.delete("/features/{feature_id}", status_code=204)
def remove_feature(feature_id: uuid.UUID, ctx: WS("data.edit")):
    row = ctx.db.execute(select(Feature, DatasetVersion, Dataset).join(DatasetVersion, DatasetVersion.id == Feature.version_id).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                         .where(Feature.id == feature_id, Dataset.workspace_id == ctx.workspace.id)).first()
    if not row:
        raise not_found("Object")
    f, v, d = row
    if f.origin != "manual":
        raise AtlasError("imported_object", "Imported objects are not edited here. Propose the change in a scenario or import a new version.", 409)
    ctx.audit("feature.deleted", f, name=f.name or f.category)
    v = _next_version(ctx, d)
    ctx.db.execute(delete(Feature).where(Feature.id == feature_id))
    v.feature_count -= 1


@router.get("/areas")
def areas(ctx: WS()):
    """Mapped districts that can be chosen as a study area."""
    rows = ctx.db.execute(select(Feature.id, Feature.name, func.ST_AsGeoJSON(func.ST_Envelope(Feature.geom), 6)).join(Dataset, Dataset.active_version_id == Feature.version_id)
                          .where(Dataset.workspace_id == ctx.workspace.id, Feature.category == "boundary", Feature.name.is_not(None)).order_by(Feature.name)).all()
    out = []
    for i, n, b in rows:
        try:
            m2 = resolve_area(ctx.db, ctx.workspace, {"type": "feature", "id": str(i)}).m2
        except AtlasError:
            continue  # lies outside the workspace
        out.append({"id": str(i), "name": n, "bbox": list(shapely.from_geojson(b).bounds), "area_m2": round(m2)})
    return {"items": out}


# ——— saved views
@router.get("/views")
def views(ctx: WS(), limit: Limit = 100, offset: Offset = 0):
    return page(ctx.db, select(MapView, User.name.label("author")).outerjoin(User, User.id == MapView.created_by).where(MapView.workspace_id == ctx.workspace.id).order_by(MapView.name), limit, offset,
                lambda r: {"id": str(r[0].id), "name": r[0].name, "state": r[0].state, "created_by": r[1], "created_at": iso(r[0].created_at)})


@router.post("/views", status_code=201)
def new_view(body: NewView, ctx: WS("comment")):
    if not all(math.isfinite(c) for c in body.state.center):
        raise AtlasError("validation_error", "The map position is not valid", 422)
    v = MapView(workspace_id=ctx.workspace.id, name=body.name, state=body.state.model_dump(mode="json"), created_by=ctx.user.id)
    ctx.db.add(v)
    ctx.db.flush()
    return {"id": str(v.id), "name": v.name, "state": v.state, "created_by": ctx.user.name, "created_at": iso(v.created_at)}


@router.delete("/views/{view_id}", status_code=204)
def delete_view(view_id: uuid.UUID, ctx: WS("comment")):
    v = ctx.get(MapView, view_id)
    if v.created_by != ctx.user.id:
        ctx.need("map.edit")
    ctx.db.delete(v)
