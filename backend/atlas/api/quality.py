"""Data Quality Center: checks of datasets, what was found, export, corrections that make a new version."""
import csv
import io
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Response
from pydantic import Field
from sqlalchemy import func, select

from .. import jobs, quality, ratelimit, texts
from ..access import WS, Ctx
from ..errors import AtlasError
from ..models import Dataset, DatasetVersion, Feature, Job, QualityIssue, QualityReport, Scenario, ScenarioChange, ScenarioVersion, User
from ..reports.render import cell
from .common import Body, Limit, Offset, iso, page
from .data import show_job

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["quality"])


class Check(Body):
    dataset_ids: Annotated[list[uuid.UUID], Field(max_length=200)] | None = None  # every dataset when it is not said


class Correct(Body):
    codes: Annotated[list[Literal[quality.FIXES]], Field(min_length=1, max_length=len(quality.FIXES))]


def _show(r: QualityReport, version: int | None, author: str | None = None) -> dict:
    return {"id": str(r.id), "dataset_id": str(r.dataset_id), "version_id": str(r.version_id), "version": version, "status": r.status, "objects": r.objects, "clean": r.clean, "errors": r.errors, "warnings": r.warnings,
            "clean_share": round(100 * r.clean / r.objects, 1) if r.objects else None, "error": r.error, "created_at": iso(r.created_at), "finished_at": iso(r.finished_at), "created_by": author, "rules": r.rules}


def _worded(summary: dict | None, lang: str) -> dict | None:
    return summary and {**summary, "issues": [{**x, **texts.quality(x["code"], lang)} for x in summary["issues"]]}


@router.get("/quality")
def overview(ctx: WS()):
    """Every dataset with its last check. A check of an earlier version is shown as outdated."""
    found = list(ctx.db.scalars(select(Dataset).where(Dataset.workspace_id == ctx.workspace.id, Dataset.active_version_id.is_not(None)).order_by(Dataset.name)))
    last = {r.dataset_id: (r, n) for r, n in ctx.db.execute(select(QualityReport, QualityReport.version_number).where(
        QualityReport.workspace_id == ctx.workspace.id).distinct(QualityReport.dataset_id).order_by(QualityReport.dataset_id, QualityReport.created_at.desc()))}
    return {"items": [{"id": str(d.id), "name": d.name, "category": d.category, "origin": d.origin, "report": _show(*last[d.id]) if d.id in last else None,
                       "outdated": d.id in last and last[d.id][0].version_id != d.active_version_id} for d in found]}


@router.post("/quality", status_code=202)
def check(body: Check, ctx: WS("analysis.run")):
    ratelimit.hit("analysis", str(ctx.org.id))
    q = select(Dataset).where(Dataset.workspace_id == ctx.workspace.id, Dataset.active_version_id.is_not(None)).order_by(Dataset.name)
    if body.dataset_ids is not None:
        for i in body.dataset_ids:
            ctx.get(Dataset, i)
        q = q.where(Dataset.id.in_(body.dataset_ids))
    busy = set(ctx.db.scalars(select(QualityReport.dataset_id).where(QualityReport.workspace_id == ctx.workspace.id, QualityReport.status.in_(("queued", "running")))))
    made = [quality.request(ctx.db, ctx.workspace, d, ctx.user.id) for d in ctx.db.scalars(q) if d.id not in busy]
    ctx.db.flush()
    return {"started": [str(r.id) for r in made]}


def _report(ctx: Ctx, report_id: uuid.UUID, done: bool = False) -> QualityReport:
    r = ctx.get(QualityReport, report_id, "Report")
    if done and r.status != "succeeded":
        raise AtlasError("not_ready", "The check is not finished", 409)
    return r


@router.get("/quality/{report_id}")
def report(report_id: uuid.UUID, ctx: WS()):
    r = _report(ctx, report_id)
    d = ctx.db.get(Dataset, r.dataset_id)
    rows = ctx.db.execute(select(QualityReport, QualityReport.version_number, User.name).outerjoin(User, User.id == QualityReport.created_by).where(
        QualityReport.dataset_id == d.id).order_by(QualityReport.created_at.desc()).limit(50)).all()
    me = next((x for x in rows if x[0].id == r.id), (r, r.version_number, None))
    # The check before this one, of any version: what has become better or worse.
    before = next((x for x in rows if x[0].created_at < r.created_at and x[0].status == "succeeded" and x[0].rules == r.rules), None)
    drafts = ctx.db.scalar(select(func.count(func.distinct(ScenarioChange.version_id))).join(ScenarioVersion, ScenarioVersion.id == ScenarioChange.version_id).join(Scenario, Scenario.id == ScenarioVersion.scenario_id).join(
        Feature, Feature.id == ScenarioChange.target_ref).where(Scenario.workspace_id == ctx.workspace.id, ScenarioVersion.saved_at.is_(None), Feature.version_id == r.version_id))
    busy = ctx.db.scalar(select(Job).where(Job.workspace_id == ctx.workspace.id, Job.kind == "correction", Job.payload["dataset_id"].astext == str(d.id)).order_by(Job.created_at.desc()).limit(1))
    return _show(*me) | {"dataset": d.name, "origin": d.origin, "outdated": r.version_id != d.active_version_id, "summary": _worded(r.summary, ctx.locale), "drafts_affected": drafts,
                         "previous": {**_show(*before), "issues": {x["code"]: x["count"] for x in before[0].summary["issues"]}} if before else None,
                         "history": [_show(*x) for x in rows], "correction": show_job(busy) if busy else None}


def _issues(r: QualityReport, code: str | None):
    q = select(QualityIssue.code, QualityIssue.detail, Feature.id, Feature.name, Feature.category, Feature.source_ref, func.ST_X(func.ST_PointOnSurface(Feature.geom)), func.ST_Y(func.ST_PointOnSurface(Feature.geom))).outerjoin(
        Feature, Feature.id == QualityIssue.feature_id).where(QualityIssue.report_id == r.id)
    return (q.where(QualityIssue.code == code) if code else q).order_by(QualityIssue.id)


@router.get("/quality/{report_id}/issues")
def issues(report_id: uuid.UUID, ctx: WS(), code: Annotated[str, Field(max_length=40)] | None = None, limit: Limit = 50, offset: Offset = 0):
    r = _report(ctx, report_id)
    return page(ctx.db, _issues(r, code), limit, offset, lambda x: {"code": x[0], "detail": x[1], "feature_id": str(x[2]) if x[2] else None, "name": x[3], "category": x[4], "source_ref": x[5],
                                                                    "at": [round(x[6], 6), round(x[7], 6)] if x[6] is not None else None})


@router.get("/quality/{report_id}/export")
def export(report_id: uuid.UUID, ctx: WS()):
    r, lang = _report(ctx, report_id, True), ctx.locale
    d = ctx.db.get(Dataset, r.dataset_id)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["dataset", "version", "checked_at", "rule", "severity", "meaning", "found", "object_id", "source_id", "name", "category", "longitude", "latitude", "detail"])
    known = {x["code"]: x for x in _worded(r.summary, lang)["issues"]}
    for c, detail, fid, name, cat, ref, x, y in ctx.db.execute(_issues(r, None)):
        k = known[c]
        w.writerow([cell(s) for s in (d.name, r.version_number, iso(r.finished_at), c, k["severity"], k["title"], k["count"], fid or "", ref or "", name or "", cat or "", round(x, 6) if x is not None else "", round(y, 6) if y is not None else "", detail or "")])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="atlas-quality-{r.id}.csv"', "Cache-Control": "private, no-store"})


@router.post("/quality/{report_id}/correct", status_code=202)
def correct(report_id: uuid.UUID, body: Correct, ctx: WS("data.edit")):
    """The chosen corrections, written as a new version. The version that was checked stays as it is."""
    ratelimit.hit("import", str(ctx.org.id))  # it writes a whole copy of the dataset, as an import does
    r = _report(ctx, report_id, True)
    d = ctx.db.scalar(select(Dataset).where(Dataset.id == r.dataset_id).with_for_update())
    if d.origin == "manual":
        raise AtlasError("manual_dataset", "Objects drawn by hand have no file versions", 422)
    if d.active_version_id != r.version_id:
        raise AtlasError("report_outdated", "The dataset has another active version now. Check it again.", 409)
    if ctx.db.scalar(select(Job.id).where(Job.workspace_id == ctx.workspace.id, Job.kind == "correction", Job.status.in_(("queued", "running")), Job.payload["dataset_id"].astext == str(d.id))):
        raise AtlasError("correction_running", "A correction of this dataset is already running", 409)
    if made := ctx.db.scalar(select(DatasetVersion.number).where(DatasetVersion.made_from == r.version_id, DatasetVersion.corrections["codes"] == sorted(set(body.codes)))):
        raise AtlasError("correction_exists", "This correction was already made", 409, {"version": made})
    if not {x["code"] for x in r.summary["issues"]} & set(body.codes):
        raise AtlasError("nothing_to_fix", "There is nothing to correct", 409)
    job = jobs.enqueue(ctx.db, ctx.workspace, "correction", {"name": d.name, "dataset_id": str(d.id), "report_id": str(r.id), "codes": sorted(set(body.codes))}, ctx.user.id)
    return show_job(job)
