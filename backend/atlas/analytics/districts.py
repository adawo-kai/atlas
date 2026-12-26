"""Every mapped district at once, places that lack services, and how far a straight line is from a real walk."""
from typing import Literal

import numpy as np
import shapely
from pydantic import Field, model_validator
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..errors import AtlasError
from .core import (
    Env,
    Facility,
    Minutes,
    Params,
    Speed,
    collection,
    feature,
    without_containers,
)
from .mobility import _limit_m, reach
from .urban import _category_mapped, _merged

LEAST_M2, MOST = 10_000, 60


def _districts(env: Env) -> list[tuple[str, object]]:
    """Named districts, cut to the study area. The outline of the whole area itself is not a district of it."""
    env.load("eff_bnd", ["boundary"])
    out, area = [], env.area.metric
    for name, wkb in env.q("select name, ST_AsBinary(geom) from eff_bnd where name is not null and ST_Dimension(geom) = 2 order by name, id"):
        shape = shapely.intersection(shapely.from_wkb(wkb), area)
        if LEAST_M2 <= shape.area < env.area.m2 * 0.98:
            out.append((name, shape))
    return without_containers(out)


def _area_in(parts: np.ndarray, shapes: list) -> np.ndarray:
    """Area of the parts inside every shape. The parts do not overlap each other."""
    out = np.zeros(len(shapes))
    if len(parts):
        tree = shapely.STRtree(parts)
        for i, s in enumerate(shapes):
            shapely.prepare(s)
            hit = tree.query(s, predicate="intersects")
            whole = shapely.covers(s, parts[hit])
            out[i] = shapely.area(parts[hit[whole]]).sum() + shapely.area(shapely.intersection(parts[hit[~whole]], s)).sum()
    return out


def _inside(shape, points: np.ndarray) -> np.ndarray:
    shapely.prepare(shape)
    return shapely.contains(shape, points)


class ProfileParams(Params):
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    measure: Literal["building_coverage", "green_share", "access_all_share"] = Field("building_coverage", description="What the map shows")


def district_profile(env: Env, p: ProfileParams) -> None:
    found = _districts(env)
    if len(found) < 2:
        raise AtlasError("no_districts", "Fewer than two named districts are mapped in this area", 422)
    if len(found) > MOST:
        env.limit("districts_cut", n=MOST, total=len(found))
        found = sorted(found, key=lambda x: -x[1].area)[:MOST]
        found.sort(key=lambda x: x[0])
    names, shapes = [n for n, _ in found], [s for _, s in found]
    size = shapely.area(np.array(shapes))
    columns: dict[str, tuple[str, list]] = {"area": ("m2", size.tolist())}
    if env.load("eff_b", ["building"]):
        points = shapely.from_wkb(env.q("select ST_AsBinary(ST_PointOnSurface(geom)) from eff_b where ST_Dimension(geom) = 2 order by id").scalars().all())
        columns["buildings"] = ("count", [int(_inside(s, points).sum()) for s in shapes])
        columns["building_coverage"] = ("pct", (_area_in(_merged(env, "eff_b"), shapes) / size * 100).tolist())
    else:
        env.limit("block_unavailable", block="buildings")
    if env.load("eff_g", ["park", "green"]) or _category_mapped(env, ["park", "green"]):
        columns["green_share"] = ("pct", (_area_in(_merged(env, "eff_g"), shapes) / size * 100).tolist())
        env.limit("green_mapped_only")
    else:
        env.limit("block_unavailable", block="green")
    try:
        r = reach(env, p.categories, _limit_m(p.minutes, p.speed_kmh), 100)
    except AtlasError as e:
        if e.code not in ("no_data", "no_network"):
            raise
        env.limit("block_unavailable", block="access")
    else:
        at, ok = shapely.points(r.start.xy), np.isfinite(r.dist)
        inside = [_inside(s, at) for s in shapes]
        who = r.start.people if r.start.people is not None and r.start.people.sum() > 0 else None
        weight = who if who is not None else np.ones(len(r.start.xy))
        share = lambda row: [float(weight[i & row].sum() / weight[i].sum() * 100) if weight[i].sum() > 0 else None for i in inside]  # noqa: E731
        if who is not None:
            columns["people"] = ("count", [round(float(who[i].sum())) for i in inside])
            columns["people_per_ha"] = ("per_ha", [float(who[i].sum()) / a * 10_000 for i, a in zip(inside, size)])
            env.assume("shares_of_people")
        columns["access_all_share"] = ("pct", share(ok.all(axis=0)))
        for k, c in enumerate(r.mapped):
            columns[f"access_{c}"] = ("pct", share(ok[k]))
        env.assume("walking_speed", kmh=p.speed_kmh)
        env.metric("threshold_time", p.minutes, "min", "assumption")
        env.limit("facility_no_capacity")
        env.limit("extent_edge")
    if len(columns) == 1:
        raise AtlasError("no_data", "There is no data in these districts", 422)
    env.table("district_profile", [("name", "text"), *((k, u) for k, (u, _) in columns.items())], [[n, *(v[i] for _, v in columns.values())] for i, n in enumerate(names)])
    env.metric("districts_compared", len(names), "count", "observed")
    for key in ("building_coverage", "green_share", "access_all_share"):
        if key in columns and (known := [v for v in columns[key][1] if v is not None]):
            env.metric(f"district_{key}_min", min(known), "pct")
            env.metric(f"district_{key}_max", max(known), "pct")
    shown = p.measure if p.measure in columns else next(k for k in ("building_coverage", "green_share", "access_all_share") if k in columns)
    order = np.argsort(-size)  # a small district inside a large one is drawn above it
    env.geo = collection([feature(env.lonlat(shapely.simplify(shapes[i], 2)), value=round(columns[shown][1][i], 1), name=names[i]) for i in order if columns[shown][1][i] is not None],
                         "value", "share", unit="pct", title=shown)
    env.complete("districts_cover", min(1, float(shapely.union_all(shapes).area) / env.area.m2))


class UnderservedParams(Params):
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    missing: int = Field(2, ge=1, le=6, description="A place is underserved when at least this many kinds of services are out of reach")
    cell_m: float = Field(100, ge=50, le=500)

    @model_validator(mode="after")
    def _possible(self):
        self.categories = list(dict.fromkeys(self.categories))
        if self.missing > len(self.categories):
            raise ValueError("missing cannot be larger than the number of categories")
        return self


def underserved(env: Env, p: UnderservedParams) -> None:
    r = reach(env, p.categories, _limit_m(p.minutes, p.speed_kmh), p.cell_m)
    need = min(p.missing, len(r.mapped))
    lacks = ~np.isfinite(r.dist)
    poor = lacks.sum(axis=0) >= need
    n, noun = len(poor), "buildings" if r.start.from_buildings else "cells"
    who = r.start.people if r.start.people is not None and r.start.people.sum() > 0 else None
    env.metric(f"{noun}_total", n, "count", "observed")
    env.metric(f"{noun}_underserved", int(poor.sum()), "count")
    env.metric("underserved_share", poor.mean() * 100 if n else None, "pct")
    if who is not None:
        env.metric("people_total", round(float(who.sum())), "count", "estimated")
        env.metric("people_underserved", round(float(who[poor].sum())), "count", "estimated")
        env.metric("people_underserved_share", float(who[poor].sum() / who.sum()) * 100, "pct", "estimated")
    env.metric("missing_at_least", need, "count", "assumption", n=len(r.mapped))
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.assume("underserved_rule", n=need, total=len(r.mapped))
    env.limit("facility_no_capacity")
    env.limit("extent_edge")
    # Neighbouring cells where at least half of the buildings are underserved form one zone.
    cell = r.grid.index(r.start.xy)
    ok = cell >= 0
    m = len(r.grid.cells)
    total, bad = np.bincount(cell[ok], minlength=m), np.bincount(cell[ok], weights=poor[ok].astype(float), minlength=m)
    chosen = np.flatnonzero((total > 0) & (bad * 2 >= total))
    rows, shapes = [], []
    if len(chosen):
        cells = r.grid.cells[chosen]
        a, b = shapely.STRtree(cells).query(shapely.buffer(cells, 0.5), predicate="intersects")
        _, label = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(len(cells),) * 2), directed=False)
        zone_of = np.full(m, -1)
        zone_of[chosen] = label
        zone = np.where(ok, zone_of[np.maximum(cell, 0)], -1)
        districts = _districts(env)
        for z in range(label.max() + 1):
            here = (zone == z) & poor
            shape = shapely.union_all(cells[label == z])
            near = max(districts, key=lambda d: d[1].intersection(shape).area, default=None)
            place = near[0] if near and near[1].intersects(shape) else None
            shares = lacks[:, here].mean(axis=1)
            worst = int(np.argmax(shares))
            rows.append([z, place, int(here.sum()), shape.area, r.mapped[worst], float(shares[worst] * 100), round(float(who[here].sum())) if who is not None else 0])
            shapes.append(shape)
    order = sorted(range(len(rows)), key=lambda i: (-rows[i][6], -rows[i][2], -rows[i][3]))
    env.metric("underserved_zones", len(rows), "count")
    env.table("underserved_zones", [("zone", "count"), ("place", "text"), (noun, "count"), ("area", "m2"), ("missing_most", "category"), ("missing_share", "pct"), *([("people", "count")] if who is not None else [])],
              [[k + 1, *rows[i][1:7 if who is not None else 6]] for k, i in enumerate(order[:15])])
    env.table("missing_by_category", [("category", "category"), (noun, "count"), ("lacking_share", "pct"), *([("people", "count")] if who is not None else [])],
              [[c, int(lacks[k].sum()), float(lacks[k].mean() * 100), *([round(float(who[lacks[k]].sum()))] if who is not None else [])] for k, c in enumerate(r.mapped)])
    env.geo = collection([feature(env.lonlat(shapely.simplify(shapes[i], 1)), value=rows[i][6 if who is not None else 2], name=str(k + 1)) for k, i in enumerate(order)], "value", "count", unit="count", title="people_underserved" if who is not None else f"{noun}_underserved")


class DetourParams(Params):
    category: Facility = "school"
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    cell_m: float = Field(100, ge=50, le=500)


def detour(env: Env, p: DetourParams) -> None:
    limit = _limit_m(p.minutes, p.speed_kmh)
    # Walks are followed further than the threshold: otherwise the longest detours, which matter most, would be missing.
    r = reach(env, [p.category], limit * 3, p.cell_m)
    n, walk = len(r.start.xy), r.dist[0]
    line = np.full(n, np.inf)
    if r.geoms[0]:
        (i, _), d = shapely.STRtree(r.geoms[0]).query_nearest(shapely.points(r.start.xy), return_distance=True, all_matches=False)
        line[i] = d
    by_line, by_walk = line <= limit, walk <= limit
    noun = "buildings" if r.start.from_buildings else "cells"
    env.metric(f"{noun}_total", n, "count", "observed")
    env.metric("coverage_straight", by_line.mean() * 100 if n else None, "pct", category=p.category)
    env.metric("coverage_network", by_walk.mean() * 100 if n else None, "pct", category=p.category)
    only = by_line & ~by_walk
    env.metric(f"{noun}_only_straight", int(only.sum()), "count")
    # The ratio says nothing next to the door, so it is taken from 50 m on.
    fair = np.isfinite(walk) & (line >= 50)
    if fair.any():
        ratio = walk[fair] / line[fair]
        env.metric("detour_median", float(np.median(ratio)), "ratio")
        env.metric("detour_p90", float(np.percentile(ratio, 90)), "ratio")
    env.metric("threshold_distance", limit, "m", "assumption")
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.limit("facility_no_capacity")
    env.limit("extent_edge")
    cell = r.grid.index(r.start.xy)
    ok = cell >= 0
    m = len(r.grid.cells)
    total, bad = np.bincount(cell[ok], minlength=m), np.bincount(cell[ok], weights=only[ok].astype(float), minlength=m)
    env.geo = collection([feature(env.lonlat(c), value=round(b / t * 100, 1), n=int(t)) for c, t, b in zip(r.grid.cells, total, bad) if t], "value", "share", unit="pct", title="only_straight_share", cell_m=r.grid.edge_m)
