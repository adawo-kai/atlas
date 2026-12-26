"""Walking access to facilities, catchments and routes."""
from dataclasses import dataclass
from typing import Literal

import numpy as np
import shapely
from pydantic import Field, model_validator

from ..errors import AtlasError
from ..geo import crs
from . import core
from .core import (
    Env,
    Facility,
    Minutes,
    Params,
    Position,
    Speed,
    collection,
    feature,
    hex_grid,
)
from .urban import _category_mapped


def _limit_m(minutes: float, speed: float) -> float:
    return minutes * speed * 1000 / 60


class CoverageParams(Params):
    category: Facility = "school"
    mode: Literal["network", "straight"] = "network"
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    distance_m: float | None = Field(None, ge=50, le=5000, description="Threshold for straight-line mode; by default the walking distance")
    cell_m: float = Field(100, ge=50, le=500)


def facility_coverage(env: Env, p: CoverageParams) -> None:
    limit = p.distance_m if p.mode == "straight" and p.distance_m else _limit_m(p.minutes, p.speed_kmh)
    # Facilities outside the study area also serve it, so they are read with a margin.
    if not env.load("eff_fac", [p.category], limit) and not _category_mapped(env, [p.category]):
        env.need("eff_fac", [p.category], limit)
    facilities = core.geoms_of(env, "eff_fac", p.category)
    grid = hex_grid(env, p.cell_m)
    start = core.origins(env, grid)
    if p.mode == "network":
        net = env.network
        node, extra = net.attach(start.xy)
        dist = np.where(node >= 0, net.nearest(facilities, limit)[np.maximum(node, 0)] + extra, np.inf)
        far = int((node < 0).sum())
        env.assume("walking_speed", kmh=p.speed_kmh)
        if far:
            env.limit("origins_off_network", n=far)
    else:
        tree = shapely.STRtree(facilities) if facilities else None
        dist = np.full(len(start.xy), np.inf)
        if tree:
            (i, _), d = tree.query_nearest(shapely.points(start.xy), return_distance=True, all_matches=False)
            dist[i] = d
        env.limit("straight_line")
    covered = dist <= limit
    n = len(start.xy)
    unit = "buildings" if start.from_buildings else "cells"
    env.metric("facility_count", len([1 for f in facilities if f.intersects(env.area.metric)]), "count", "observed", category=p.category)
    env.metric("threshold_distance", limit, "m", "assumption")
    env.metric(f"{unit}_total", n, "count", "observed")
    env.metric(f"{unit}_covered", int(covered.sum()), "count")
    env.metric("coverage_share", covered.mean() * 100 if n else None, "pct", category=p.category)
    env.metric(f"{unit}_uncovered", int((~covered).sum()), "count")
    if start.people is not None:
        near, everyone = float(start.people[covered].sum()), float(start.people.sum())
        env.metric("people_total", round(everyone), "count", "estimated")
        env.metric("people_covered", round(near), "count", "estimated")
        env.metric("people_uncovered", round(everyone - near), "count", "estimated")
        env.metric("people_coverage_share", near / everyone * 100 if everyone else None, "pct", "estimated", category=p.category)
    if covered.any():
        reach = np.sort(dist[covered])
        env.metric("median_distance_covered", float(np.median(reach)), "m")
        if p.mode == "network":
            env.metric("median_time_covered", float(np.median(reach)) / (p.speed_kmh * 1000 / 60), "min")
    env.limit("facility_no_capacity")
    env.limit("extent_edge")
    idx = grid.index(start.xy)
    ok = idx >= 0
    total = np.bincount(idx[ok], minlength=len(grid.cells))
    hit = np.bincount(idx[ok], weights=covered[ok].astype(float), minlength=len(grid.cells))
    env.geo = collection([feature(env.lonlat(c), value=round(h / t * 100, 1), n=int(t)) for c, t, h in zip(grid.cells, total, hit) if t], "value", "share",
                         unit="pct", title="coverage_share", cell_m=grid.edge_m)
    if start.from_buildings and (rows := _by_district(env, start.xy, covered, start.people)):
        columns = [("buildings", "count"), ("uncovered", "count"), ("coverage_share", "pct")] if start.people is None else [("people", "count"), ("people_without", "count"), ("people_share", "pct")]
        env.table("coverage_by_district", [("name", "text"), *columns], rows)


def _by_district(env: Env, xy: np.ndarray, covered: np.ndarray, people: np.ndarray | None, least: int = 20) -> list[list]:
    """The same buildings, or the people who live in them, grouped by mapped district, the lowest share first. Only the part of a district inside the study area counts."""
    if not env.load("eff_bnd", ["boundary"]):
        return []
    points, rows = shapely.points(xy), []
    named = [(name, shapely.from_wkb(wkb)) for name, wkb in env.q("select name, ST_AsBinary(geom) from eff_bnd where name is not null order by id")]
    for name, shape in core.without_containers(named):
        shapely.prepare(shape)
        inside = shapely.contains(shape, points)
        if (n := int(inside.sum())) < least:
            continue
        hit = int(covered[inside].sum())
        if people is not None:
            n, hit = float(people[inside].sum()), float(people[inside & covered].sum())
        if n:
            rows.append([name, round(n), round(n - hit), hit / n * 100])
    return sorted(rows, key=lambda r: r[3]) if len(rows) > 1 else []


class AccessParams(Params):
    categories: list[Facility] = Field(default=["school", "healthcare", "park", "transit_stop"], min_length=1, max_length=6)
    minutes: Minutes = 15
    speed_kmh: Speed = 4.8
    cell_m: float = Field(100, ge=50, le=500)

    @model_validator(mode="after")
    def _unique(self):
        self.categories = list(dict.fromkeys(self.categories))
        return self


@dataclass
class Reach:
    """Distance along the network from every origin to the nearest facility of every kind."""
    mapped: list[str]  # kinds that the workspace has data of
    grid: core.Grid
    start: core.Origins
    net: object
    node: np.ndarray
    extra: np.ndarray
    dist: np.ndarray  # kinds x origins, metres; infinite beyond the limit
    geoms: list[list]


def reach(env: Env, categories: list[str], limit: float, cell_m: float) -> Reach:
    env.load("eff_fac", categories, limit)
    mapped = [c for c in categories if _category_mapped(env, [c]) or core.geoms_of(env, "eff_fac", c)]
    for c in categories:
        if c not in mapped:
            env.limit("category_missing", category=c)
    if not mapped:
        env.need("eff_fac", categories, limit)
    net = env.network
    grid = hex_grid(env, cell_m)
    start = core.origins(env, grid)
    node, extra = net.attach(start.xy)
    if (off := int((node < 0).sum())):
        env.limit("origins_off_network", n=off)
    geoms = [core.geoms_of(env, "eff_fac", c) for c in mapped]
    dist = np.array([env.once(("nearest", c, limit, cell_m), ["building", "road", "path", c], lambda g=g: np.where(node >= 0, net.nearest(g, limit)[np.maximum(node, 0)] + extra, np.inf))
                     for c, g in zip(mapped, geoms)])
    return Reach(mapped, grid, start, net, node, extra, np.where(dist <= limit, dist, np.inf), geoms)


ACCESS_COLUMNS = [("category", "category"), ("facilities", "count"), ("coverage_share", "pct"), ("median_time", "min"), ("mean_reachable", "decimal")]
PEOPLE_COLUMNS = [("people_share", "pct"), ("people_without", "count")]


def access_columns(rows: list) -> list[tuple[str, str]]:
    return ACCESS_COLUMNS + (PEOPLE_COLUMNS if rows and len(rows[0]) > len(ACCESS_COLUMNS) else [])


def accessibility(env: Env, p: AccessParams) -> None:
    limit = _limit_m(p.minutes, p.speed_kmh)
    r = reach(env, p.categories, limit, p.cell_m)
    mapped, grid, start, on = r.mapped, r.grid, r.start, r.node >= 0
    reached = np.isfinite(r.dist)
    rows = []
    for k, c in enumerate(mapped):
        counts = env.once(("count", c, limit, p.cell_m), ["building", "road", "path", c],
                          lambda k=k: r.net.count_within(r.geoms[k], limit, r.node[on], r.extra[on]) if r.geoms[k] and on.any() else np.zeros(0))
        near = r.dist[k][reached[k]]
        rows.append([c, len(r.geoms[k]), reached[k].mean() * 100, float(np.median(near)) / (p.speed_kmh * 1000 / 60) if len(near) else None,
                     float(counts.sum() / len(start.xy)) if len(start.xy) else None])
        if start.people is not None and start.people.sum() > 0:
            near = float(start.people[reached[k]].sum())
            rows[-1] += [near / float(start.people.sum()) * 100, round(float(start.people.sum()) - near)]
    score = reached.sum(axis=0)
    env.metric("access_all_share", (score == len(mapped)).mean() * 100, "pct", n=len(mapped))
    env.metric("access_mean_categories", float(score.mean()), "count_of", n=len(mapped))
    env.metric("access_none_share", (score == 0).mean() * 100, "pct")
    env.metric("buildings_total" if start.from_buildings else "cells_total", len(start.xy), "count", "observed")
    if start.people is not None and (everyone := float(start.people.sum())) > 0:
        env.metric("people_total", round(everyone), "count", "estimated")
        env.metric("people_access_all_share", float(start.people[score == len(mapped)].sum()) / everyone * 100, "pct", "estimated", n=len(mapped))
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.metric("threshold_distance", limit, "m", "assumption")
    env.table("access_by_category", access_columns(rows), rows)
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.limit("facility_no_capacity")
    env.limit("extent_edge")
    idx = grid.index(start.xy)
    ok = idx >= 0
    total = np.bincount(idx[ok], minlength=len(grid.cells))
    summed = np.bincount(idx[ok], weights=score[ok].astype(float), minlength=len(grid.cells))
    far = np.array([np.bincount(idx[ok], weights=(~reached[k])[ok].astype(float), minlength=len(grid.cells)) for k in range(len(mapped))]).T
    # far: the share of buildings that do not reach each kind of service, in the order of `kinds`
    env.geo = collection([feature(env.lonlat(c), value=round(s / t, 2), n=int(t), far=[round(x / t * 100) for x in f]) for c, t, s, f in zip(grid.cells, total, summed, far) if t], "value", "count",
                         unit="count_of", title="access_mean_categories", max=len(mapped), cell_m=grid.edge_m, kinds=mapped)


class CatchmentParams(Params):
    point: Position
    minutes: list[Minutes] = Field(default=[5, 10, 15], min_length=1, max_length=4)
    speed_kmh: Speed = 4.8


def _to_metric(env: Env, lonlat: list[float]) -> tuple[float, float]:
    p = crs.transform(shapely.Point(lonlat), 4326, env.ws.metric_srid)
    return p.x, p.y


def catchment(env: Env, p: CatchmentParams) -> None:
    net = env.network
    x, y = _to_metric(env, p.point)
    node, extra = net.attach(np.array([[x, y]]))
    if node[0] < 0:
        raise AtlasError("point_off_network", "There is no street or path within 100 m of this point", 422)
    steps = sorted(set(p.minutes))
    top = _limit_m(steps[-1], p.speed_kmh)
    dist = core.network.dijkstra(net.graph, directed=False, indices=int(node[0]), limit=top) + extra[0]
    env.load("eff_fac", list(core.FACILITY_CATEGORIES), 0)
    env.load("eff_b", ["building"], 0)
    b = np.array(env.q("select ST_X(p), ST_Y(p) from (select ST_PointOnSurface(geom) p, id from eff_b) s order by id").all(), dtype=float).reshape(-1, 2)
    bn, bx = net.attach(b)
    bd = np.where(bn >= 0, dist[np.maximum(bn, 0)] + bx, np.inf)
    facilities = {}
    for c in core.FACILITY_CATEGORIES:
        values = []
        for g in core.geoms_of(env, "eff_fac", c):
            nodes, d = net.entries(g)
            values.append(float((dist[nodes] + d).min()) if len(nodes) else np.inf)
        facilities[c] = np.array(values)
    rows, shapes = [], []
    for m in steps:
        limit = _limit_m(m, p.speed_kmh)
        edges = net.edges_within(dist, limit)
        # The catchment outline is the walked streets widened by 40 m: an illustration, the figures come from the network itself.
        zone = shapely.simplify(shapely.union_all(shapely.buffer(edges, 40, quad_segs=2)), 4) if len(edges) else shapely.Point(x, y).buffer(20)
        rows.append([m, limit, zone.area, int((bd <= limit).sum()), *[int((facilities[c] <= limit).sum()) for c in core.FACILITY_CATEGORIES]])
        shapes.append(feature(env.lonlat(zone), value=m))
    env.table("catchment", [("minutes", "min"), ("distance", "m"), ("area", "m2"), ("buildings", "count"), *[(c, "count") for c in core.FACILITY_CATEGORIES]], rows)
    env.metric("catchment_area", rows[-1][2], "m2", minutes=steps[-1])
    env.metric("buildings_within", rows[-1][3], "count", minutes=steps[-1])
    env.metric("facilities_within", sum(rows[-1][4:]), "count", minutes=steps[-1])
    circle = np.pi * _limit_m(steps[-1], p.speed_kmh) ** 2
    env.metric("directness", rows[-1][2] / circle * 100, "pct", minutes=steps[-1])
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.limit("catchment_outline")
    env.limit("extent_edge")
    env.geo = collection(shapes[::-1], "value", "steps", unit="min", title="threshold_time", steps=steps, point=p.point)


class RouteParams(Params):
    start: Position
    end: Position
    speed_kmh: Speed = 4.8


def route(env: Env, p: RouteParams) -> None:
    a, b = _to_metric(env, p.start), _to_metric(env, p.end)
    found = env.network.route(a, b)
    if found is None:
        raise AtlasError("no_route", "These points are not connected by streets and paths on the map", 422)
    length, line = found
    straight = float(np.hypot(a[0] - b[0], a[1] - b[1]))
    env.metric("network_distance", length, "m")
    env.metric("straight_distance", straight, "m")
    env.metric("detour_factor", length / straight if straight > 1 else None, "ratio")
    env.metric("walking_time", length / (p.speed_kmh * 1000 / 60), "min")
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.limit("not_navigation")
    env.geo = collection([feature(env.lonlat(shapely.LineString(line)), value=1)], "value", "route", unit="m", title="network_distance", ends=[p.start, p.end])


def network_check(env: Env, p: Params) -> None:
    net = env.network
    env.metric("network_length", net.length_m, "m")
    env.metric("network_lines", net.lines, "count", "observed")
    env.metric("network_nodes", len(net.xy), "count")
    env.metric("network_components", net.components, "count")
    env.metric("network_connected_share", net.connected_share * 100, "pct")
    env.metric("network_skipped", net.skipped, "count")
    mask = np.ones(len(net.xy), dtype=bool)
    mask[net.main] = False
    g = net.graph.tocoo()
    keep = (g.row < g.col) & mask[g.row]
    lines = shapely.linestrings(np.stack([net.xy[g.row[keep]], net.xy[g.col[keep]]], axis=1)) if keep.any() else []
    merged = shapely.get_parts(shapely.line_merge(shapely.multilinestrings(lines))) if len(lines) else []
    env.geo = collection([feature(env.lonlat(m), value=1) for m in list(merged)[:3000]], "value", "route", unit="m", title="disconnected_paths")
