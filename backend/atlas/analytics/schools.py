"""How full the schools are, where the data has both the number of pupils and the number of places."""
import math

import shapely

from ..errors import AtlasError
from .core import Env, Params, collection, feature
from .districts import _districts

STEPS = [(100, "enough"), (150, "full"), (200, "crowded"), (math.inf, "overcrowded")]  # pupils per 100 places


class LoadParams(Params):
    pass


def _number(value) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def school_load(env: Env, p: LoadParams) -> None:
    env.need("eff_school", ["general_school"])
    every = [(name, props, shapely.from_wkb(g)) for name, props, g in env.q("select name, props, ST_AsBinary(ST_PointOnSurface(geom)) from eff_school order by name, id")]
    every = [x for x in every if env.area.metric.covers(x[2])]
    known = [(name, _number(props.get("students")), _number(props.get("capacity")), at) for name, props, at in every]
    known = [x for x in known if x[1] and x[2]]
    if not known:
        raise AtlasError("no_school_numbers", "No school of this area has both the number of pupils and the number of places in its data", 422)
    lack = lambda rows: sum(max(0.0, pupils - places) for _, pupils, places, _ in rows)  # noqa: E731
    pupils, places = sum(x[1] for x in known), sum(x[2] for x in known)
    env.metric("schools_known", len(known), "count", "observed")
    env.metric("pupils", round(pupils), "count", "observed")
    env.metric("places_made", round(places), "count", "observed")
    env.metric("school_load", round(pupils / places * 100), "count")
    env.metric("schools_over", sum(x[1] > x[2] for x in known), "count")
    env.metric("places_lacking", round(lack(known)), "count")
    env.limit("school_numbers")
    if len(every) > len(known):
        env.limit("schools_unknown", n=len(every) - len(known))
    districts = _districts(env)
    where = [next((n for n, s in districts if s.covers(at)), None) for *_, at in known]
    if any(where):
        rows = []
        for name in sorted({w for w in where if w}):
            here = [x for x, w in zip(known, where) if w == name]
            rows.append([name, len(here), round(sum(x[1] for x in here)), round(sum(x[2] for x in here)), round(sum(x[1] for x in here) / sum(x[2] for x in here) * 100), round(lack(here))])
        env.table("load_by_district", [("name", "text"), ("schools", "count"), ("pupils", "count"), ("places_made", "count"), ("load", "count"), ("places_lacking", "count")], sorted(rows, key=lambda r: -r[5]))
    order = sorted(range(len(known)), key=lambda i: -known[i][1] / known[i][2])
    env.table("fullest_schools", [("name", "text"), ("place", "text"), ("pupils", "count"), ("places_made", "count"), ("load", "count"), ("places_lacking", "count")],
              [[known[i][0], where[i], round(known[i][1]), round(known[i][2]), round(known[i][1] / known[i][2] * 100), round(max(0, known[i][1] - known[i][2]))] for i in order[:15]])
    # The area of a circle is the number of pupils; the fullest schools are drawn on top.
    env.geo = collection([feature(env.lonlat(known[i][3].buffer(4.5 * math.sqrt(known[i][1]), quad_segs=8)), value=next(k for top, k in STEPS if known[i][1] / known[i][2] * 100 <= top),
                                  name=known[i][0], pupils=round(known[i][1]), places=round(known[i][2])) for i in reversed(order)], "value", "category", unit="", title="school_load")
