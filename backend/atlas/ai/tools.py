"""The only things an agent or a language model can do in ATLAS. Every tool reads city data of one workspace; none writes
to it, opens files or reaches the network. Arguments are validated, results are stored runs that can be opened and repeated."""
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import texts
from ..analytics import registry
from ..errors import AtlasError
from ..geo.effective import resolve_area
from ..models import (
    CATEGORIES,
    AnalysisRun,
    Dataset,
    DatasetVersion,
    Feature,
    Scenario,
    ScenarioVersion,
    Workspace,
)
from ..reports import dataquality
from .narrate import claims


@dataclass
class ToolContext:
    db: Session
    ws: Workspace
    lang: str
    user_id: uuid.UUID | None = None
    focus_area: dict | None = None  # area selected on the screen
    focus_scenario: uuid.UUID | None = None  # scenario version open on the screen
    job_id: uuid.UUID | None = None
    calls: list[dict] = field(default_factory=list)  # log of this execution
    runs: list[AnalysisRun] = field(default_factory=list)


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


AREA_HELP = "Name of a mapped district, 'selected' for the area chosen on the screen, or null for the whole workspace"
Category = Literal["building", "road", "path", "park", "green", "water", "landuse", "school", "healthcare", "public_facility", "transit_stop", "public_space", "boundary", "tree", "custom", "population", "transit_route"]
Service = Literal["general_school", "kindergarten", "clinic", "family_doctor", "pharmacy", "park", "public_facility", "transit_stop", "public_space", "school", "healthcare"]


class NoArgs(Args):
    pass


class FindArgs(Args):
    category: Category
    area: str | None = Field(None, description=AREA_HELP, max_length=200)
    name: str | None = Field(None, description="Part of the object's name", max_length=100)


class AreaArgs(Args):
    kind: Literal["district_overview", "building_density", "land_use", "green_space", "accessibility", "network_check", "school_load"]
    area: str | None = Field(None, description=AREA_HELP, max_length=200)
    minutes: int | None = Field(None, ge=3, le=45, description="Walking time for access analyses")


class CoverageArgs(Args):
    category: Service
    area: str | None = Field(None, description=AREA_HELP, max_length=200)
    minutes: int = Field(10, ge=3, le=45)


class DistributionArgs(Args):
    category: Category
    area: str | None = Field(None, description=AREA_HELP, max_length=200)


class CompareAreasArgs(Args):
    areas: list[str] = Field(min_length=2, max_length=8, description="Names of mapped districts, or 'selected'")
    minutes: int = Field(10, ge=3, le=45)


class ScenarioArgs(Args):
    scenario: str | None = Field(None, max_length=200, description="Name of the scenario; null for the one on the screen or the latest")
    minutes: int = Field(10, ge=3, le=45)


class TimedArea(Args):
    area: str | None = Field(None, description=AREA_HELP, max_length=200)
    minutes: int = Field(10, ge=3, le=45)


class UnderservedArgs(TimedArea):
    missing: int = Field(2, ge=1, le=6, description="How many kinds of services must be out of reach")


class PlacesArgs(TimedArea):
    category: Literal["park", "general_school", "kindergarten", "clinic", "family_doctor"]
    places: int = Field(5, ge=1, le=10, description="How many places to find")


class TwoScenariosArgs(Args):
    first: str | None = Field(None, max_length=200, description="Name of the first scenario; null for the two edited last")
    second: str | None = Field(None, max_length=200, description="Name of the second scenario")
    minutes: int = Field(10, ge=3, le=45)


class ChangeArgs(Args):
    category: Category = "building"
    area: str | None = Field(None, description=AREA_HELP, max_length=200)


class ExplainArgs(Args):
    kind: Literal[tuple(registry.ANALYSES)]


def districts(ctx: ToolContext) -> list[tuple[uuid.UUID, str, list[str]]]:
    rows = ctx.db.execute(select(Feature.id, Feature.name, Feature.props).join(Dataset, Dataset.active_version_id == Feature.version_id)
                          .where(Dataset.workspace_id == ctx.ws.id, Feature.category == "boundary", Feature.name.is_not(None)).order_by(Feature.name)).all()
    return [(i, n, [str(v) for k, v in p.items() if k.lower() in ("name", "name:en", "name:ru")]) for i, n, p in rows]


def area_spec(ctx: ToolContext, name: str | None) -> dict:
    if not name:
        return {"type": "workspace"}
    if name.strip().lower() == "selected":
        if not ctx.focus_area:
            raise AtlasError("no_selection", "No area is selected on the screen", 422)
        return ctx.focus_area
    for i, _, names in districts(ctx):
        if any(name.strip().casefold() == n.casefold() for n in names):
            return {"type": "feature", "id": str(i)}
    raise AtlasError("area_unknown", f"There is no mapped area named “{name[:80]}”", 422, {"known": [d[1] for d in districts(ctx)][:30]})


def analyse(ctx: ToolContext, kind: str, params: dict, scenario_version_id: uuid.UUID | None = None) -> dict:
    registry.parse_params(kind, params)
    run = AnalysisRun(workspace_id=ctx.ws.id, kind=kind, params=params, scenario_version_id=scenario_version_id, created_by=ctx.user_id, job_id=ctx.job_id)
    ctx.db.add(run)
    registry.perform(ctx.db, ctx.ws, run)
    ctx.db.flush()
    if run.status != "succeeded":
        raise AtlasError(run.error_code or "analysis_failed", run.error or "The analysis failed", 422)
    ctx.runs.append(run)
    shown = texts.localize(run.result, "en")
    return {
        "run_id": str(run.id), "analysis": kind,
        "metrics": [{"name": m["label"], "value": m["text"] or m["value"], "unit": m["unit"], "kind": m["kind"]} for m in shown["metrics"]],
        "tables": [{"title": t["title"], "columns": [f"{c['label']} ({c['unit']})" for c in t["columns"]], "rows": t["rows"][:15]} for t in shown["tables"]],
        "limitations": [x["text"] for x in shown["limitations"]], "assumptions": [x["text"] for x in shown["assumptions"]],
        "sources": [{"dataset": s["name"], "date": s["observed_on"], "provider": s["provider"]} for s in run.sources],
        "ready_sentences": [c["text"] for c in claims(run, ctx.lang)],
    }


def list_datasets(ctx: ToolContext, _: NoArgs) -> dict:
    rows = ctx.db.execute(select(Dataset, DatasetVersion).join(DatasetVersion, DatasetVersion.id == Dataset.active_version_id)
                          .where(Dataset.workspace_id == ctx.ws.id).order_by(Dataset.name)).all()
    versions = dict(ctx.db.execute(select(DatasetVersion.dataset_id, func.count()).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                                   .where(Dataset.workspace_id == ctx.ws.id).group_by(DatasetVersion.dataset_id)).all())
    return {"datasets": [{"id": str(d.id), "name": d.name, "category": d.category, "objects": v.feature_count, "date": v.observed_on.isoformat() if v.observed_on else None,
                          "provider": d.provider, "license": d.license, "versions": versions.get(d.id, 1), "synthetic": d.is_synthetic} for d, v in rows]}


def find_objects(ctx: ToolContext, a: FindArgs) -> dict:
    area = resolve_area(ctx.db, ctx.ws, area_spec(ctx, a.area))
    where = [Dataset.workspace_id == ctx.ws.id, Feature.category == a.category, func.ST_Intersects(Feature.geom, func.ST_GeomFromWKB(area.geom.wkb, 4326))]
    if a.name:
        pattern = "%" + a.name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(or_(Feature.name.ilike(pattern), Feature.kind.ilike(pattern)))
    base = select(Feature).join(Dataset, Dataset.active_version_id == Feature.version_id).where(*where)
    total = ctx.db.scalar(select(func.count()).select_from(base.subquery()))
    named = ctx.db.execute(select(Feature.id, Feature.name, Feature.kind, Dataset.name).join(Dataset, Dataset.active_version_id == Feature.version_id)
                           .where(*where, Feature.name.is_not(None)).order_by(Feature.name).limit(20)).all()
    kinds = ctx.db.execute(select(Feature.kind, func.count()).join(Dataset, Dataset.active_version_id == Feature.version_id).where(*where)
                           .group_by(Feature.kind).order_by(func.count().desc()).limit(8)).all()
    sources = ctx.db.execute(select(Dataset.id, Dataset.name, Dataset.provider, DatasetVersion.observed_on).join(DatasetVersion, DatasetVersion.id == Dataset.active_version_id)
                             .where(Dataset.workspace_id == ctx.ws.id, Dataset.active_version_id.in_(select(Feature.version_id).join(Dataset, Dataset.active_version_id == Feature.version_id).where(*where)))).all()
    return {"category": a.category, "area": area.name, "total": total, "by_kind": [{"kind": k, "count": n} for k, n in kinds],
            "named_examples": [{"id": str(i), "name": n, "kind": k, "dataset": d} for i, n, k, d in named],
            "sources": [{"dataset_id": str(i), "dataset": n, "provider": p, "date": o.isoformat() if o else None} for i, n, p, o in sources]}


def list_areas(ctx: ToolContext, _: NoArgs) -> dict:
    return {"areas": [{"name": n, "also_known_as": [x for x in alias if x != n]} for _, n, alias in districts(ctx)], "selected_on_screen": bool(ctx.focus_area)}


def analyse_area(ctx: ToolContext, a: AreaArgs) -> dict:
    params = {"area": area_spec(ctx, a.area)}
    if a.minutes and a.kind in ("district_overview", "accessibility"):
        params["minutes"] = a.minutes
    return analyse(ctx, a.kind, params)


def service_coverage(ctx: ToolContext, a: CoverageArgs) -> dict:
    return analyse(ctx, "facility_coverage", {"area": area_spec(ctx, a.area), "category": a.category, "minutes": a.minutes})


def distribution(ctx: ToolContext, a: DistributionArgs) -> dict:
    return analyse(ctx, "spatial_distribution", {"area": area_spec(ctx, a.area), "category": a.category})


def compare_areas(ctx: ToolContext, a: CompareAreasArgs) -> dict:
    return analyse(ctx, "area_comparison", {"areas": [area_spec(ctx, x) for x in a.areas], "minutes": a.minutes})


def pick_scenario(ctx: ToolContext, name: str | None) -> ScenarioVersion:
    q = select(ScenarioVersion).join(Scenario).where(Scenario.workspace_id == ctx.ws.id)
    if name:
        q = q.where(func.lower(Scenario.name) == name.lower())
    elif ctx.focus_scenario:
        q = q.where(ScenarioVersion.id == ctx.focus_scenario)
    version = ctx.db.scalars(q.order_by(Scenario.updated_at.desc(), ScenarioVersion.number.desc()).limit(1)).first()
    if not version:
        raise AtlasError("no_scenario", "There is no such scenario in this workspace", 422)
    return version


def compare_scenario(ctx: ToolContext, a: ScenarioArgs) -> dict:
    version = pick_scenario(ctx, a.scenario)
    out = analyse(ctx, "scenario_comparison", {"minutes": a.minutes}, version.id)
    out["scenario"] = {"name": ctx.db.get(Scenario, version.scenario_id).name, "version": version.number}
    return out


def changes_over_time(ctx: ToolContext, a: ChangeArgs) -> dict:
    rows = ctx.db.execute(select(Dataset.id, DatasetVersion.id).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
                          .where(Dataset.workspace_id == ctx.ws.id, DatasetVersion.observed_on.is_not(None),
                                 select(Feature.id).where(Feature.version_id == DatasetVersion.id, Feature.category == a.category).exists())
                          .order_by(Dataset.id, DatasetVersion.observed_on)).all()
    dated: dict[uuid.UUID, list] = {}
    for d, v in rows:
        dated.setdefault(d, []).append(v)
    ready = next(((d, v) for d, v in dated.items() if len(v) > 1), None)
    if not ready:
        raise AtlasError("no_history", "There are no two dated versions of this data, so change cannot be measured", 422)
    return analyse(ctx, "temporal_change", {"area": area_spec(ctx, a.area), "dataset_id": str(ready[0]), "from_version": str(ready[1][0]), "to_version": str(ready[1][-1])})


def data_quality(ctx: ToolContext, _: NoArgs) -> dict:
    """The checks of the Data Quality Center for every dataset in use. They do not compare the data with the ground."""
    # A question is answered in a web request, so it does not wait for checks of large datasets. An agent works in the worker and does.
    rows = dataquality.current(ctx.db, ctx.ws, ctx.user_id, wait=ctx.job_id is not None)
    total = ctx.db.scalar(select(func.count()).select_from(Dataset).where(Dataset.workspace_id == ctx.ws.id, Dataset.active_version_id.is_not(None)))
    return {"being_checked": total - len(rows), "datasets": [{"dataset_id": r["dataset_id"], "dataset": r["name"], "date": r["observed_on"], "provider": r["provider"], "objects": r["features_used"], "without_remarks": r["clean"], "errors": r["errors"], "warnings": r["warnings"],
                          "issues": [{**x, "meaning": texts.quality(x["code"], ctx.lang)["title"]} for x in r["issues"]]} for r in rows],
            "ready_sentences": dataquality.summary(rows, ctx.lang) if rows else [], "limitations": dataquality.limitations(ctx.lang),
            "sources": [{"dataset_id": r["dataset_id"], "dataset": r["name"], "provider": r["provider"], "date": r["observed_on"]} for r in rows],
            "categories_present": sorted(ctx.db.scalars(select(Feature.category).join(Dataset, Dataset.active_version_id == Feature.version_id).where(Dataset.workspace_id == ctx.ws.id).distinct()))}


def all_districts(ctx: ToolContext, a: TimedArea) -> dict:
    return analyse(ctx, "district_profile", {"area": area_spec(ctx, a.area), "minutes": a.minutes})


def underserved_places(ctx: ToolContext, a: UnderservedArgs) -> dict:
    return analyse(ctx, "underserved", {"area": area_spec(ctx, a.area), "minutes": a.minutes, "missing": a.missing})


def places_for_new(ctx: ToolContext, a: PlacesArgs) -> dict:
    return analyse(ctx, "site_search", {"area": area_spec(ctx, a.area), "category": a.category, "minutes": a.minutes, "places": a.places})


def straight_or_walked(ctx: ToolContext, a: TimedArea) -> dict:
    return analyse(ctx, "detour", {"area": area_spec(ctx, a.area), "minutes": a.minutes})


def compare_two_scenarios(ctx: ToolContext, a: TwoScenariosArgs) -> dict:
    if a.first and a.second:
        chosen = [pick_scenario(ctx, a.first), pick_scenario(ctx, a.second)]
    else:
        latest = select(Scenario.id).where(Scenario.workspace_id == ctx.ws.id).order_by(Scenario.updated_at.desc()).limit(2)
        chosen = [ctx.db.scalars(select(ScenarioVersion).where(ScenarioVersion.scenario_id == i).order_by(ScenarioVersion.number.desc()).limit(1)).one() for i in ctx.db.scalars(latest).all()][::-1]
    if len(chosen) < 2:
        raise AtlasError("one_scenario", "There are not yet two scenarios in this workspace", 422)
    first, second = chosen
    out = analyse(ctx, "plans_comparison", {"minutes": a.minutes, "other": str(first.id)}, second.id)
    out["scenarios"] = [{"name": ctx.db.get(Scenario, v.scenario_id).name, "version": v.number} for v in chosen]
    return out


def explain_method(ctx: ToolContext, a: ExplainArgs) -> dict:
    return {"analysis": a.kind, "version": registry.ANALYSES[a.kind].version, **texts.analysis(a.kind, ctx.lang)}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[Args]
    run: Callable[[ToolContext, Args], dict]


TOOLS = {t.name: t for t in (
    Tool("list_datasets", "List the datasets of the workspace with provider, date, licence and object counts. Call it to check whether data exists.", NoArgs, list_datasets),
    Tool("list_areas", "List the mapped districts whose names can be used as an area.", NoArgs, list_areas),
    Tool("find_objects", "Count and list mapped objects of a category in an area, for example schools in a district.", FindArgs, find_objects),
    Tool("analyse_area", "Measure one area: overview, building density, land use, green space, walking access to several services, how full the schools are, or the state of the pedestrian network.", AreaArgs, analyse_area),
    Tool("service_coverage", "Share of buildings within a walking time of the nearest facility of one kind, and where the gaps are. general_school and clinic are what people usually mean; school and healthcare also count universities and pharmacies.", CoverageArgs, service_coverage),
    Tool("distribution", "Where objects of a category concentrate and whether the pattern is clustered.", DistributionArgs, distribution),
    Tool("compare_areas", "The same indicators for two or more districts side by side.", CompareAreasArgs, compare_areas),
    Tool("all_districts", "A profile of every mapped district: size, built-up share, green share, access to services.", TimedArea, all_districts),
    Tool("underserved_places", "Places where several kinds of services are out of walking reach at once, joined into zones.", UnderservedArgs, underserved_places),
    Tool("places_for_new", "Free places where a new park, school or clinic would bring the most people within a walk. Results are hypothetical and say nothing about who owns the land.", PlacesArgs, places_for_new),
    Tool("straight_or_walked", "How much longer the walk along streets is than the straight line, for the nearest services.", TimedArea, straight_or_walked),
    Tool("compare_two_scenarios", "The same indicators for two planning scenarios. Results are hypothetical.", TwoScenariosArgs, compare_two_scenarios),
    Tool("compare_scenario", "What a planning scenario changes against the current state. Results are hypothetical.", ScenarioArgs, compare_scenario),
    Tool("changes_over_time", "Difference between the oldest and the newest dated version of a category of data.", ChangeArgs, changes_over_time),
    Tool("data_quality", "What the checks of the Data Quality Center found: wrong shapes, repeats, objects out of place, missing names, dates and licences.", NoArgs, data_quality),
    Tool("explain_method", "How an analysis is calculated.", ExplainArgs, explain_method),
)}
assert set(Category.__args__) == set(CATEGORIES)


def call(ctx: ToolContext, name: str, arguments: dict, allowed: set[str], budget: int) -> tuple[bool, dict]:
    """Run a tool for an agent. Returns (ok, output); failures are returned to the caller, not raised, and are always logged."""
    started = time.perf_counter()
    entry = {"tool": name[:40], "arguments": arguments, "ok": False, "error_code": None, "run_id": None}
    before = len(ctx.runs)
    try:
        if name not in TOOLS or name not in allowed:
            raise AtlasError("tool_not_allowed", "This tool is not available to the agent", 403)
        if len(ctx.calls) >= budget:
            raise AtlasError("tool_budget", "The limit of tool calls for one task is reached", 429)
        try:
            args = TOOLS[name].args.model_validate(arguments)
        except ValidationError as e:
            raise AtlasError("bad_arguments", "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5]), 422) from None
        output = TOOLS[name].run(ctx, args)
        entry["ok"] = True
        return True, output
    except AtlasError as e:
        entry["error_code"] = e.code
        return False, {"error": e.code, "message": e.message, **e.details}
    finally:
        entry["duration_ms"] = int((time.perf_counter() - started) * 1000)
        if len(ctx.runs) > before:
            entry["run_id"] = str(ctx.runs[-1].id)
        ctx.calls.append(entry)
