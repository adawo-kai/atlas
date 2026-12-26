import uuid
from typing import Annotated, Literal

import shapely
from fastapi import APIRouter
from geoalchemy2.shape import from_shape, to_shape
from pydantic import Field
from sqlalchemy import delete, func, select, text

from .. import jobs, storage, texts
from ..access import ORG, WS, Ctx, permissions_of
from ..demo.build import new_demo_workspace
from ..errors import AtlasError, not_found
from ..geo import crs
from ..models import AnalysisRun, AuditLog, Dataset, DatasetVersion, Job, Membership, Report, Scenario, User, Workspace, WorkspaceMember
from .common import Body, Limit, Name, Offset, Patch, Text, edits, iso, page

router = APIRouter(tags=["workspaces"])
MAX_KM2 = 5000


class NewWorkspace(Body):
    name: Name
    city: Name
    country: Annotated[str, Field(max_length=80)] | None = None
    description: Text | None = None
    bbox: Annotated[list[float], Field(min_length=4, max_length=4, description="west, south, east, north in degrees")]
    visibility: Literal["org", "restricted"] = "org"


class WorkspacePatch(Patch):
    name: Name | None = None
    city: Name | None = None
    country: Annotated[str, Field(max_length=80)] | None = None
    description: Text | None = None
    visibility: Literal["org", "restricted"] | None = None


class MemberRole(Body):
    role: Literal["admin", "planner", "analyst", "editor", "viewer"]


class Confirm(Body):
    name: Annotated[str, Field(max_length=120)]


def show(ws: Workspace, role: str | None = None) -> dict:
    extent = to_shape(ws.extent)
    out = {"id": str(ws.id), "org_id": str(ws.org_id), "name": ws.name, "city": ws.city, "country": ws.country, "description": ws.description, "bbox": list(extent.bounds),
           "metric_srid": ws.metric_srid, "visibility": ws.visibility, "is_demo": ws.is_demo, "created_at": iso(ws.created_at), "updated_at": iso(ws.updated_at)}
    return out | ({"role": role, "permissions": permissions_of(role)} if role else {})


@router.get("/organizations/{org_id}/workspaces")
def list_workspaces(ctx: ORG()):
    q = select(Workspace).where(Workspace.org_id == ctx.org.id).order_by(Workspace.name)
    if not ctx.can("workspace.manage"):
        mine = select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == ctx.user.id)
        q = q.where((Workspace.visibility == "org") | Workspace.id.in_(mine))
    found = list(ctx.db.scalars(q))
    ids = [w.id for w in found]
    counts = dict(ctx.db.execute(select(Dataset.workspace_id, func.count()).where(Dataset.workspace_id.in_(ids)).group_by(Dataset.workspace_id)).all())
    features = dict(ctx.db.execute(select(Dataset.workspace_id, func.sum(DatasetVersion.feature_count)).join(DatasetVersion, DatasetVersion.id == Dataset.active_version_id)
                                   .where(Dataset.workspace_id.in_(ids)).group_by(Dataset.workspace_id)).all())
    busy = {ws: str(job) for ws, job in ctx.db.execute(select(Job.workspace_id, Job.id).where(Job.workspace_id.in_(ids), Job.kind == "demo", Job.status.in_(("queued", "running"))))}
    return {"items": [{**show(w), "datasets": counts.get(w.id, 0), "features": features.get(w.id, 0), "loading_job": busy.get(w.id)} for w in found]}


@router.post("/organizations/{org_id}/workspaces", status_code=201)
def create(body: NewWorkspace, ctx: ORG("workspace.create")):
    west, south, east, north = body.bbox
    if not (-180 <= west < east <= 180 and -80 <= south < north <= 84):
        raise AtlasError("bbox_invalid", "The area must be given as west, south, east, north in degrees", 422)
    srid = crs.metric_srid_for((west + east) / 2, (south + north) / 2)
    box = shapely.box(west, south, east, north)
    km2 = crs.transform(box, 4326, srid).area / 1e6
    if not 0.01 <= km2 <= MAX_KM2:
        raise AtlasError("bbox_size", f"The area must be between 0.01 and {MAX_KM2} km²", 422, {"km2": round(km2, 2)})
    ws = Workspace(org_id=ctx.org.id, created_by=ctx.user.id, extent=from_shape(box, 4326), metric_srid=srid, **body.model_dump(exclude={"bbox"}))
    ctx.db.add(ws)
    ctx.db.flush()
    if ws.visibility == "restricted" and not ctx.can("workspace.manage"):
        ctx.db.add(WorkspaceMember(workspace_id=ws.id, user_id=ctx.user.id, role=ctx.role))
    ctx.workspace = ws
    ctx.audit("workspace.created", ws, name=ws.name)
    return show(ws, ctx.role)


@router.post("/organizations/{org_id}/demo", status_code=202)
def create_demo(ctx: ORG("workspace.create")):
    if ctx.db.scalar(select(func.count()).select_from(Workspace).where(Workspace.org_id == ctx.org.id, Workspace.is_demo)) >= 5:
        raise AtlasError("too_many", "There are already five demonstration workspaces", 422)
    ws = new_demo_workspace(ctx.db, ctx.org, ctx.user)
    ctx.workspace = ws
    job = jobs.enqueue(ctx.db, ws, "demo", {"name": ws.name}, ctx.user.id)
    ctx.audit("workspace.created", ws, name=ws.name, demo=True)
    return {"workspace": show(ws, ctx.role), "job_id": str(job.id)}


@router.get("/workspaces/{workspace_id}")
def read(ctx: WS()):
    return show(ctx.workspace, ctx.role) | {"organization": {"id": str(ctx.org.id), "name": ctx.org.name}}


@router.patch("/workspaces/{workspace_id}")
def update(body: WorkspacePatch, ctx: WS("workspace.manage")):
    values = {k: v for k, v in edits(ctx.db, ctx.workspace, body).items() if v is not None or k in ("country", "description")}
    for k, v in values.items():
        setattr(ctx.workspace, k, v)
    ctx.audit("workspace.updated", ctx.workspace, fields=list(values))
    ctx.db.flush()
    ctx.db.refresh(ctx.workspace)
    return show(ctx.workspace, ctx.role)


@router.post("/workspaces/{workspace_id}/delete", status_code=204)
def remove(body: Confirm, ctx: WS("workspace.manage")):
    """Deletes the workspace with its data, scenarios and reports. The name must be repeated."""
    if body.name != ctx.workspace.name:
        raise AtlasError("confirmation_wrong", "The name does not match", 422)
    keys = [p["file_key"] for p in ctx.db.scalars(select(Job.payload).where(Job.workspace_id == ctx.workspace.id)) if p.get("file_key")]
    ws, ctx.workspace = ctx.workspace, None
    ctx.audit("workspace.deleted", ws, name=ws.name)
    ctx.db.flush()
    ctx.db.execute(text("set local statement_timeout = 120000"))
    ctx.db.delete(ws)
    ctx.db.flush()
    for k in keys:
        storage.delete(k)


@router.get("/workspaces/{workspace_id}/overview")
def overview(ctx: WS()):
    """What the start screen shows: size of the data, the latest whole-area results, what is running."""
    db, ws = ctx.db, ctx.workspace.id
    count = lambda model: db.scalar(select(func.count()).select_from(model).where(model.workspace_id == ws))  # noqa: E731
    latest = {}
    # Where the outline of the city is mapped, "the whole city" is what lies inside it, not the margin around it that the workspace holds as well.
    city = db.execute(text("""with b as (select f.id, f.name, f.geom from features f join datasets d on d.active_version_id = f.version_id
            where d.workspace_id = :ws and f.category = 'boundary' and f.name is not null and ST_Dimension(f.geom) = 2)
        select a.id, a.name from b a where (select count(*) from b x where x.id <> a.id and ST_Area(a.geom) > ST_Area(x.geom) and ST_Intersects(a.geom, x.geom)
            and ST_Area(ST_Intersection(a.geom, x.geom)) > 0.9 * ST_Area(x.geom)) >= 2 order by ST_Area(a.geom) desc limit 1"""), {"ws": ws}).first()
    area = AnalysisRun.params["area"]
    whole = area["id"].astext == str(city.id) if city else func.coalesce(area["type"].astext, "workspace") == "workspace"
    for kind in ("district_overview", "building_density", "green_space", "accessibility", "temporal_change"):
        run = db.scalar(select(AnalysisRun).where(AnalysisRun.workspace_id == ws, AnalysisRun.kind == kind, AnalysisRun.status == "succeeded", AnalysisRun.scenario_version_id.is_(None),
                                                  whole).order_by(AnalysisRun.created_at.desc()).limit(1))
        if run:
            shown = texts.localize(run.result, ctx.locale)
            latest[kind] = {"id": str(run.id), "created_at": iso(run.created_at), "metrics": shown["metrics"], "tables": shown["tables"], "sources": run.sources}
    running = db.scalars(select(Job).where(Job.workspace_id == ws, Job.status.in_(("queued", "running"))).order_by(Job.created_at)).all()
    dates = db.execute(select(func.min(DatasetVersion.observed_on), func.max(DatasetVersion.observed_on)).join(Dataset, Dataset.active_version_id == DatasetVersion.id).where(Dataset.workspace_id == ws)).one()
    return {
        "counts": {"datasets": count(Dataset), "scenarios": count(Scenario), "reports": count(Report), "analyses": count(AnalysisRun),
                   "features": db.scalar(select(func.coalesce(func.sum(DatasetVersion.feature_count), 0)).join(Dataset, Dataset.active_version_id == DatasetVersion.id).where(Dataset.workspace_id == ws))},
        "data_dates": [d.isoformat() if d else None for d in dates], "latest": latest, "city": {"id": str(city.id), "name": city.name} if city else None,
        "running": [{"id": str(j.id), "kind": j.kind, "status": j.status, "progress": j.progress, "step": j.step, "name": j.payload.get("name")} for j in running], "activity": _activity(ctx, 8, 0)["items"],
    }


def _activity(ctx: Ctx, limit: int, offset: int) -> dict:
    q = select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.user_id).where(AuditLog.workspace_id == ctx.workspace.id).order_by(AuditLog.id.desc())
    return page(ctx.db, q, limit, offset, lambda r: {"id": r[0].id, "action": r[0].action, "user": r[1], "subject_type": r[0].subject_type, "subject_id": r[0].subject_id, "data": r[0].data, "created_at": iso(r[0].created_at)})


@router.get("/workspaces/{workspace_id}/activity")
def activity(ctx: WS(), limit: Limit = 50, offset: Offset = 0):
    return _activity(ctx, limit, offset)


@router.get("/workspaces/{workspace_id}/members")
def members(ctx: WS()):
    """Everyone who can open the workspace, with the role that counts here."""
    rows = ctx.db.execute(select(User, Membership.role, WorkspaceMember.role).join(Membership, Membership.user_id == User.id)
                          .outerjoin(WorkspaceMember, (WorkspaceMember.user_id == User.id) & (WorkspaceMember.workspace_id == ctx.workspace.id))
                          .where(Membership.org_id == ctx.org.id).order_by(User.name)).all()
    items = []
    for u, org_role, ws_role in rows:
        above = org_role in ("owner", "admin")
        access = above or ws_role is not None or ctx.workspace.visibility == "org"
        items.append({"user_id": str(u.id), "name": u.name, "role": org_role if above else ws_role or org_role, "own_role": None if above else ws_role, "access": access, "fixed": above, "you": u.id == ctx.user.id})
    return {"visibility": ctx.workspace.visibility, "items": items if ctx.can("members.manage") else [i for i in items if i["access"]]}


@router.put("/workspaces/{workspace_id}/members/{user_id}", status_code=204)
def set_member(user_id: uuid.UUID, body: MemberRole, ctx: WS("members.manage")):
    if not ctx.db.scalar(select(Membership.id).where(Membership.org_id == ctx.org.id, Membership.user_id == user_id)):
        raise not_found("Member")
    m = ctx.db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.user_id == user_id))
    if m:
        m.role = body.role
    else:
        ctx.db.add(WorkspaceMember(workspace_id=ctx.workspace.id, user_id=user_id, role=body.role))
    ctx.audit("workspace.member_set", None, user=str(user_id), role=body.role, name=ctx.db.get(User, user_id).name)


@router.delete("/workspaces/{workspace_id}/members/{user_id}", status_code=204)
def unset_member(user_id: uuid.UUID, ctx: WS("members.manage")):
    if not ctx.db.execute(delete(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.user_id == user_id)).rowcount:
        raise not_found("Member")
    ctx.audit("workspace.member_removed", None, user=str(user_id))


