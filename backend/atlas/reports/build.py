"""Builds report content from analysis runs. A report stores ids of the runs it is made of and sentences read from them; it has no numbers of its own."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import texts
from ..ai.narrate import claims
from ..analytics import registry
from ..errors import AtlasError
from ..models import AnalysisRun, Report, Scenario, ScenarioVersion, Workspace

KINDS = {  # report kind: analyses in order, params are merged with the report's own
    "city_overview": ["district_overview", "building_density", "land_use", "green_space", "accessibility"],
    "district": ["district_overview", "building_density", "land_use", "green_space", "accessibility"],
    "facility_access": ["accessibility", "facility_coverage"],
    "mobility": ["network_check", "accessibility"],
    "green_space": ["green_space", "facility_coverage"],
    "building_density": ["building_density", "spatial_distribution"],
    "scenario": ["scenario_comparison"],
    "history": ["temporal_change"],
    "custom": [],
}
TITLES = {
    "city_overview": ("City overview", "Обзор города"), "district": ("District analysis", "Анализ района"), "facility_access": ("Access to services", "Доступность услуг"),
    "mobility": ("Walking network and access", "Пешеходная сеть и доступность"), "green_space": ("Green space", "Зелёные территории"), "building_density": ("Building density", "Плотность застройки"),
    "scenario": ("Scenario comparison", "Сравнение сценария"), "history": ("Change over time", "Изменения во времени"), "custom": ("Analysis", "Анализ"),
}


def default_title(kind: str, lang: str, place: str) -> str:
    return f"{TITLES[kind][lang == 'ru']}: {place}"


def step_params(kind: str, analysis: str, params: dict) -> dict:
    allowed = registry.ANALYSES[analysis].params.model_fields
    out = {k: v for k, v in params.items() if k in allowed and v is not None}
    if "minutes" in allowed:
        out.setdefault("minutes", 10)  # one threshold for the whole report
    if kind == "green_space" and analysis == "facility_coverage":
        out["category"] = "park"
    if analysis == "spatial_distribution":
        out["category"] = "building"
    return out


def validate(kind: str, params: dict) -> None:
    if kind not in KINDS:
        raise AtlasError("unknown_report", "There is no such report type", 422)
    if kind == "custom" and not params.get("run_ids"):
        raise AtlasError("report_runs_required", "Choose at least one finished analysis", 422)
    if kind == "scenario" and not params.get("scenario_version_id"):
        raise AtlasError("scenario_required", "Choose a scenario", 422)
    for analysis in KINDS[kind]:
        registry.parse_params(analysis, step_params(kind, analysis, params))


def build(db: Session, ws: Workspace, report: Report, on_progress=lambda step, pct: None) -> None:
    p, lang = report.params, report.locale
    runs: list[AnalysisRun] = []
    skipped = []
    if p.get("run_ids"):
        ids = [uuid.UUID(x) for x in p["run_ids"]]
        found = {r.id: r for r in db.scalars(select(AnalysisRun).where(AnalysisRun.workspace_id == ws.id, AnalysisRun.id.in_(ids), AnalysisRun.status == "succeeded"))}
        runs = [found[i] for i in ids if i in found]
    steps = KINDS[report.kind]
    for i, analysis in enumerate(steps):
        on_progress(analysis, 5 + 85 * i // len(steps))
        run = AnalysisRun(workspace_id=ws.id, kind=analysis, params=step_params(report.kind, analysis, p), created_by=report.created_by, job_id=report.job_id,
                          scenario_version_id=uuid.UUID(p["scenario_version_id"]) if p.get("scenario_version_id") else None)
        db.add(run)
        registry.perform(db, ws, run)
        if run.status == "succeeded":
            runs.append(run)
        else:
            skipped.append({"kind": analysis, "code": run.error_code, "message": run.error})
    if not runs:
        raise AtlasError("report_empty", skipped[0]["message"] if skipped else "The chosen analyses were not found", 422)
    db.flush()
    summary = []
    for r in runs:
        for c in claims(r, lang)[: 7 if len(runs) == 1 else 2]:
            if c["text"] not in [s["text"] for s in summary]:
                summary.append(c)
    first = runs[0]
    scenario = None
    if first.scenario_version_id:
        v = db.get(ScenarioVersion, first.scenario_version_id)
        s = db.get(Scenario, v.scenario_id)
        scenario = {"name": s.name, "version": v.number, "description": s.description}
    sources, limits = {}, {}
    for r in runs:
        for s in r.sources:
            sources[s["version_id"]] = s
        for x in r.result["limitations"]:
            limits.setdefault(texts.limitation(x, lang), x["code"])
    report.content = {
        "generated_at": datetime.now(UTC).isoformat(), "workspace": ws.name, "city": ws.city, "area": first.result["area"]["name"],
        "area_m2": first.result["area"]["m2"], "scenario": scenario, "summary": summary, "run_ids": [str(r.id) for r in runs], "skipped": skipped,
        "sources": sorted(sources.values(), key=lambda s: s["name"]), "limitations": list(limits),
    }
    report.status = "succeeded"


def load_runs(db: Session, report: Report) -> list[AnalysisRun]:
    ids = [uuid.UUID(x) for x in report.content["run_ids"]]
    found = {r.id: r for r in db.scalars(select(AnalysisRun).where(AnalysisRun.workspace_id == report.workspace_id, AnalysisRun.id.in_(ids)))}
    return [found[i] for i in ids if i in found]
