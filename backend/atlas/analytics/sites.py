"""Where a new park, school or clinic would bring the most people within a walk."""
from typing import Literal

import numpy as np
import shapely
from pydantic import Field
from sqlalchemy import text

from ..geo.network import cKDTree
from .core import Env, Minutes, Params, Position, Speed, collection, feature, geojson
from .districts import _districts
from .mobility import _limit_m, _to_metric, reach

NEEDS_M2 = {"park": 5000, "general_school": 8000, "kindergarten": 3500, "clinic": 1500, "family_doctor": 1000, "school": 6000, "healthcare": 1500}  # the last two are asked for by older results
CELL_M, BATCH, MOST_CHECKED = 120, 24, 2400
KEEP_FREE = {"building": 6, "road": 7, "path": 0, "water": 5, "park": 0, "school": 0, "healthcare": 0, "public_facility": 0, "public_space": 0}  # metres kept around them
TAKEN_LAND = ("cemetery", "military", "railway", "industrial", "construction", "garages", "depot", "education", "religious", "retail", "commercial")
# Objects of no category of their own that take land: markets, prisons, car parks, railway lines. See "taken" in scripts/osm_city/extra.py.
TAKEN_OBJECTS = ("railway", "marketplace", "prison", "parking", "fuel", "bus_station", "substation", "grave_yard")
# Between small houses lie their gardens, which a map does not show, so more is kept free around them than around a large building.
SMALL_HOUSE_M2, GARDEN_M, RAILWAY_M = 300, 24, 20

FREE = """select ST_AsBinary(coalesce(ST_Difference(c.g, o.g), c.g)) from (select i, ST_GeomFromWKB(w, :srid) g from unnest(cast(:cells as bytea[])) with ordinality u(w, i)) c
        left join lateral (select ST_Union(ST_Buffer(ST_Intersection(e.geom, ST_Expand(c.g, 25)), e.margin + 0.1, 'quad_segs=1')) g
                             from eff_taken e where ST_Intersects(e.geom, ST_Expand(c.g, 25)) and ST_DWithin(e.geom, c.g, e.margin + 0.1)) o on true order by c.i"""


class SitesParams(Params):
    category: Literal["park", "general_school", "kindergarten", "clinic", "family_doctor", "school", "healthcare"] = "park"
    minutes: Minutes = 10
    speed_kmh: Speed = 4.8
    places: int = Field(5, ge=1, le=10, description="How many places to find")
    avoid: list[Position] = Field(default=[], max_length=60, description="Points of places that somebody has looked at and turned down: nothing is proposed within 120 m of them")
    among: list[Position] = Field(default=[], max_length=60, description="Points of the only places to compare, for example a list of plots the city owns; empty means the whole area")


def _free(env: Env, cells: np.ndarray, least: float) -> np.ndarray:
    """The largest piece of every cell that nothing mapped stands on; None where it is too small or too narrow."""
    if not len(cells):
        return np.array([], dtype=object)
    rows = env.db.execute(text(FREE), {"cells": [shapely.to_wkb(c) for c in cells], "srid": env.ws.metric_srid}).scalars().all()
    out = np.empty(len(cells), dtype=object)
    for i, wkb in enumerate(rows):
        pieces = shapely.get_parts(shapely.buffer(shapely.buffer(shapely.from_wkb(wkb), -12), 12, join_style="mitre"))
        pieces = [p for p in pieces if p.geom_type == "Polygon" and p.area >= least]
        out[i] = shapely.simplify(max(pieces, key=lambda p: p.area), 2) if pieces else None
    return out



def site_search(env: Env, p: SitesParams) -> None:
    limit, least = _limit_m(p.minutes, p.speed_kmh), NEEDS_M2[p.category]
    r = reach(env, [p.category], limit, 100)
    people = r.start.people
    weight = people if people is not None else np.ones(len(r.start.xy))
    noun = "people" if people is not None else "buildings" if r.start.from_buildings else "cells"
    far = ~np.isfinite(r.dist[0])
    everyone = float(weight.sum())
    env.metric(f"{noun}_total", round(everyone), "count", "estimated" if people is not None else "observed")
    env.metric("sites_share_before", (1 - float(weight[far].sum()) / everyone) * 100 if everyone else None, "pct", category=p.category)
    env.metric("threshold_time", p.minutes, "min", "assumption")
    env.metric("sites_least_area", least, "m2", "assumption")
    env.assume("walking_speed", kmh=p.speed_kmh)
    env.assume("site_rule", ha=least / 10_000)
    if p.among:
        env.assume("sites_among", n=len(p.among))
    if p.avoid:
        env.assume("sites_avoided", n=len(p.avoid))
    for code in ("sites_ownership", "facility_no_capacity", "extent_edge"):
        env.limit(code)

    env.load("eff_taken", [*KEEP_FREE, "landuse", "custom"], CELL_M)
    env.db.execute(text("delete from eff_taken where category = 'landuse' and not coalesce(kind, '') = any(:land) or category = 'custom' and not coalesce(kind, '') = any(:objects)"),
                   {"land": list(TAKEN_LAND), "objects": list(TAKEN_OBJECTS)})
    margin = " ".join(f"when '{k}' then {m}" for k, m in KEEP_FREE.items())
    env.db.execute(text("alter table eff_taken add column margin real not null default 0"))
    env.db.execute(text(f"""update eff_taken set margin = case when category = 'building' and ST_Area(geom) < {SMALL_HOUSE_M2} then {GARDEN_M} when kind = 'railway' then {RAILWAY_M}
                            else case category {margin} else 0 end end"""))
    env.db.execute(text("analyze eff_taken"))

    # A place helps nobody farther than the limit in a straight line, so that sum is the most it can bring. Places are measured from the most promising
    # on, and the search for the next one ends when no unmeasured place can beat the best measured one: the result is that of measuring them all.
    need = np.flatnonzero(far & (weight > 0))
    chosen, places, asked = [], [], []
    if len(need):
        xy, w = r.start.xy[need], weight[need].copy()
        base = np.floor(xy / CELL_M).astype(int)
        span = int(np.ceil(limit / CELL_M / 2))
        near = np.unique(np.concatenate([np.unique(base, axis=0) + [i, j] for i in range(-span, span + 1, 1) for j in range(-span, span + 1, 1)]), axis=0)
        near = near[shapely.contains_xy(env.area.metric, (near + 0.5) * CELL_M)]
        if p.among:
            asked = np.unique(np.floor([_to_metric(env, point) for point in p.among] / np.float64(CELL_M)).astype(int), axis=0)
            near = near[(near[:, None] == asked[None]).all(axis=2).any(axis=1)]
        for point in p.avoid:
            near = near[np.hypot(*((near + 0.5) * CELL_M - np.array(_to_metric(env, point))).T) > CELL_M]
        centre = (near + 0.5) * CELL_M
        members = cKDTree(xy).query_ball_point(centre, limit + CELL_M)
        served: dict[int, np.ndarray] = {}
        ground: dict[int, object] = {}
        checked = 0
        for _ in range(p.places):
            most = np.array([w[m].sum() for m in members])
            gain = {i: float(w[s].sum()) for i, s in served.items()}
            best = max(gain, key=gain.get, default=None)
            for start in range(0, len(centre), BATCH):
                if start == 0:
                    order = [i for i in np.argsort(-most, kind="stable") if i not in served]
                batch = order[start:start + BATCH]
                if not batch or most[batch[0]] <= max(gain.get(best, 0), 0) or checked >= MOST_CHECKED:
                    break
                checked += len(batch)
                x, y = near[batch].T * CELL_M
                pieces = _free(env, shapely.box(x, y, x + CELL_M, y + CELL_M), least)
                good = [(i, g) for i, g in zip(batch, pieces) if g is not None]
                for i in batch:
                    served[i] = np.zeros(0, dtype=int)
                on = np.flatnonzero(r.node[need] >= 0)
                for (i, g), hit in zip(good, r.net.reached([g for _, g in good], limit, r.node[need][on], r.extra[need][on])):
                    served[i], ground[i] = on[hit], g
                    gain[i] = float(w[served[i]].sum())
                best = max(gain, key=gain.get, default=None)
            if best is None or gain[best] <= 0:
                break
            chosen.append((best, gain[best], served[best].copy()))
            w[served[best]] = 0
        if checked >= MOST_CHECKED:
            env.limit("sites_search_cut", n=MOST_CHECKED)
        districts = _districts(env)
        for k, (i, gain_, _) in enumerate(chosen, 1):
            site = ground[i]
            c = shapely.point_on_surface(site)
            at = env.lonlat(c)
            place = next((n for n, s in districts if s.contains(c)), None)
            places.append([k, place, round(gain_), site.area, round(at.y, 5), round(at.x, 5)])
    if p.among and len(chosen) < min(p.places, len(asked) or len(p.among)):
        env.limit("sites_among_left", n=(len(asked) or len(p.among)) - len(chosen))
    brought = sum(g for _, g, _ in chosen)
    env.metric("sites_found", len(chosen), "count")
    env.metric(f"sites_{noun}_gain", round(brought), "count")
    env.metric("sites_share_after", (1 - (float(weight[far].sum()) - brought) / everyone) * 100 if everyone else None, "pct", category=p.category)
    env.table("sites", [("zone", "count"), ("place", "text"), (f"gain_{noun}", "count"), ("free_area", "m2"), ("lat", "degree"), ("lon", "degree")], places)
    shapes = []
    for k, (i, gain_, who) in enumerate(chosen, 1):
        helped = shapely.concave_hull(shapely.multipoints(r.start.xy[need][who]), ratio=0.3).buffer(35, quad_segs=2)
        shapes.append(feature(env.lonlat(shapely.simplify(shapely.union(helped, ground[i]), 3)), value=round(gain_), name=str(k)))
    env.geo = collection(shapes, "value", "count", unit="count", title=f"sites_{noun}_gain", category=p.category, sites=[geojson(env.lonlat(ground[i])) for i, _, _ in chosen])

