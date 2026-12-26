"""The list of analyses, and the one function that runs them."""
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ..errors import AtlasError
from ..geo.effective import load_state, resolve_area, sources_of, stale_targets
from ..models import AnalysisRun, Workspace
from . import change, districts, mobility, schools, sites, transit, urban
from .core import Env, Params


@dataclass(frozen=True)
class Analysis:
    kind: str
    group: str  # urban | mobility | environment | scenario | history
    params: type[BaseModel]
    run: Callable
    version: str = "1.0"  # raise it when the method changes, stored with every result


ANALYSES = {a.kind: a for a in (
    Analysis("district_overview", "urban", change.OverviewParams, change.district_overview),
    Analysis("building_density", "urban", urban.DensityParams, urban.building_density),
    Analysis("land_use", "urban", urban.PlainParams, urban.land_use),
    Analysis("spatial_distribution", "urban", urban.DistributionParams, urban.spatial_distribution),
    Analysis("area_comparison", "urban", change.AreasParams, change.area_comparison),
    Analysis("district_profile", "urban", districts.ProfileParams, districts.district_profile),
    Analysis("green_space", "environment", urban.GreenParams, urban.green_space),
    Analysis("facility_coverage", "mobility", mobility.CoverageParams, mobility.facility_coverage, version="1.2"),
    Analysis("accessibility", "mobility", mobility.AccessParams, mobility.accessibility),
    Analysis("underserved", "mobility", districts.UnderservedParams, districts.underserved),
    Analysis("detour", "mobility", districts.DetourParams, districts.detour),
    Analysis("site_search", "mobility", sites.SitesParams, sites.site_search, version="1.1"),
    Analysis("school_load", "urban", schools.LoadParams, schools.school_load),
    Analysis("transit_reach", "mobility", transit.TransitParams, transit.transit_reach, version="1.1"),
    Analysis("catchment", "mobility", mobility.CatchmentParams, mobility.catchment, version="1.1"),
    Analysis("route", "mobility", mobility.RouteParams, mobility.route),
    Analysis("network_check", "mobility", Params, mobility.network_check),
    Analysis("scenario_comparison", "scenario", change.ScenarioParams, change.scenario_comparison),
    Analysis("plans_comparison", "scenario", change.PlansParams, change.plans_comparison),
    Analysis("temporal_change", "history", change.TemporalParams, change.temporal_change),
)}


def parse_params(kind: str, params: dict) -> BaseModel:
    if kind not in ANALYSES:
        raise AtlasError("unknown_analysis", "There is no such analysis", 404)
    try:
        return ANALYSES[kind].params.model_validate(params or {})
    except ValidationError as e:
        fields = [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()[:20]]
        raise AtlasError("validation_error", "Some parameters are not valid", 422, {"fields": fields}) from None


def execute(db: Session, ws: Workspace, kind: str, params: dict, scenario_version_id: uuid.UUID | None = None) -> dict:
    """Run an analysis in the caller's transaction. Returns result, geo, sources, params, method_version, duration_ms."""
    started = time.perf_counter()
    parsed = parse_params(kind, params)
    clean = parsed.model_dump(mode="json")
    state = load_state(db, ws, scenario_version_id, getattr(parsed, "datasets", None))
    env = Env(db, ws, state, resolve_area(db, ws, clean.get("area")))
    if stale := stale_targets(db, state):
        env.limit("stale_target", n=stale)
    ANALYSES[kind].run(env, parsed)
    sources = sources_of(db, env.state)
    if any(s["synthetic"] for s in sources):
        env.limit("synthetic_data")
    if any(s["observed_on"] is None for s in sources):
        env.limit("undated_sources")
    if scenario_version_id:
        env.limit("hypothetical")
    return {"result": env.result(), "geo": env.geo, "sources": sources, "params": clean, "method_version": ANALYSES[kind].version,
            "duration_ms": int((time.perf_counter() - started) * 1000)}


def perform(db: Session, ws: Workspace, run: AnalysisRun) -> AnalysisRun:
    """Execute a stored run and write the outcome into it. AtlasError is recorded, anything else propagates."""
    run.status = "running"
    db.flush()
    try:
        with db.begin_nested():
            out = execute(db, ws, run.kind, run.params, run.scenario_version_id)
    except AtlasError as e:
        run.status, run.error_code, run.error = "failed", e.code, e.message
        return run
    for key, value in out.items():
        setattr(run, key, value)
    run.status = "succeeded"
    return run
