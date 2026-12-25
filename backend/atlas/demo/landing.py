"""python -m atlas.demo.landing

Prepares the map of the front page from the demonstration city: outlines of buildings with the walking distance to the
nearest park along streets. The distance comes from the same network code as the analyses.
"""
import json

import numpy as np
import shapely
from sqlalchemy import select

from ..analytics import core
from ..analytics.core import Env
from ..config import ROOT
from ..db import session_scope
from ..geo import crs
from ..geo.effective import load_state, resolve_area
from ..models import Workspace

BOX = (74.5775, 42.8655, 74.6215, 42.8850)  # the centre of the city, west, south, east, north
OUT = ROOT / "web" / "public" / "landing.json"
FAR = 3000.0


def main() -> None:
    with session_scope(180) as db:
        ws = db.scalar(select(Workspace).where(Workspace.is_demo).order_by(Workspace.created_at))
        if not ws:
            raise SystemExit("Create the demonstration city first: python -m atlas.demo.seed")
        ring = shapely.box(*BOX)
        env = make_env(db, ws, ring)
        env.load("eff_b", ["building"])
        env.load("eff_p", ["park"], FAR)
        parks = core.geoms_of(env, "eff_p", "park")
        homes = [g for g in core.geoms_of(env, "eff_b", "building") if g.geom_type in ("Polygon", "MultiPolygon")]
        xy = np.array([(p.x, p.y) for p in shapely.point_on_surface(np.array(homes))])
        net = env.network
        node, extra = net.attach(xy)
        dist = np.where(node >= 0, net.nearest(parks, FAR)[np.maximum(node, 0)] + extra, np.inf)
        frame = crs.transform(ring, 4326, ws.metric_srid)
        x0, y0, x1, y1 = frame.bounds

        def flat(geom) -> list[list[int]]:
            """Rings in half metres from the upper left corner, enough for a map of three kilometres."""
            parts = shapely.get_parts(shapely.simplify(geom, 0.6))
            return [[int(v) for x, y in p.exterior.coords[:-1] for v in (round((x - x0) * 2), round((y1 - y) * 2))] for p in parts if p.geom_type == "Polygon" and p.area > 12]

        out = {"width": round((x1 - x0) * 2), "height": round((y1 - y0) * 2),
               "buildings": [[int(round(d)) if np.isfinite(d) else -1, ring] for g, d in zip(homes, dist) for ring in flat(g)[:1]],
               "parks": [r for g in parks for r in flat(shapely.intersection(g, frame))]}
    OUT.write_text(json.dumps(out, separators=(",", ":")), "utf-8")
    known = [b[0] for b in out["buildings"] if b[0] >= 0]
    print(len(out["buildings"]), "buildings,", len(out["parks"]), "parks,", OUT.stat().st_size // 1024, "KB; within 10 min:", round(100 * np.mean(np.array(known) <= 800), 1), "%")


def make_env(db, ws: Workspace, ring) -> Env:
    area = resolve_area(db, ws, {"type": "polygon", "geometry": core.geojson(ring)})
    return Env(db=db, ws=ws, area=area, state=load_state(db, ws))


if __name__ == "__main__":
    main()
