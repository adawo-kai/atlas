"""Analyses and reports."""
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Response
from pydantic import Field
from sqlalchemy import func, select

from .. import jobs, ratelimit, texts
from ..access import WS, Ctx
from ..ai.narrate import claims
from ..analytics import registry
from ..analytics.core import AreaSpec
from ..errors import AtlasError, not_found
from ..geo.effective import resolve_area
from ..models import AnalysisRun, Job, Report, Scenario, ScenarioVersion, User
from ..reports import build, render
from .common import Body, Limit, Offset, Title, iso, page

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["analysis"])
Status = Literal["queued", "running", "succeeded", "failed"]


class NewRun(Body):
    kind: Annotated[str, Field(max_length=40)]
    params: dict = {}
    scenario_version_id: uuid.UUID | None = None


class NewReport(Body):
    kind: Literal[tuple(build.KINDS)]
    title: Title | None = None
    locale: Literal["en", "ru"] | None = None
    area: AreaSpec | None = None
    minutes: Annotated[int, Field(ge=3, le=45)] | None = None
    category: Annotated[str, Field(max_length=30)] | None = None
    dataset_id: uuid.UUID | None = None
    from_version: uuid.UUID | None = None
    to_version: uuid.UUID | None = None
    scenario_version_id: uuid.UUID | None = None
    other: uuid.UUID | None = None  # the second scenario version, for the report about two
    run_ids: Annotated[list[uuid.UUID], Field(max_length=12)] | None = None


class ReportPatch(Body):
    title: Title


def _scenario_of(ctx: Ctx, version_id: uuid.UUID | None) -> dict | None:
    if not version_id:
        return None
    row = ctx.db.execute(select(Scenario.id, Scenario.name, ScenarioVersion.number, ScenarioVersion.saved_at).join(ScenarioVersion, ScenarioVersion.scenario_id == Scenario.id)
                         .where(ScenarioVersion.id == version_id, Scenario.workspace_id == ctx.workspace.id)).first()
    if not row:
        raise not_found("Scenario version")
    return {"id": str(row[0]), "name": row[1], "version": row[2], "version_id": str(version_id), "draft": row[3] is None}


def show_run(ctx: Ctx, r: AnalysisRun, full: bool = True, author: str | None = None) -> dict:
    out = {"id": str(r.id), "kind": r.kind, "title": texts.analysis(r.kind, ctx.locale)["title"], "status": r.status, "params": r.params, "error_code": r.error_code, "error": r.error, "duration_ms": r.duration_ms,
           "created_at": iso(r.created_at), "created_by": author, "job_id": str(r.job_id) if r.job_id else None, "scenario": _scenario_of(ctx, r.scenario_version_id), "area": (r.result or {}).get("area", {}).get("name")}
    if full:
        out |= {"result": texts.localize(r.result, ctx.locale), "geo": r.geo, "sources": r.sources, "method": {**texts.analysis(r.kind, ctx.locale), "version": r.method_version},
                "statements": claims(r, ctx.locale)}
    return out


@router.get("/analyses/catalog")
def catalog(ctx: WS()):
    return {"items": [{"kind": a.kind, "group": a.group, "version": a.version, **texts.analysis(a.kind, ctx.locale), "params": a.params.model_json_schema()} for a in registry.ANALYSES.values()]}


@router.post("/analyses", status_code=202)
def start(body: NewRun, ctx: WS("analysis.run")):
    ratelimit.hit("analysis", str(ctx.org.id))
    parsed = registry.parse_params(body.kind, body.params)
    _scenario_of(ctx, body.scenario_version_id)
    if body.kind in ("scenario_comparison", "plans_comparison") and not body.scenario_version_id:
        raise AtlasError("scenario_required", "Choose a scenario", 422)
    clean = parsed.model_dump(mode="json")
    for area in clean.get("areas") or [clean.get("area")]:
        resolve_area(ctx.db, ctx.workspace, area)  # a wrong area is reported at once, not by a failed job
    run = AnalysisRun(workspace_id=ctx.workspace.id, kind=body.kind, params=clean, scenario_version_id=body.scenario_version_id, created_by=ctx.user.id)
    job = jobs.enqueue(ctx.db, ctx.workspace, "analysis", {"name": body.kind}, ctx.user.id)
    run.job_id = job.id
    ctx.db.add(run)
    ctx.db.flush()
    ctx.audit("analysis.started", run, kind=body.kind)
    return show_run(ctx, run, full=False)


@router.get("/analyses")
def runs(ctx: WS(), limit: Limit = 50, offset: Offset = 0, kind: Annotated[str, Field(max_length=40)] | None = None, status: Status | None = None, scenario_version_id: uuid.UUID | None = None):
    q = select(AnalysisRun, User.name).outerjoin(User, User.id == AnalysisRun.created_by).where(AnalysisRun.workspace_id == ctx.workspace.id).order_by(AnalysisRun.created_at.desc())
    if kind:
        q = q.where(AnalysisRun.kind == kind)
    if status:
        q = q.where(AnalysisRun.status == status)
    if scenario_version_id:
        q = q.where(AnalysisRun.scenario_version_id == scenario_version_id)
    return page(ctx.db, q, limit, offset, lambda r: show_run(ctx, r[0], False, r[1]))


@router.get("/analyses/{run_id}")
def run(run_id: uuid.UUID, ctx: WS()):
    r = ctx.get(AnalysisRun, run_id, "Analysis")
    author = ctx.db.get(User, r.created_by) if r.created_by else None
    return show_run(ctx, r, author=author.name if author else None)


@router.delete("/analyses/{run_id}", status_code=204)
def delete_run(run_id: uuid.UUID, ctx: WS("analysis.run")):
    r = ctx.get(AnalysisRun, run_id, "Analysis")
    if r.created_by != ctx.user.id:
        ctx.need("workspace.manage")
    if ctx.db.scalar(select(func.count()).select_from(Report).where(Report.workspace_id == ctx.workspace.id, Report.content["run_ids"].has_key(str(r.id)))):
        raise AtlasError("used_in_report", "A report is built on this analysis. Delete the report first.", 409)
    ctx.audit("analysis.deleted", r, kind=r.kind)
    ctx.db.delete(r)


def _download(body: str | bytes, media: str, name: str) -> Response:
    # The browser must save an exported page, not open it on the origin of the application.
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})


@router.get("/analyses/{run_id}/export/{fmt}")
def export_run(run_id: uuid.UUID, fmt: Literal["csv", "geojson"], ctx: WS()):
    r = ctx.get(AnalysisRun, run_id, "Analysis")
    if r.status != "succeeded":
        raise AtlasError("not_ready", "The analysis has no result", 409)
    if fmt == "csv":
        return _download(render.to_csv([r], ctx.locale), "text/csv; charset=utf-8", f"atlas-{r.kind}.csv")
    return _download(json.dumps(render.to_geojson([r], ctx.locale), ensure_ascii=False), "application/geo+json", f"atlas-{r.kind}.geojson")


# ——— reports
def show_report(r: Report, author: str | None = None, job: Job | None = None) -> dict:
    return {"id": str(r.id), "kind": r.kind, "title": r.title, "locale": r.locale, "status": r.status, "error": r.error, "created_at": iso(r.created_at), "created_by": author, "job_id": str(r.job_id) if r.job_id else None,
            "progress": job.progress if job else None, "step": job.step if job else None, "summary": [s["text"] for s in (r.content or {}).get("summary", [])], "area": (r.content or {}).get("area"), "scenario": (r.content or {}).get("scenario")}


@router.get("/reports")
def reports(ctx: WS(), limit: Limit = 50, offset: Offset = 0):
    q = select(Report, User.name.label("author"), Job).outerjoin(User, User.id == Report.created_by).outerjoin(Job, Job.id == Report.job_id).where(Report.workspace_id == ctx.workspace.id).order_by(Report.created_at.desc())
    total = ctx.db.scalar(select(func.count()).select_from(Report).where(Report.workspace_id == ctx.workspace.id))
    return {"items": [show_report(*r) for r in ctx.db.execute(q.limit(limit).offset(offset)).all()], "total": total, "limit": limit, "offset": offset}


@router.post("/reports", status_code=202)
def new_report(body: NewReport, ctx: WS("report.write")):
    ratelimit.hit("report", str(ctx.org.id))
    params = body.model_dump(mode="json", exclude={"kind", "title", "locale"}, exclude_none=True)
    build.validate(body.kind, params)
    _scenario_of(ctx, body.scenario_version_id)
    _scenario_of(ctx, body.other)
    place = ctx.workspace.name
    if body.area:
        place = resolve_area(ctx.db, ctx.workspace, params["area"]).name or place
    lang = body.locale or ctx.locale
    r = Report(workspace_id=ctx.workspace.id, kind=body.kind, title=body.title or build.default_title(body.kind, lang, place)[:200], locale=lang, params=params, created_by=ctx.user.id)
    job = jobs.enqueue(ctx.db, ctx.workspace, "report", {"name": r.title}, ctx.user.id)
    r.job_id = job.id
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("report.created", r, name=r.title)
    return show_report(r, ctx.user.name, job)


def _ready(ctx: Ctx, report_id: uuid.UUID) -> Report:
    r = ctx.get(Report, report_id)
    if r.status != "succeeded":
        raise AtlasError("not_ready", "The report is not ready", 409)
    return r


@router.get("/reports/{report_id}")
def report(report_id: uuid.UUID, ctx: WS()):
    r = ctx.get(Report, report_id)
    author = ctx.db.get(User, r.created_by) if r.created_by else None
    out = show_report(r, author.name if author else None, ctx.db.get(Job, r.job_id) if r.job_id else None)
    return out | {"view": render.view(ctx.db, ctx.workspace, r) if r.status == "succeeded" else None}


@router.patch("/reports/{report_id}")
def rename_report(report_id: uuid.UUID, body: ReportPatch, ctx: WS("report.write")):
    r = ctx.get(Report, report_id)
    r.title = body.title
    ctx.db.flush()
    return show_report(r)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: uuid.UUID, ctx: WS("report.write")):
    r = ctx.get(Report, report_id)
    if r.created_by != ctx.user.id:
        ctx.need("workspace.manage")
    ctx.audit("report.deleted", r, name=r.title)
    ctx.db.delete(r)


@router.get("/reports/{report_id}/export/{fmt}")
def export_report(report_id: uuid.UUID, fmt: Literal["pdf", "html", "csv", "geojson"], ctx: WS()):
    r = _ready(ctx, report_id)
    name = f"atlas-report-{r.created_at:%Y-%m-%d}-{str(r.id)[:8]}.{fmt}"
    ctx.audit("report.exported", r, name=r.title, format=fmt)
    if r.kind == "data_quality" and fmt in ("csv", "geojson"):
        if fmt == "geojson":
            raise AtlasError("report_without_map", "This report has no map. The objects are listed in the Data Quality Center", 422)
        return _download(render.quality_csv(r.content["quality"], r.locale), "text/csv; charset=utf-8", name)
    if fmt == "csv":
        return _download(render.to_csv(build.load_runs(ctx.db, r), r.locale), "text/csv; charset=utf-8", name)
    if fmt == "geojson":
        return _download(json.dumps(render.to_geojson(build.load_runs(ctx.db, r), r.locale), ensure_ascii=False), "application/geo+json", name)
    view = render.view(ctx.db, ctx.workspace, r)
    return _download(render.to_pdf(view), "application/pdf", name) if fmt == "pdf" else _download(render.to_html(view), "text/html; charset=utf-8", name)
