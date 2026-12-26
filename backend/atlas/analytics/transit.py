"""How far one gets on foot and by public transport from a point. Lines come from the data or are drawn in a scenario; there is no timetable."""
import re

import numpy as np
import shapely
import shapely.ops
from pydantic import Field
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from ..errors import AtlasError
from . import core
from .core import Env, Params, Position, Speed, collection, feature
from .mobility import _to_metric

STOP_M, SPACING_M, PIECE_M, DWELL_MIN = 40, 450, 400, 0.4

SEEN = ("general_school", "clinic", "park")  # what is counted at the end of a trip


class TransitParams(Params):
    point: Position
    minutes: int = Field(30, ge=10, le=60)
    speed_kmh: Speed = 4.8
    bus_kmh: float = Field(17, ge=8, le=50, description="Average speed of the vehicle between stops, km/h")
    wait_min: float = Field(7, ge=0, le=30, description="Wait at the stop where the line has no interval of its own")


def _wait(props: dict, default: float) -> float:
    found = re.match(r"^\s*(?:(\d+):)?(\d+)(?::\d+)?\s*(?:min|мин)?", str(props.get("interval") or props.get("headway") or ""))
    minutes = int(found[1] or 0) * 60 + int(found[2]) if found else 0
    return minutes / 2 if 0 < minutes <= 240 else default


def _stations(line, stops: np.ndarray) -> np.ndarray:
    """Distances along the line where one can get on and off: mapped stops beside it, or even steps where fewer than two are mapped."""
    at = np.zeros(0)
    if len(stops):
        near = stops[shapely.distance(stops, line) <= STOP_M]
        # piece by piece, because a line may pass the same stop twice: out and back along one street
        cuts = np.append(np.arange(0, line.length, PIECE_M), line.length)
        for start, end in zip(cuts, cuts[1:]):
            piece = shapely.ops.substring(line, start, end)
            at = np.append(at, start + shapely.line_locate_point(piece, near[shapely.distance(near, piece) <= STOP_M]))
        at = np.sort(at)
        at = at[np.r_[True, np.diff(at) > 60]] if len(at) else at  # the two sides of a street are one stop
    return at if len(at) >= 2 else np.linspace(0, line.length, max(2, round(line.length / SPACING_M) + 1))


def transit_reach(env: Env, p: TransitParams) -> None:
    net = env.network
    x, y = _to_metric(env, p.point)
    node, extra = net.attach(np.array([[x, y]]))
    if node[0] < 0:
        raise AtlasError("point_off_network", "There is no street or path within 100 m of this point", 422)
    n = core.materialize(env.db, env.state, "eff_line", ["transit_route"])
    if not n:
        raise AtlasError("no_routes", "There are no lines of public transport in this workspace. Import them or draw them in a scenario", 422)
    core.materialize(env.db, env.state, "eff_stop", ["transit_stop"])
    stops = np.array([shapely.from_wkb(g) for g in env.db.execute(core.text("select ST_AsBinary(ST_Centroid(geom)) from eff_stop order by id")).scalars()], dtype=object)
    per_m = 60 / (p.speed_kmh * 1000)
    base = net.graph.tocoo()
    size = len(net.xy)
    a, b, w = [base.row], [base.col], [base.data * per_m]
    lines = set()
    for key, props, wkb in env.db.execute(core.text("select id, props, ST_AsBinary(geom) from eff_line where ST_Dimension(geom) = 1 order by id")):
        merged = shapely.from_wkb(wkb)
        props = props or {}
        one_way = str(props.get("oneway")).lower() in ("yes", "true", "1")
        merged = shapely.line_merge(merged) if merged.geom_type == "MultiLineString" and not one_way else merged
        wait = _wait(props, p.wait_min)
        for line in shapely.get_parts(merged):
            if line.length < SPACING_M:
                continue
            at = _stations(line, stops)
            walk, off = net.attach(shapely.get_coordinates(shapely.line_interpolate_point(line, at)))
            own = size + np.arange(len(at))
            size += len(at)
            ok = walk >= 0
            gap = np.diff(at)  # the two sides of a street are often two stops 100 m apart: the bus stands at one of them
            ride = np.maximum(gap / (p.bus_kmh * 1000 / 60), 0.01) + DWELL_MIN * np.minimum(1, gap / SPACING_M)
            a += [walk[ok], own[ok], own[:-1]]
            b += [own[ok], walk[ok], own[1:]]
            w += [np.maximum(off[ok] * per_m + wait, 0.001), np.maximum(off[ok] * per_m, 0.001), ride]
            if not one_way:
                a, b, w = [*a, own[1:]], [*b, own[:-1]], [*w, ride]
            lines.add(f"{props.get('network')}/{props['ref']}" if props.get("ref") else str(key))  # the two directions of a line carry one number
    if not lines:
        raise AtlasError("no_routes", "There are no lines of public transport in this workspace. Import them or draw them in a scenario", 422)
    graph = coo_matrix((np.concatenate(w), (np.concatenate(a), np.concatenate(b))), shape=(size, size)).tocsr()
    first = extra[0] * per_m
    walked = dijkstra(net.graph, directed=False, indices=int(node[0]), limit=p.minutes / per_m)[: len(net.xy)] * per_m + first
    ridden = dijkstra(graph, directed=True, indices=int(node[0]), limit=p.minutes)[: len(net.xy)] + first

    env.load("eff_fac", list(SEEN))
    start = core.buildings(env)
    bn, bx = net.attach(start.xy)
    rows, shapes = [], []
    for way, dist in (("on_foot", walked), ("by_transit", ridden)):
        there = np.where(bn >= 0, dist[np.maximum(bn, 0)] + bx * per_m, np.inf) <= p.minutes
        row = [way, int(there.sum())]
        if start.people is not None:
            row.append(round(float(start.people[there].sum())))
        for c in SEEN:
            got = 0
            for g in core.geoms_of(env, "eff_fac", c):
                nodes, d = net.entries(g)
                got += bool(len(nodes) and (dist[nodes] + d * per_m).min() <= p.minutes)
            row.append(got)
        rows.append(row)
        edges = net.edges_within(dist, p.minutes)
        zone = shapely.simplify(shapely.union_all(shapely.buffer(edges, 45, quad_segs=1)), 6) if len(edges) else shapely.Point(x, y).buffer(20)
        shapes.append(feature(env.lonlat(zone), value=way))
    env.table("transit_reach", [("way", "value_name"), ("buildings", "count"), *([("people", "count")] if start.people is not None else []), *[(c, "count") for c in SEEN]], rows)
    unit = "people" if start.people is not None else "buildings"
    k = 2 if unit == "people" else 1
    env.metric(f"{unit}_on_foot", rows[0][k], "count", minutes=p.minutes)
    env.metric(f"{unit}_by_transit", rows[1][k], "count", minutes=p.minutes)
    env.metric("transit_lines", len(lines), "count", "observed")
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.assume("transit_speed", kmh=p.bus_kmh, wait=p.wait_min)
    env.limit("transit_known_lines", n=len(lines))
    env.limit("catchment_outline")
    env.limit("extent_edge")
    env.geo = collection(shapes[::-1], "value", "category", unit="value_name", title="transit_reach", point=p.point)
