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
from dataclasses import dataclass

import numpy as np
import shapely
from scipy.sparse import coo_matrix, csr_matrix, vstack
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from sqlalchemy import text
from sqlalchemy.orm import Session

from .effective import State, materialize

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

    def _with_sources(self, groups: list[tuple[np.ndarray, np.ndarray]]) -> csr_matrix:
        """The graph plus one extra node per group, connected one way to its entry nodes. Zero weights would mean 'no edge'."""
        n, k = len(self.xy), len(groups)
        rows = np.concatenate([np.full(len(g[0]), i) for i, g in enumerate(groups)]) if k else np.zeros(0)
        cols = np.concatenate([g[0] for g in groups]) if k else np.zeros(0)
        data = np.maximum(np.concatenate([g[1] for g in groups]), 0.01) if k else np.zeros(0)
        extra = csr_matrix((data, (rows.astype(int), cols.astype(int))), shape=(k, n + k))
        base = self.graph.copy()
        base.resize((n, n + k))
        return vstack([base, extra], format="csr")

    def nearest(self, geoms: list, limit_m: float) -> np.ndarray:
        """Network distance from every node to the nearest of the geometries (inf beyond the limit)."""
        parts = [self.entries(g) for g in geoms]
        parts = [p for p in parts if len(p[0])]
        if not parts:
            return np.full(len(self.xy), np.inf)
        nodes = np.concatenate([p[0] for p in parts])
        dist = np.concatenate([p[1] for p in parts])
        order = np.argsort(dist, kind="stable")  # keep the shortest entry per node, duplicates would be summed
        nodes, first = np.unique(nodes[order], return_index=True)
        g = self._with_sources([(nodes, dist[order][first])])
        return dijkstra(g, directed=True, indices=len(self.xy), limit=limit_m)[: len(self.xy)]

    def count_within(self, geoms: list, limit_m: float, at: np.ndarray, extra: np.ndarray, chunk: int = 24) -> np.ndarray:
        """How many of the geometries are within the limit of each origin (node + attachment distance)."""
        out = np.zeros(len(at), dtype=int)
        for start in range(0, len(geoms), chunk):
            groups = []
            for geom in geoms[start:start + chunk]:
                nodes, d = self.entries(geom)
                order = np.argsort(d, kind="stable")
                nodes, first = np.unique(nodes[order], return_index=True)
                groups.append((nodes, d[order][first]))
            n = len(self.xy)
            dist = dijkstra(self._with_sources(groups), directed=True, indices=np.arange(n, n + len(groups)), limit=limit_m)
            out += (dist[:, at] + extra <= limit_m).sum(axis=0)
        return out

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


def _densify(line: np.ndarray) -> np.ndarray:
    seg = np.hypot(*np.diff(line, axis=0).T)
    pieces = [line[:1]]
    for i, length in enumerate(seg):
        k = max(1, int(np.ceil(length / STEP_M)))
        t = np.arange(1, k + 1)[:, None] / k
        pieces.append(line[i] + (line[i + 1] - line[i]) * t)
    return np.concatenate(pieces)


def build(lines: list[np.ndarray], hypothetical: list[np.ndarray] = (), skipped: int = 0) -> Network:
    index: dict[tuple[int, int], int] = {}
    xy: list[tuple[float, float]] = []
    a, b, w = [], [], []

    def add(line) -> list[int]:
        pts = _densify(line)
        ids = []
        for x, y in pts.tolist():
            key = (round(x * 100), round(y * 100))
            if key not in index:
                index[key] = len(xy)
                xy.append((x, y))
            ids.append(index[key])
        steps = np.hypot(*np.diff(pts, axis=0).T)
        for i, d in enumerate(steps.tolist()):
            if ids[i] != ids[i + 1]:
                a.append(ids[i])
                b.append(ids[i + 1])
                w.append(max(d, 0.001))
        return ids

    for line in lines:
        add(line)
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
    """Network of the whole workspace. Cached by data versions; a draft scenario may still change, so it is never cached."""
    draft = state.scenario_version is not None and state.scenario_version.saved_at is None
    key = (state.ws.id, *state.key)
    table_rows = materialize(db, state, "eff_net", ["road", "path"])
    if not draft:
        with _lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
    real, drawn, skipped = [], [], 0
    if table_rows:
        for kind, props, hypothetical, wkb in db.execute(text("select kind, props, hypothetical, ST_AsBinary(geom) from eff_net where ST_Dimension(geom) = 1 order by id")):
            if not is_walkable(kind, props or {}):
                skipped += 1
                continue
            for part in shapely.get_parts(shapely.from_wkb(wkb)):
                (drawn if hypothetical else real).append(shapely.get_coordinates(part))
    net = build(real, drawn, skipped)
    if not draft:
        with _lock:
            _cache[key] = net
            while len(_cache) > 6:
                _cache.popitem(last=False)
    return net
