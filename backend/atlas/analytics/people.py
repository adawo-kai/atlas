"""How many people live in a building: an estimate made from a population grid.

A grid says how many people live in a cell of about 100 m. They are spread over the dwellings of that cell in proportion to floor area, so the sum of a cell stays what it was.
"""
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace

import numpy as np
import shapely
from sqlalchemy import text

from ..geo.effective import fingerprint, materialize

HOMES = {"house", "apartments", "residential", "detached", "semidetached_house", "terrace", "dormitory", "bungalow", "ger", "hut", "cabin", "farm"}
UNKNOWN = {"", "yes"}  # nobody has written what the building is; most of them are dwellings
NEAR_M = 300  # people of a cell without a dwelling live in the nearest one within this distance
LARGE_M2, LEAST_KNOWN = 400, 20


@dataclass
class Residents:
    ids: np.ndarray  # buildings, sorted
    people: np.ndarray
    total: float  # in the grid
    unplaced: float  # no dwelling is mapped near them
    used: dict


def _number(value) -> float:
    try:
        n = float(str(value).replace(",", "."))
    except ValueError:
        return 0.0
    return n if 0 < n < 1e6 else 0.0


def storeys(kind: np.ndarray, size: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Storeys of every building; where they are not mapped, the median of the mapped ones of the same kind and size, or one when too few are mapped."""
    out = np.where(known > 0, known, 1.0)
    for k in np.unique(kind):
        for large in (False, True):
            here = (kind == k) & ((size >= LARGE_M2) == large)
            told = here & (known > 0)
            if told.sum() >= LEAST_KNOWN:
                out[here & (known <= 0)] = np.median(known[told])
    return out


def spread(cells: np.ndarray, count: np.ndarray, at: np.ndarray, weight: np.ndarray) -> tuple[np.ndarray, float]:
    """People of every dwelling, and those who found none."""
    out = np.zeros(len(at))
    if not len(at):
        return out, float(count.sum())
    points = shapely.points(at)
    b, c = shapely.STRtree(cells).query(points, predicate="intersects")
    b, first = np.unique(b, return_index=True)  # a point on the border of two cells belongs to one of them
    c = c[first]
    total = np.bincount(c, weights=weight[b], minlength=len(cells))
    out[b] = count[c] * weight[b] / total[c]
    empty = np.flatnonzero((total == 0) & (count > 0))
    if len(empty):
        i, home = shapely.STRtree(points).query_nearest(shapely.centroid(cells[empty]), max_distance=NEAR_M, all_matches=False)
        np.add.at(out, home, count[empty[i]])
    return out, float(count.sum() - out.sum())


_cache: OrderedDict = OrderedDict()
_lock = threading.Lock()


def residents(db, state) -> Residents | None:
    """For the whole workspace; None when it has no population grid. Kept like the network of streets: never for an unsaved scenario that changes buildings."""
    if not db.scalar(text("select exists (select 1 from features where version_id = any(cast(:v as uuid[])) and category = 'population')"), {"v": list(state.versions.values())}):
        return None
    versions, scenario = fingerprint(db, state, ("building", "population"))
    key = (state.ws.id, versions, scenario)
    keep = scenario is None or state.scenario_version.saved_at is not None
    with _lock:
        if keep and (found := _cache.get(key)):
            _cache.move_to_end(key)
            state.add_used(found.used)
            return found
    own = replace(state, scenario_version=state.scenario_version if scenario else None, used={})
    materialize(db, own, "eff_pop", ["population"])
    grid = [(g, _number(n)) for g, n in db.execute(text("select ST_AsBinary(geom), coalesce(props->>'people', props->>'population') from eff_pop order by id"))]
    used = dict(own.used)
    materialize(db, own, "eff_home", ["building"])
    rows = db.execute(text("""select id::text, lower(coalesce(kind, '')), ST_Area(geom), substring(props->>'building:levels' from '^[0-9]{1,3}'), ST_X(p), ST_Y(p)
        from (select *, ST_PointOnSurface(geom) p from eff_home where ST_Dimension(geom) = 2) b order by id::text""")).all()
    kind = np.array([r[1] for r in rows], dtype=object)
    lives = np.array([k in HOMES or k in UNKNOWN for k in kind], dtype=bool)
    size, known = np.array([r[2] for r in rows], dtype=float), np.array([float(r[3] or 0) for r in rows])
    at = np.array([r[4:6] for r in rows], dtype=float).reshape(-1, 2)
    people = np.zeros(len(rows))
    cells, count = shapely.from_wkb([g for g, _ in grid]), np.array([n for _, n in grid])
    people[lives], unplaced = spread(cells, count, at[lives], (size * storeys(kind.astype(str), size, known))[lives] if len(rows) else np.zeros(0))
    out = Residents(np.array([r[0] for r in rows], dtype="U36"), people, float(count.sum()), max(0.0, unplaced), used)
    if keep:
        with _lock:
            _cache[key] = out
            while len(_cache) > 6:
                _cache.popitem(last=False)
    return out


def of(found: Residents, ids: np.ndarray) -> np.ndarray:
    """People of the buildings with these ids."""
    if not len(found.ids) or not len(ids):
        return np.zeros(len(ids))
    i = np.minimum(np.searchsorted(found.ids, ids), len(found.ids) - 1)
    return np.where(found.ids[i] == ids, found.people[i], 0.0)
