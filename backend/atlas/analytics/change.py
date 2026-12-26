"""Comparisons: scenario against baseline, area against area, date against date."""
import uuid
from dataclasses import replace
from functools import partial

import numpy as np
import shapely
from pydantic import Field
from sqlalchemy import select, text

from ..errors import AtlasError, not_found
from ..geo.effective import State, load_state, resolve_area, stale_targets
from ..models import Dataset, DatasetVersion, Scenario
from . import core, mobility, urban
from .core import (
    AREA,
    AreaSpec,
    Env,
    Facility,
    Minutes,
    Params,
    Speed,
    collection,
    feature,
)


def _sub(env: Env, state: State | None = None, area=None, memo: dict | None = None) -> Env:
    return Env(env.db, env.ws, state or env.state, area or env.area, memo=memo)


def _pick(env: Env, *keys: str) -> dict:
    return {m["key"]: m for m in env.metrics if m["key"] in keys}


CORE_KEYS = ("building_count", "building_footprint_area", "building_coverage", "green_area", "green_share", "park_count", "classified_share")


def core_metrics(env: Env, categories: list[str], minutes: int, speed: float, only: list[str] | None = None) -> tuple[list[dict], dict, dict | None]:
    """The metric set used by every comparison. Returns metrics, access rows by category and the access cells.

    A block without data is skipped and reported as a limitation instead of being shown as zero.
    """
    metrics, access, cells = [], {}, None
    blocks = {  # with the categories of objects that each of them reads
        "buildings": (urban.building_density, urban.DensityParams(), ["building"]),
        "green": (urban.green_space, urban.GreenParams(), ["park", "green", "tree"]),
        "land_use": (urban.land_use, urban.PlainParams(), ["landuse", "park", "green", "water"]),
        "access": (mobility.accessibility, mobility.AccessParams(categories=categories, minutes=minutes, speed_kmh=speed), ["building", "road", "path", *categories]),
    }

    def calculate(fn, params) -> tuple[Env | None, dict]:
        sub = _sub(env, replace(env.state, used={}), memo=env.memo)
        try:
            fn(sub, params)
        except AtlasError as e:
            if e.code not in ("no_data", "no_network"):
                raise
            return None, sub.state.used
        return sub, sub.state.used

    for name, (fn, params, reads) in blocks.items():
        if only and name not in only:
            continue
        sub, used = env.once((name,), reads, partial(calculate, fn, params))
        env.state.add_used(used)
        if sub is None:
            env.limit("block_unavailable", block=name)
            continue
        metrics += [m for m in sub.metrics if m["key"] in CORE_KEYS or m["key"] in ("access_all_share", "access_mean_categories", "people_total", "people_access_all_share")]
        for item in sub.limitations:
            env.limit(item["code"], **item["params"])
        for item in sub.assumptions:
            env.assume(item["code"], **item["params"])
        env.completeness += [c for c in sub.completeness if c not in env.completeness]
        if name == "access":
            access = {r[0]: r for r in sub.tables[0]["rows"]}
            cells = sub.geo
    return metrics, access, cells


class OverviewParams(Params):
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8


def district_overview(env: Env, p: OverviewParams) -> None:
    env.metric("area_size", env.area.m2, "m2")
    metrics, access, cells = core_metrics(env, p.categories, p.minutes, p.speed_kmh)
    if not metrics:
        raise AtlasError("no_data", "There is no data in this area", 422)
    env.metrics += metrics
    if access:
        env.table("access_by_category", mobility.access_columns(list(access.values())), list(access.values()))
        env.metric("threshold_time", p.minutes, "min", "assumption")
    env.geo = cells


class AreasParams(core.Strict):
    areas: list[AreaSpec] = Field(min_length=2, max_length=8)
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    datasets: list[uuid.UUID] | None = Field(None, max_length=50)


def area_comparison(env: Env, p: AreasParams) -> None:
    rows, shapes, keys = [], [], []
    for i, spec in enumerate(p.areas):
        area = resolve_area(env.db, env.ws, spec.model_dump(mode="json"))
        sub = _sub(env, area=area)
        metrics, access, _ = core_metrics(sub, p.categories, p.minutes, p.speed_kmh)
        values = {"area_size": (area.m2, "m2")} | {m["key"]: (m["value"], m["unit"]) for m in metrics}
        values |= {f"access:{c}": (r[2], "pct") for c, r in access.items()} | {f"people:{c}": (r[5], "pct") for c, r in access.items() if len(r) > 5}
        if area.clipped_share:
            env.limit("one_area_clipped", name=area.name or str(i + 1), pct=round(area.clipped_share * 100, 1))
        for item in sub.limitations:
            env.limit(item["code"], **item["params"])
        for item in sub.assumptions:
            env.assume(item["code"], **item["params"])
        rows.append((area.name or f"#{i + 1}", values))
        keys += [k for k in values if k not in keys]
        shapes.append(feature(env.lonlat(shapely.simplify(area.metric, 2)), value=i, name=area.name or f"#{i + 1}"))
    unit = {k: next(v[k][1] for _, v in rows if k in v) for k in keys}
    env.table("area_comparison", [("metric", "metric"), *[(name, "value") for name, _ in rows]],
              [[{"key": k, "unit": unit[k]}, *[v[k][0] if k in v else None for _, v in rows]] for k in keys])
    env.metric("areas_compared", len(rows), "count", "observed")
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.geo = collection(shapes, "value", "areas", unit="area", title="areas_compared")


class ScenarioParams(Params):
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8


def scenario_comparison(env: Env, p: ScenarioParams) -> None:
    after_state = env.state
    if after_state.scenario_version is None:
        raise AtlasError("scenario_required", "Choose a scenario to compare", 422)
    before_state = State(env.ws, after_state.versions, None, after_state.dataset_filter, after_state.used)
    _compare(env, p, before_state, "scenario_comparison", "before", "after")
    kinds = env.db.execute(text("select op, category, count(*) from scenario_changes where version_id = :v group by 1, 2 order by 1, 2"),
                           {"v": after_state.scenario_version.id}).all()
    if not kinds:
        env.limit("scenario_empty")
    env.table("changes", [("op", "op"), ("category", "category"), ("objects", "count")], [list(k) for k in kinds])


class PlansParams(ScenarioParams):
    other: uuid.UUID = Field(description="Version of the scenario to compare with")


def plans_comparison(env: Env, p: PlansParams) -> None:
    """Two scenarios against each other: the same calculations on both."""
    if env.state.scenario_version is None:
        raise AtlasError("scenario_required", "Choose a scenario to compare", 422)
    if p.other == env.state.scenario_version.id:
        raise AtlasError("same_scenario", "Choose two different scenarios or versions", 422)
    other = load_state(env.db, env.ws, p.other, p.datasets)
    if other.versions != env.state.versions:
        env.limit("different_data")
    names = [f"{env.db.get(Scenario, v.scenario_id).name[:80]}, {v.number}" for v in (other.scenario_version, env.state.scenario_version)]
    _compare(env, p, other, "plans_comparison", *names)
    env.state.add_used(other.used)  # the data of both is named as a source
    if stale := stale_targets(env.db, other):
        env.limit("stale_target", n=stale)


def _compare(env: Env, p: ScenarioParams, before_state: State, table: str, first: str, second: str) -> None:
    after_state = env.state
    memo = {}
    before, after = _sub(env, before_state, memo=memo), _sub(env, after_state, memo=memo)
    m0, a0, g0 = core_metrics(before, p.categories, p.minutes, p.speed_kmh)
    m1, a1, g1 = core_metrics(after, p.categories, p.minutes, p.speed_kmh)
    if not m0 and not m1:
        raise AtlasError("no_data", "There is no data in this area", 422)
    old, new = {m["key"]: m for m in m0}, {m["key"]: m for m in m1}
    rows = []
    changed = 0
    for key in dict.fromkeys([*old, *new]):
        x, y = old.get(key), new.get(key)
        rows.append(_delta({"key": key, "unit": (x or y)["unit"], "params": (x or y).get("params")}, x and x["value"], y and y["value"]))
    for c in dict.fromkeys([*a0, *a1]):
        rows.append(_delta({"key": f"access:{c}", "unit": "pct"}, a0.get(c, [None] * 3)[2], a1.get(c, [None] * 3)[2]))
    for c in dict.fromkeys([*a0, *a1]):
        x, y = (side.get(c, [])[5:6] for side in (a0, a1))
        if x and y:
            rows.append(_delta({"key": f"people:{c}", "unit": "pct"}, x[0], y[0]))
    changed = sum(1 for r in rows if r[3] not in (None, 0))
    env.table(table, [("metric", "metric"), (first, "value"), (second, "value"), ("difference", "value"), ("change_pct", "pct")], rows)
    env.metric("metrics_changed", changed, "count")
    env.metric("metrics_unchanged", sum(1 for r in rows if r[3] == 0), "count")

    # Difference map: the same cells in both states, value = change in the mean number of facility types within reach.
    # The buildings are the origins, so cells whose buildings changed are compared through their averages.
    cells = []
    if g0 and g1:
        index = {_cell_key(f): f for f in g0["features"]}
        better = worse = homes_better = homes_worse = 0
        for f in g1["features"]:
            was = index.get(_cell_key(f))
            if not was:
                continue
            d = round(f["properties"]["value"] - was["properties"]["value"], 2)
            if abs(d) >= 0.01:
                n = f["properties"]["n"]
                better, worse = better + (d > 0), worse + (d < 0)
                homes_better, homes_worse = homes_better + n * (d > 0), homes_worse + n * (d < 0)
                cells.append({**f, "properties": {"value": d, "before": was["properties"]["value"], "after": f["properties"]["value"], "n": n}})
        env.metric("cells_improved", better, "count")
        env.metric("cells_worsened", worse, "count")
        env.metric("buildings_in_improved_cells", homes_better, "count")
        env.metric("buildings_in_worsened_cells", homes_worse, "count")
    env.geo = collection(cells, "value", "diverging", unit="count_of", title="access_difference", max=len(p.categories))
    for sub in (before, after):
        for item in sub.limitations:
            env.limit(item["code"], **item["params"])
        for item in sub.assumptions:
            env.assume(item["code"], **item["params"])
    env.completeness = after.completeness
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.limit("hypothetical")


def _cell_key(f: dict) -> tuple:
    c = f["geometry"]["coordinates"]
    while isinstance(c[0][0], list):
        c = c[0]
    pts = np.array(c)
    return tuple(np.round(pts.min(axis=0), 5)) + tuple(np.round(pts.max(axis=0), 5))


def _delta(metric: dict, before, after) -> list:
    if before is None or after is None:
        return [metric, before, after, None, None]
    diff = after - before
    if abs(diff) <= 1e-9 * max(1, abs(before)):
        diff = 0
    # A percentage change needs a non-zero start; for shares the difference is already in percentage points.
    pct = diff / before * 100 if before and metric["unit"] != "pct" else None
    return [metric, before, after, diff, pct]


class TemporalParams(Params):
    dataset_id: uuid.UUID
    from_version: uuid.UUID
    to_version: uuid.UUID


def temporal_change(env: Env, p: TemporalParams) -> None:
    found = {v.id: v for v in env.db.scalars(select(DatasetVersion).join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(
        Dataset.workspace_id == env.ws.id, Dataset.id == p.dataset_id, DatasetVersion.id.in_([p.from_version, p.to_version])))}
    if len(found) != 2:
        raise not_found("Dataset version")
    old, new = found[p.from_version], found[p.to_version]
    if not old.observed_on or not new.observed_on:
        raise AtlasError("no_dates", "Both versions need a date of the data before they can be compared", 422)
    if old.observed_on >= new.observed_on:
        raise AtlasError("dates_order", "The first version must be older than the second", 422)
    env.state.versions = {p.dataset_id: new.id}
    srid = int(env.ws.metric_srid)
    env.q("drop table if exists chg, pairs, res")
    # Objects without an identifier in the source are matched by an identical outline; repeated identifiers are matched in order, not multiplied.
    key = "coalesce(source_ref, category || md5(ST_AsBinary(geom)))"
    env.q(f"""create temp table chg on commit drop as
        with a as (select id, {key} as ref, row_number() over (partition by {key} order by id) as nth, name, kind, category, ST_Transform(geom, {srid}) geom from features where version_id = :old
                     and ST_Intersects(geom, ST_Transform({AREA}, 4326))),
             b as (select id, {key} as ref, row_number() over (partition by {key} order by id) as nth, name, kind, category, ST_Transform(geom, {srid}) geom from features where version_id = :new
                     and ST_Intersects(geom, ST_Transform({AREA}, 4326)))
        select coalesce(b.id, a.id) id, coalesce(b.name, a.name) as name, coalesce(b.category, a.category) category, a.id a_id, b.id b_id,
               a.geom ga, b.geom gb, a.kind ka, b.kind kb, a.name na, b.name nb
          from a full join b on a.ref = b.ref and a.nth = b.nth""", old=old.id, new=new.id)
    # An object redrawn under a new id is not a demolition plus a construction: pairs that overlap by half or more are joined.
    env.q("create index on chg using gist(ga)")
    env.q("""create temp table pairs on commit drop as
        select distinct on (n.id) n.id nid, o.id oid from chg n join chg o on n.a_id is null and o.b_id is null and ST_Intersects(n.gb, o.ga)
         where ST_Dimension(n.gb) = 2 and ST_Dimension(o.ga) = 2
           and ST_Area(ST_Intersection(n.gb, o.ga)) >= 0.5 * greatest(ST_Area(n.gb), ST_Area(o.ga)) order by n.id, o.id""")
    env.q("""create temp table res on commit drop as
        select c.id, c.name, c.category, case when p.nid is not null then 'redrawn' when a_id is null then 'added' when b_id is null then 'removed'
                 when not ST_Equals(ST_SnapToGrid(ga, 0.05), ST_SnapToGrid(gb, 0.05)) then 'reshaped'
                 when ka is distinct from kb or na is distinct from nb then 'attributes' else 'same' end as what, coalesce(gb, ga) geom, ga, gb
          from chg c left join pairs p on p.nid = c.id where c.id not in (select oid from pairs)""")
    counts = dict(env.q("select what, count(*) from res group by 1").all())
    n_old, n_new = env.q("select count(ga), count(gb) from chg").one()
    env.metric("objects_before", n_old, "count", "observed")
    env.metric("objects_after", n_new, "count", "observed")
    for key in ("added", "removed", "reshaped", "redrawn", "attributes", "same"):
        env.metric(f"objects_{key}", counts.get(key, 0), "count")
    a_old, a_new = (float(shapely.area(urban.united(shapely.from_wkb(env.q(f"select ST_AsBinary({g}) from chg where ST_Dimension({g}) = 2 order by id").scalars().all()), env.area.metric)).sum()) for g in ("ga", "gb"))
    if a_old or a_new:
        env.metric("mapped_area_before", a_old or 0, "m2")
        env.metric("mapped_area_after", a_new or 0, "m2")
    cap = 6000
    rows = env.q("""select name, category, what, ST_AsBinary(case when ST_Dimension(geom) = 0 then geom else ST_SimplifyPreserveTopology(geom, 0.4) end) g
                      from (select *, row_number() over (partition by what order by id) as nth from res where what in ('added', 'removed', 'reshaped')) x order by nth, what limit :cap""", cap=cap).all()
    if len(rows) == cap:
        env.limit("map_truncated", n=cap)
    env.geo = collection([feature(env.lonlat(shapely.from_wkb(r.g)), value=r.what, name=r.name) for r in rows], "value", "change", unit="change", title="objects_added")
    env.table("versions", [("version", "text"), ("observed_on", "date"), ("objects", "count")],
              [[str(v.number), v.observed_on.isoformat(), n] for v, n in ((old, n_old), (new, n_new))])
    env.limit("change_is_in_data")
    env.state.used = {old.id: n_old, new.id: n_new}
