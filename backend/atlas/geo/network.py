"""Pedestrian network: graph building, connectivity and shortest paths.

Model (documented for users in texts.py, method "network"):
* Streets and paths are cut at every vertex and then every 10 m. Lines are joined where they share a vertex (1 cm tolerance),
  which is how OpenStreetMap stores junctions; lines that only cross on the map (bridges) are not joined.
* Motorways, ways under construction and ways closed to pedestrians are left out.
* A hypothetical connection drawn in a scenario is joined to the network at its ends (up to 30 m) and at its other vertices (up to 6 m).
* Origins and facilities are attached to the nearest node within 100 m; the attachment distance is part of the trip.
"""
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace

import numpy as np
import shapely
from scipy.sparse import coo_matrix, csr_matrix, vstack
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from sqlalchemy import text
from sqlalchemy.orm import Session

from .effective import State, fingerprint, materialize

STEP_M, ATTACH_M, JOIN_END_M, JOIN_MID_M, POLYGON_ENTRY_M = 10.0, 100.0, 30.0, 6.0, 25.0
NOT_WALKABLE = {"motorway", "motorway_link", "construction", "proposed", "raceway", "busway", "bus_guideway", "razed", "abandoned"}


def is_walkable(kind: str | None, props: dict) -> bool:
    foot, access = str(props.get("foot", "")).lower(), str(props.get("access", "")).lower()
    if (kind or "").lower() in NOT_WALKABLE or foot in ("no", "private"):
        return False
    return access not in ("no", "private") or foot in ("yes", "designated", "permissive")


@dataclass
class Network:
    xy: np.ndarray  # node coordinates, metres
    graph: csr_matrix  # symmetric, metres
    main: np.ndarray  # nodes of components that hold at least 5 % of the network
    tree: cKDTree  # over main nodes
    length_m: float
    connected_share: float  # length in the largest component / total length
    components: int
    lines: int
    skipped: int  # lines left out as not walkable
    unjoined: int  # ends of hypothetical paths that found no network within 30 m

    def attach(self, points: np.ndarray, limit: float = ATTACH_M) -> tuple[np.ndarray, np.ndarray]:
        """Nearest node and distance per point; node -1 when there is none within the limit."""
        if not len(self.main) or not len(points):
            return np.full(len(points), -1), np.full(len(points), np.inf)
        d, i = self.tree.query(points, distance_upper_bound=limit)
        ok = np.isfinite(d)
        return np.where(ok, self.main[np.where(ok, i, 0)], -1), d

    def entries(self, geom) -> tuple[np.ndarray, np.ndarray]:
        """Nodes where a facility can be entered, with the distance to it."""
        if geom.geom_type in ("Point", "MultiPoint") or not len(self.main):
            nodes, d = self.attach(shapely.get_coordinates(geom))
            return nodes[nodes >= 0], d[nodes >= 0]
        west, south, east, north = geom.bounds
        r = POLYGON_ENTRY_M
        cx, cy = (west + east) / 2, (south + north) / 2
        near = np.asarray(self.tree.query_ball_point((cx, cy), np.hypot(east - west, north - south) / 2 + r), dtype=int)
        if len(near):
            d = shapely.distance(shapely.points(self.xy[self.main[near]]), geom)
            if (d <= r).any():
                return self.main[near[d <= r]], d[d <= r]
        nodes, d = self.attach(shapely.get_coordinates(shapely.point_on_surface(geom)))
        return nodes[nodes >= 0], d[nodes >= 0]

    @staticmethod
    def _with_sources(graph: csr_matrix, groups: list[tuple[np.ndarray, np.ndarray]]) -> csr_matrix:
        """The graph plus one extra node per group, connected one way to its entry nodes. Zero weights would mean 'no edge'."""
        n, k = graph.shape[0], len(groups)
        rows = np.repeat(np.arange(k), [len(g[0]) for g in groups])
        cols = np.concatenate([g[0] for g in groups])
        data = np.maximum(np.concatenate([g[1] for g in groups]), 0.01)
        extra = csr_matrix((data, (rows, cols)), shape=(k, n + k))
        base = graph.copy()
        base.resize((n, n + k))
        return vstack([base, extra], format="csr")

    @staticmethod
    def _shortest_entries(nodes: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        order = np.argsort(d, kind="stable")  # keep the shortest entry per node, duplicates would be summed
        nodes, first = np.unique(nodes[order], return_index=True)
        return nodes, d[order][first]

    def nearest(self, geoms: list, limit_m: float) -> np.ndarray:
        """Network distance from every node to the nearest of the geometries (inf beyond the limit)."""
        parts = [self.entries(g) for g in geoms]
        parts = [p for p in parts if len(p[0])]
        if not parts:
            return np.full(len(self.xy), np.inf)
        g = self._with_sources(self.graph, [self._shortest_entries(*(np.concatenate(x) for x in zip(*parts)))])
        return dijkstra(g, directed=True, indices=len(self.xy), limit=limit_m)[: len(self.xy)]

    def count_within(self, geoms: list, limit_m: float, at: np.ndarray, extra: np.ndarray, chunk: int = 24) -> np.ndarray:
        """How many of the geometries are within the limit of each origin (node + attachment distance).

        Neighbouring facilities are taken together, and only with the streets no farther than the limit in a straight line:
        a walk of that length cannot leave them, and in a large city they are a small part of all streets."""
        out = np.zeros(len(at), dtype=int)
        for _, here, within in self._around(geoms, limit_m, at, extra, chunk):
            out[here] += within.sum(axis=0)
        return out

    def reached(self, geoms: list, limit_m: float, at: np.ndarray, extra: np.ndarray, chunk: int = 24) -> list[np.ndarray]:
        """The origins within the limit of every geometry."""
        out = [np.zeros(0, dtype=int) for _ in geoms]
        for numbers, here, within in self._around(geoms, limit_m, at, extra, chunk):
            for i, row in zip(numbers, within):
                out[i] = here[row]
        return out

    def _around(self, geoms: list, limit_m: float, at: np.ndarray, extra: np.ndarray, chunk: int):
        entries = [self.entries(g) for g in geoms]
        number = [i for i, g in enumerate(entries) if len(g[0])]
        groups = [self._shortest_entries(*entries[i]) for i in number]
        corner = np.array([self.xy[nodes].min(axis=0) for nodes, _ in groups]).reshape(-1, 2)
        order = np.lexsort(np.floor(corner / (3 * limit_m)).T)
        local = np.empty(len(self.xy), dtype=int)
        for start in range(0, len(groups), chunk):
            part = [groups[i] for i in order[start:start + chunk]]
            around = self.xy[np.concatenate([nodes for nodes, _ in part])]
            near = np.flatnonzero(((self.xy >= around.min(axis=0) - limit_m) & (self.xy <= around.max(axis=0) + limit_m)).all(axis=1))
            local.fill(-1)
            local[near] = np.arange(len(near))
            here = np.flatnonzero(local[at] >= 0)
            g = self._with_sources(self.graph[near][:, near], [(local[nodes], d) for nodes, d in part])
            dist = dijkstra(g, directed=True, indices=np.arange(len(near), len(near) + len(part)), limit=limit_m)
            yield [number[i] for i in order[start:start + chunk]], here, dist[:, local[at[here]]] + extra[here] <= limit_m

    def route(self, a: tuple[float, float], b: tuple[float, float]):
        """Shortest path between two points: (length in metres, coordinates), or None when not connected."""
        nodes, extra = self.attach(np.array([a, b]))
        if (nodes < 0).any():
            return None
        dist, prev = dijkstra(self.graph, directed=False, indices=nodes[0], return_predecessors=True)
        if not np.isfinite(dist[nodes[1]]):
            return None
        path = [nodes[1]]
        while path[-1] != nodes[0]:
            path.append(prev[path[-1]])
        return float(dist[nodes[1]] + extra.sum()), [a, *map(tuple, self.xy[path[::-1]]), b]

    def edges_within(self, dist: np.ndarray, limit: float) -> list:
        """Pieces of the network whose both ends are within the limit, as short segments."""
        g = self.graph.tocoo()
        keep = (g.row < g.col) & (dist[g.row] <= limit) & (dist[g.col] <= limit)
        return shapely.linestrings(np.stack([self.xy[g.row[keep]], self.xy[g.col[keep]]], axis=1))


def _densify(lines: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Points at every vertex and every 10 m between them, for all lines at once, and the number of the line of every point."""
    xy = np.concatenate(lines)
    line = np.repeat(np.arange(len(lines)), [len(x) for x in lines])
    starts = np.r_[True, np.diff(line) != 0]
    before = np.where(starts[:, None], xy, np.roll(xy, 1, axis=0))
    step = xy - before
    k = np.maximum(1, np.ceil(np.hypot(*step.T) / STEP_M).astype(int))
    t = (np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k) + 1) / np.repeat(k, k)
    return np.repeat(before, k, axis=0) + np.repeat(step, k, axis=0) * t[:, None], np.repeat(line, k)


def _edges(points: np.ndarray, line: np.ndarray, ids: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    joined = (line[1:] == line[:-1]) & (ids[1:] != ids[:-1])
    return ids[:-1][joined], ids[1:][joined], np.maximum(np.hypot(*np.diff(points, axis=0).T)[joined], 0.001)


def build(lines: list[np.ndarray], hypothetical: list[np.ndarray] = (), skipped: int = 0) -> Network:
    xy, a, b, w = [], [], [], []
    index: dict[tuple[int, int], int] = {}
    if lines:
        points, line = _densify(lines)
        keys = np.rint(points * 100).astype(np.int64)
        flat = keys - keys.min(axis=0)
        _, first, ids = np.unique(flat[:, 0] * (flat[:, 1].max() + 1) + flat[:, 1], return_index=True, return_inverse=True)
        # Nodes are numbered in the order in which the lines pass them.
        order = np.argsort(first)
        number = np.empty_like(order)
        number[order] = np.arange(len(order))
        first = first[order]
        xy = points[first].tolist()
        a, b, w = (x.tolist() for x in _edges(points, line, number[ids]))
        if len(hypothetical):
            index = {tuple(k): i for i, k in enumerate(keys[first].tolist())}

    def add(line) -> list[int]:
        pts, _ = _densify([line])
        ids = []
        for x, y in pts.tolist():
            key = (round(x * 100), round(y * 100))
            if key not in index:
                index[key] = len(xy)
                xy.append((x, y))
            ids.append(index[key])
        for total, more in zip((a, b, w), _edges(pts, np.zeros(len(pts)), np.array(ids))):
            total.extend(more.tolist())
        return ids

    unjoined = 0
    existing = len(xy)
    tree = cKDTree(np.array(xy)) if existing else None
    for line in hypothetical:
        ids = add(line)
        vertices = {index[(round(x * 100), round(y * 100))] for x, y in line.tolist()}
        for v in vertices:
            end = v in (ids[0], ids[-1])
            if v < existing:
                continue  # drawn exactly on a node
            d, i = tree.query(xy[v], distance_upper_bound=JOIN_END_M if end else JOIN_MID_M) if tree else (np.inf, 0)
            if np.isfinite(d):
                a.append(v)
                b.append(int(i))
                w.append(max(float(d), 0.001))
            elif end:
                unjoined += 1

    n = len(xy)
    if n == 0:
        empty = np.zeros(0, dtype=int)
        return Network(np.zeros((0, 2)), csr_matrix((0, 0)), empty, None, 0, 0, 0, 0, skipped, unjoined)
    a, b, w = np.array(a, dtype=int), np.array(b, dtype=int), np.array(w)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    order = np.lexsort((w, hi, lo))
    lo, hi, w = lo[order], hi[order], w[order]
    first = np.r_[True, (np.diff(lo) != 0) | (np.diff(hi) != 0)] if len(lo) else np.zeros(0, dtype=bool)
    lo, hi, w = lo[first], hi[first], w[first]
    graph = coo_matrix((np.r_[w, w], (np.r_[lo, hi], np.r_[hi, lo])), shape=(n, n)).tocsr()
    count, label = connected_components(graph, directed=False)
    length = np.bincount(label[lo], weights=w, minlength=count)
    main = np.flatnonzero(length[label] >= 0.05 * length.sum())
    coords = np.array(xy)
    return Network(coords, graph, main, cKDTree(coords[main]), float(length.sum()), float(length.max() / length.sum()), int(count),
                   len(lines) + len(hypothetical), skipped, unjoined)


_cache: OrderedDict = OrderedDict()
_lock = threading.Lock()


def load(db: Session, state: State) -> Network:
    """Network of the whole workspace. Cached by data versions; a draft that changes streets may still change, so it is never cached."""
    versions, scenario = fingerprint(db, state, ("road", "path"))
    draft = scenario is not None and state.scenario_version.saved_at is None
    key = (state.ws.id, versions, scenario)
    # Without the scenario when it does not touch the streets: a street added to the draft at this very moment must not get into the shared network.
    table_rows = materialize(db, state if scenario else replace(state, scenario_version=None), "eff_net", ["road", "path"])
    if not draft:
        with _lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
    real, drawn, skipped = [], [], 0
    if table_rows:
        rows = db.execute(text("select kind, props, hypothetical, ST_AsBinary(geom) wkb from eff_net where ST_Dimension(geom) = 1 order by id")).all()
        walkable = [r for r in rows if is_walkable(r.kind, r.props or {})]
        skipped = len(rows) - len(walkable)
        for hypothetical, lines in ((False, real), (True, drawn)):
            parts = shapely.get_parts(shapely.from_wkb([r.wkb for r in walkable if r.hypothetical == hypothetical]))
            coords, owner = shapely.get_coordinates(parts, return_index=True)
            lines.extend(np.split(coords, np.flatnonzero(np.diff(owner)) + 1) if len(parts) else [])
    net = build(real, drawn, skipped)
    if not draft:
        with _lock:
            _cache[key] = net
            while len(_cache) > 6:
                _cache.popitem(last=False)
    return net
