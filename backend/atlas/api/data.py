"""Data Center: datasets, uploads, processing jobs."""
import json
import re
import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, or_, select

from .. import jobs, ratelimit, storage
from ..access import WS, Ctx
from ..config import settings
from ..errors import AtlasError, not_found
from ..geo.effective import follow_objects
from ..models import CATEGORIES, Dataset, DatasetVersion, Feature, ImportError_, Job, User
from .common import Body, Limit, Offset, Patch, Text, Title, Url, edits, iso, page

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["data"])
Short = Annotated[str, Field(max_length=200)]
Day = Annotated[date, Field(ge=date(1800, 1, 1), le=date(2100, 1, 1))]


class DatasetPatch(Patch):
    name: Title | None = None
    description: Text | None = None
    provider: Short | None = None
    source_url: Url = None
    license: Short | None = None
    attribution: Annotated[str, Field(max_length=300)] | None = None
    scale_note: Annotated[str, Field(max_length=300)] | None = None
    limitations: Text | None = None
    is_synthetic: bool | None = None


class ImportOptions(BaseModel):
    category: str = "auto"
    observed_on: Day | None = None
    srid: Annotated[int, Field(ge=1024, le=999999)] | None = None


class Activate(Body):
    version_id: uuid.UUID


def _options(**values) -> ImportOptions:
    try:
        o = ImportOptions(**{k: v for k, v in values.items() if v not in (None, "")})
    except ValidationError as e:
        raise AtlasError("validation_error", "Some fields are not valid", 422, {"fields": [{"field": str(x["loc"][0]), "message": x["msg"]} for x in e.errors()]}) from None
    if o.category != "auto" and o.category not in CATEGORIES:
        raise AtlasError("validation_error", "Unknown category", 422, {"fields": [{"field": "category", "message": "unknown category"}]})
    return o


def _version(v: DatasetVersion, active: uuid.UUID | None) -> dict:
    return {"id": str(v.id), "number": v.number, "observed_on": v.observed_on.isoformat() if v.observed_on else None, "file_name": v.file_name, "file_sha256": v.file_sha256, "source_srid": v.source_srid,
            "feature_count": v.feature_count, "rejected_count": v.rejected_count, "repaired_count": v.repaired_count, "geometry_types": v.geometry_types, "bbox": v.bbox,
            "created_at": iso(v.created_at), "active": v.id == active, "made_from": str(v.made_from) if v.made_from else None, "corrections": v.corrections}


def _show(d: Dataset, versions: list[DatasetVersion], job: Job | None = None) -> dict:
    fields = ("name", "description", "category", "provider", "source_url", "license", "attribution", "scale_note", "limitations", "origin", "is_synthetic")
    return {"id": str(d.id), **{f: getattr(d, f) for f in fields}, "created_at": iso(d.created_at), "updated_at": iso(d.updated_at),
            "active_version_id": str(d.active_version_id) if d.active_version_id else None, "versions": [_version(v, d.active_version_id) for v in versions], "job": show_job(job) if job else None}


def show_job(j: Job, who: str | None = None) -> dict:
    return {"id": str(j.id), "kind": j.kind, "status": j.status, "progress": j.progress, "step": j.step, "name": j.payload.get("name") or j.payload.get("goal"), "file_name": j.payload.get("file_name"),
            "result": j.result, "error_code": j.error_code, "error": j.error, "attempts": j.attempts, "created_at": iso(j.created_at), "started_at": iso(j.started_at), "finished_at": iso(j.finished_at),
            "dataset_id": j.payload.get("dataset_id"), "user": who, "can_retry": j.status == "failed" and (j.kind == "demo" or (j.kind == "import" and bool(j.payload.get("file_key"))))}


@router.get("/datasets")
def datasets(ctx: WS()):
    found = list(ctx.db.scalars(select(Dataset).where(Dataset.workspace_id == ctx.workspace.id).order_by(Dataset.name)))
    versions: dict = {}
    for v in ctx.db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id.in_([d.id for d in found])).order_by(DatasetVersion.number.desc())):
        versions.setdefault(v.dataset_id, []).append(v)
    last: dict = {}
    for j in ctx.db.scalars(select(Job).where(Job.workspace_id == ctx.workspace.id, Job.kind == "import").order_by(Job.created_at.desc()).limit(300)):
        last.setdefault(j.payload.get("dataset_id"), j)
    return {"items": [_show(d, versions.get(d.id, []), last.get(str(d.id))) for d in found]}


def _receive(ctx: Ctx, dataset: Dataset, file: UploadFile, options: ImportOptions) -> Job:
    ratelimit.hit("import", str(ctx.org.id))
    name = re.sub(r"[\x00-\x1f\\/]", "_", file.filename or "file")[-200:]
    key, size, digest = storage.save(ctx.org.id, file.file, settings().max_upload_mb << 20)
    try:
        same = ctx.db.scalar(select(DatasetVersion.number).where(DatasetVersion.dataset_id == dataset.id, DatasetVersion.file_sha256 == digest))
        if same:
            raise AtlasError("same_file", f"This file is already version {same} of the dataset", 409)
        return jobs.enqueue(ctx.db, ctx.workspace, "import", {
            "name": dataset.name, "dataset_id": str(dataset.id), "file_key": key, "file_name": name, "size": size, "sha256": digest, "srid": options.srid, "category": options.category,
            "observed_on": options.observed_on.isoformat() if options.observed_on else None}, ctx.user.id)
    except BaseException:
        storage.delete(key)
        raise


@router.post("/datasets/import", status_code=202)
def import_dataset(
    ctx: WS("data.edit"), file: Annotated[UploadFile, File()], name: Annotated[str, Form(max_length=160)] = "", category: Annotated[str, Form(max_length=30)] = "auto",
    observed_on: Annotated[str, Form(max_length=10)] = "", srid: Annotated[str, Form(max_length=6)] = "", provider: Annotated[str, Form(max_length=200)] = "",
    source_url: Annotated[str, Form(max_length=500)] = "", license: Annotated[str, Form(max_length=200)] = "", attribution: Annotated[str, Form(max_length=300)] = "",
    description: Annotated[str, Form(max_length=4000)] = "", is_synthetic: Annotated[bool, Form()] = False,
):
    options = _options(category=category, observed_on=observed_on, srid=srid)
    if source_url and not re.match(r"^https?://\S+$", source_url):
        raise AtlasError("validation_error", "Some fields are not valid", 422, {"fields": [{"field": "source_url", "message": "must start with https:// or http://"}]})
    title = name.strip() or re.sub(r"\.[^.]+$", "", file.filename or "")[:160] or "Dataset"
    d = Dataset(org_id=ctx.org.id, workspace_id=ctx.workspace.id, name=title, description=description.strip() or None, category=category if category != "auto" else "mixed", provider=provider.strip() or None,
                source_url=source_url or None, license=license.strip() or None, attribution=attribution.strip() or None, is_synthetic=is_synthetic, created_by=ctx.user.id)
    ctx.db.add(d)
    ctx.db.flush()
    job = _receive(ctx, d, file, options)
    ctx.audit("dataset.uploaded", d, name=d.name)
    return {"dataset_id": str(d.id), "job": show_job(job)}


@router.post("/datasets/{dataset_id}/versions", status_code=202)
def import_version(dataset_id: uuid.UUID, ctx: WS("data.edit"), file: Annotated[UploadFile, File()], category: Annotated[str, Form(max_length=30)] = "auto",
                   observed_on: Annotated[str, Form(max_length=10)] = "", srid: Annotated[str, Form(max_length=6)] = ""):
    d = ctx.get(Dataset, dataset_id)
    if d.origin == "manual":
        raise AtlasError("manual_dataset", "Objects drawn by hand have no file versions", 422)
    job = _receive(ctx, d, file, _options(category=category, observed_on=observed_on, srid=srid))
    ctx.audit("dataset.uploaded", d, name=d.name)
    return {"dataset_id": str(d.id), "job": show_job(job)}


@router.get("/datasets/{dataset_id}")
def dataset(dataset_id: uuid.UUID, ctx: WS()):
    d = ctx.get(Dataset, dataset_id)
    versions = list(ctx.db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == d.id).order_by(DatasetVersion.number.desc())))
    active = next((v for v in versions if v.id == d.active_version_id), None)
    kinds = ctx.db.execute(select(Feature.category, func.count()).where(Feature.version_id == d.active_version_id).group_by(Feature.category).order_by(func.count().desc())).all() if active else []
    job = ctx.db.scalar(select(Job).where(Job.workspace_id == ctx.workspace.id, Job.kind == "import", Job.payload["dataset_id"].astext == str(d.id)).order_by(Job.created_at.desc()).limit(1))
    return _show(d, versions, job) | {"attributes": active.attributes if active else [], "categories": [{"category": c, "count": n} for c, n in kinds]}


@router.patch("/datasets/{dataset_id}")
def update(dataset_id: uuid.UUID, body: DatasetPatch, ctx: WS("data.edit")):
    d = ctx.get(Dataset, dataset_id)
    values = edits(ctx.db, d, body)
    for k, v in values.items():
        if v is None and k in ("name", "is_synthetic"):
            continue
        setattr(d, k, v or None if k not in ("name", "is_synthetic") else v)
    ctx.audit("dataset.updated", d, name=d.name, fields=list(values))
    ctx.db.flush()
    return dataset(dataset_id, ctx)


@router.post("/datasets/{dataset_id}/activate")
def activate(dataset_id: uuid.UUID, body: Activate, ctx: WS("data.edit")):
    d = ctx.get(Dataset, dataset_id)
    v = ctx.db.get(DatasetVersion, body.version_id)
    if not v or v.dataset_id != d.id:
        raise not_found("Version")
    before, d.active_version_id = d.active_version_id, v.id
    ctx.db.flush()
    if before:
        follow_objects(ctx.db, ctx.workspace, before, v.id)
    ctx.audit("dataset.version_activated", d, name=d.name, version=v.number)
    ctx.db.flush()
    return dataset(dataset_id, ctx)


@router.delete("/datasets/{dataset_id}", status_code=204)
def remove(dataset_id: uuid.UUID, ctx: WS("data.edit")):
    d = ctx.get(Dataset, dataset_id)
    ctx.audit("dataset.deleted", d, name=d.name)
    for j in ctx.db.scalars(select(Job).where(Job.workspace_id == ctx.workspace.id, Job.kind == "import", Job.payload["dataset_id"].astext == str(d.id))):
        if j.payload.get("file_key"):
            storage.delete(j.payload["file_key"])
            j.payload = {k: v for k, v in j.payload.items() if k != "file_key"}
    d.active_version_id = None
    ctx.db.flush()
    ctx.db.execute(delete(Feature).where(Feature.version_id.in_(select(DatasetVersion.id).where(DatasetVersion.dataset_id == d.id))))
    ctx.db.delete(d)


@router.get("/datasets/{dataset_id}/features")
def dataset_features(dataset_id: uuid.UUID, ctx: WS(), limit: Limit = 50, offset: Offset = 0, q: Annotated[str, Field(max_length=100)] = "", version_id: uuid.UUID | None = None):
    d = ctx.get(Dataset, dataset_id)
    query = select(Feature.id, Feature.name, Feature.category, Feature.kind, Feature.source_ref, Feature.props).where(Feature.version_id == _version_of(ctx, d, version_id).id).order_by(Feature.name.nulls_last(), Feature.id)
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(Feature.name.ilike(pattern), Feature.kind.ilike(pattern), Feature.source_ref == q))
    return page(ctx.db, query, limit, offset, lambda r: {"id": str(r[0]), "name": r[1], "category": r[2], "kind": r[3], "source_ref": r[4], "props": r[5]})


def _version_of(ctx: Ctx, d: Dataset, version_id: uuid.UUID | None) -> DatasetVersion:
    v = ctx.db.get(DatasetVersion, version_id or d.active_version_id) if version_id or d.active_version_id else None
    if not v or v.dataset_id != d.id:
        raise not_found("Version")
    return v


@router.get("/datasets/{dataset_id}/export")
def export(dataset_id: uuid.UUID, ctx: WS(), version_id: uuid.UUID | None = None):
    """The version as GeoJSON with its source and licence, written out in pieces."""
    d = ctx.get(Dataset, dataset_id)
    v = _version_of(ctx, d, version_id)
    head = {"name": d.name, "source": {"provider": d.provider, "url": d.source_url, "license": d.license, "attribution": d.attribution, "observed_on": v.observed_on.isoformat() if v.observed_on else None, "version": v.number}}
    query = select(Feature.source_ref, Feature.category, Feature.kind, Feature.name, Feature.props, func.ST_AsGeoJSON(Feature.geom, 7)).where(Feature.version_id == v.id).order_by(Feature.id)

    def rows():
        from ..db import session_scope
        yield '{"type":"FeatureCollection",' + json.dumps(head, ensure_ascii=False)[1:-1] + ',"features":['
        with session_scope(300) as db:  # the request's own session is closed before the body is sent
            for i, (ref, cat, kind, name, props, geom) in enumerate(db.execute(query.execution_options(yield_per=2000))):
                extra = {"atlas:category": cat, "atlas:kind": kind}
                yield ("," if i else "") + json.dumps({"type": "Feature", "id": ref, "properties": {**props, **({"name": name} if name else {}), **extra}}, ensure_ascii=False)[:-1] + ',"geometry":' + geom + "}"
        yield "]}"
    return StreamingResponse(rows(), media_type="application/geo+json", headers={"Content-Disposition": f'attachment; filename="atlas-dataset-{d.id}-v{v.number}.geojson"'})


# ——— processing
@router.get("/jobs")
def job_list(ctx: WS(), limit: Limit = 50, offset: Offset = 0, kind: Literal["import", "demo", "analysis", "report", "mission", "quality", "correction"] | None = None, status: Literal["queued", "running", "succeeded", "failed"] | None = None):
    q = select(Job, User.name).outerjoin(User, User.id == Job.created_by).where(Job.workspace_id == ctx.workspace.id).order_by(Job.created_at.desc())
    if kind:
        q = q.where(Job.kind == kind)
    if status:
        q = q.where(Job.status == status)
    return page(ctx.db, q, limit, offset, lambda r: show_job(*r))


@router.get("/jobs/{job_id}")
def job(job_id: uuid.UUID, ctx: WS()):
    return show_job(ctx.get(Job, job_id))


@router.get("/jobs/{job_id}/errors")
def job_errors(job_id: uuid.UUID, ctx: WS(), limit: Limit = 50, offset: Offset = 0):
    j = ctx.get(Job, job_id)
    out = page(ctx.db, select(ImportError_).where(ImportError_.job_id == j.id).order_by(ImportError_.id), limit, offset,
               lambda r: {"row": r[0].row_number, "severity": r[0].severity, "code": r[0].code, "detail": r[0].detail})
    out["by_code"] = [{"severity": s, "code": c, "count": n} for s, c, n in ctx.db.execute(
        select(ImportError_.severity, ImportError_.code, func.count()).where(ImportError_.job_id == j.id).group_by(ImportError_.severity, ImportError_.code).order_by(func.count().desc()))]
    return out


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry(job_id: uuid.UUID, ctx: WS("data.edit")):
    j = ctx.get(Job, job_id)
    if not show_job(j)["can_retry"]:
        raise AtlasError("cannot_retry", "Only a failed job whose file is still stored can be repeated", 409)
    if j.kind not in ("import", "demo"):
        raise AtlasError("cannot_retry", "Start the calculation again instead", 409)
    ctx.db.execute(delete(ImportError_).where(ImportError_.job_id == j.id))
    j.status, j.progress, j.step, j.error, j.error_code, j.attempts, j.finished_at = "queued", 0, None, None, None, 0, None
    ctx.audit("job.retried", j, name=j.payload.get("name"))
    ctx.db.flush()
    return show_job(j)
