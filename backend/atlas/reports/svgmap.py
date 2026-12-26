"""Draws result maps as SVG on the server, from stored geometry only (no tiles, no network)."""
import json
import math
from html import escape

import numpy as np
import shapely
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import texts
from ..geo import crs
from ..models import AnalysisRun, Workspace

SEQUENCE = ["#e4eef0", "#b9d4d9", "#84b3bc", "#4c8e9c", "#1b6c80", "#0c4453"]
DIVERGING = ["#a4501a", "#d99a5b", "#f3f1ea", "#7fb8a4", "#1e7b4f"]
KINDS = {
    "residential": "#d9cfc0", "industrial": "#b7a9bd", "commercial": "#d8b0a4", "retail": "#e0b9ad", "construction": "#cfc9a8", "cemetery": "#a9bda5", "military": "#c6b3a5",
    "garages": "#bfc3c8", "religious": "#c9b8d6", "park": "#7fb58a", "green": "#b3d3a8", "water": "#8fbfdc", "added": "#1e7b4f", "removed": "#c4242a", "reshaped": "#a86f0c",
    "on_foot": "#1b6c80", "by_transit": "#b9d4d9",
    "enough": "#7fb8a4", "full": "#e6bd6d", "crowded": "#cf7430", "overcrowded": "#8f1f22",
}
MAJOR, MINOR = ["trunk", "primary", "secondary"], ["tertiary", "residential", "unclassified"]
AREAS = ["#1b6c80", "#a86f0c", "#2f70bb", "#1e7b4f", "#b0485e", "#5d5f60", "#7a8f1f", "#8a5a34"]


def ramp(colors: list[str], t: float) -> str:
    return colors[min(len(colors) - 1, max(0, int(t * len(colors))))]


def scale_of(geo: dict) -> tuple[list[tuple[str, str]], callable]:
    """Legend entries (colour, key or number) and a colour function for the measure of a result."""
    kind = geo["scale"]
    values = [f["properties"]["value"] for f in geo["features"]]
    if kind == "share":
        top = 100 if geo.get("title") == "coverage_share" else max(10, min(100, math.ceil(max(values, default=0) / 10) * 10))
        n = len(SEQUENCE)
        return [(c, f"{top * i / n:.0f}–{top * (i + 1) / n:.0f}%") for i, c in enumerate(SEQUENCE)], lambda v: ramp(SEQUENCE, v / top)
    if kind == "count":
        top = geo.get("max") or max(values, default=1) or 1
        n = len(SEQUENCE)
        digits = 0 if top >= 12 else 1  # the same rule as in web/src/lib/scale.ts
        return [(c, f"{top * i / n:.{digits}f}–{top * (i + 1) / n:.{digits}f}") for i, c in enumerate(SEQUENCE)], lambda v: ramp(SEQUENCE, v / top)
    if kind == "diverging":
        top = max((abs(v) for v in values), default=1) or 1
        return [(DIVERGING[0], f"−{top:g}"), (DIVERGING[2], "0"), (DIVERGING[4], f"+{top:g}")], lambda v: DIVERGING[0] if v < -top / 3 else DIVERGING[1] if v < 0 else DIVERGING[4] if v > top / 3 else DIVERGING[3]
    if kind == "steps":
        steps = geo["steps"]
        colors = {s: SEQUENCE[4 - 2 * i if i < 3 else 0] for i, s in enumerate(steps)}
        return [(colors[s], str(s)) for s in steps], lambda v: colors[v]
    if kind == "areas":
        return [(AREAS[i % 8], f["properties"]["name"]) for i, f in enumerate(geo["features"])], lambda v: AREAS[v % 8]
    if kind in ("category", "change"):
        seen = list(dict.fromkeys(values))[:12]
        return [(KINDS.get(k, "#c9ccd1"), k) for k in seen], lambda v: KINDS.get(v, "#c9ccd1")
    return [("#1b6c80", "")], lambda v: "#1b6c80"


def _path(geom, project) -> str:
    out = []
    for part in shapely.get_parts(geom):
        if part.geom_type == "Point":
            x, y = project(np.array([[part.x, part.y]]))[0]
            out.append(f"M{x - 2.5:.1f} {y:.1f}a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0Z")
            continue
        rings = [part.exterior, *part.interiors] if part.geom_type == "Polygon" else [part]
        for ring in rings:
            pts = project(shapely.get_coordinates(ring))
            out.append("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + ("Z" if part.geom_type == "Polygon" else ""))
    return "".join(out)


def render(db: Session, ws: Workspace, run: AnalysisRun, lang: str, width: int = 900, memo: dict | None = None) -> str | None:
    geo = run.geo
    if not geo or not geo["features"]:
        return None
    srid = ws.metric_srid
    outline = shapely.from_geojson(json.dumps(run.result["area"]["outline"]))
    if geo["scale"] == "areas":
        outline = shapely.union_all(shapely.from_geojson([json.dumps(f["geometry"]) for f in geo["features"]]))
    if geo["scale"] == "steps":
        outline = shapely.from_geojson(json.dumps(geo["features"][0]["geometry"])).envelope
    elif geo["scale"] == "route":
        outline = shapely.union_all(shapely.from_geojson([json.dumps(f["geometry"]) for f in geo["features"]])).envelope
    frame = crs.transform(outline, 4326, srid)
    if geo.get("sites"):  # the walks to the places, larger than on a map of the whole city
        shown = crs.transform(shapely.union_all(shapely.from_geojson([json.dumps(f["geometry"]) for f in geo["features"]])), 4326, srid).buffer(700)
        west, south, east, north = shown.bounds
    else:
        west, south, east, north = frame.bounds
    pad = max(east - west, north - south) * 0.03 + 20
    west, south, east, north = west - pad, south - pad, east + pad, north + pad
    k = width / (east - west)
    height = round((north - south) * k)
    if height > width * 1.05:  # keep tall areas on a page
        k = width * 1.05 / (north - south)
        west -= (width / k - (east - west)) / 2
        height = round(width * 1.05)

    def project(p):
        return np.column_stack([(p[:, 0] - west) * k, (north - p[:, 1]) * k])

    def paths(rows, style):
        merged = "".join(_path(shapely.from_wkb(r), project) for r in rows)
        return f'<path d="{merged}" {style}/>' if merged else ""

    # Maps of one report mostly show the same place, so streets and water are read and drawn once for all of them.
    memo = {} if memo is None else memo
    here = (ws.id, round(west), round(south), round(east), round(north), width)
    if here not in memo:
        fine = 1 / k < 12  # metres in a pixel; small streets of a whole city are only noise
        context = db.execute(text(f"""
            select case when f.category = 'road' then case when f.kind in ('trunk', 'primary', 'secondary') then 'major' else 'minor' end
                        when f.category = 'water' and ST_Dimension(f.geom) = 1 then 'stream' else f.category end c,
                   ST_AsBinary(ST_SimplifyPreserveTopology(ST_Transform(f.geom, {int(srid)}), :tolerance)) g
              from features f join datasets d on d.active_version_id = f.version_id
             where d.workspace_id = :ws and f.geom && ST_Transform(ST_MakeEnvelope(:w, :s, :e, :n, {int(srid)}), 4326)
               and (f.category in ('water', 'park') or (f.category = 'road' and f.kind = any(:roads)))"""),
            {"ws": ws.id, "w": west, "s": south, "e": east, "n": north, "tolerance": max(2, 0.4 / k), "roads": MAJOR + MINOR if fine else MAJOR}).all()
        layer: dict[str, list] = {}
        for c, g in context:
            layer.setdefault(c, []).append(bytes(g))
        memo[here] = (
            paths(layer.get("park", []), 'fill="#e3eee2"') + paths(layer.get("water", []), 'fill="#dcebf4" stroke="#c5dcea" stroke-width="1" fill-rule="evenodd"')
            + paths(layer.get("stream", []), 'fill="none" stroke="#c5dcea" stroke-width="1"'),
            paths(layer.get("minor", []), 'fill="none" stroke="#ffffff" stroke-width="0.8" stroke-opacity="0.9"') + paths(layer.get("major", []), 'fill="none" stroke="#6f7377" stroke-width="1.2" stroke-opacity="0.75"'))
    under, over = memo[here]
    legend, color = scale_of(geo)
    body = [f'<rect width="{width}" height="{height}" fill="#fbfbfa"/>', under]
    groups: dict[str, list] = {}
    for f in geo["features"]:
        groups.setdefault(color(f["properties"]["value"]), []).append(crs.transform(shapely.from_geojson(json.dumps(f["geometry"])), 4326, srid))
    opacity = 1 if geo["scale"] in ("change", "route") else 0.82
    for c, geoms in groups.items():
        d = "".join(_path(g, project) for g in geoms)
        paint = f'fill="none" stroke="{c}" stroke-width="4" stroke-linejoin="round"' if geo["scale"] == "route" else f'fill="{c}" fill-opacity="{opacity if geo["scale"] != "areas" else 0.35}" fill-rule="evenodd"'
        body.append(f'<path d="{d}" {paint}/>')
    body.append(over)
    if geo["scale"] not in ("steps", "route"):
        body.append(f'<path d="{_path(frame, project)}" fill="none" stroke="#131416" stroke-width="1.6"/>')
    # Scale bar: a round length close to a fifth of the width.
    want = width / 5 / k
    nice = max(n for n in (50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000, 50000) if n <= max(want, 50))
    label = texts.quantity(nice, "m", lang).replace(".00", "").replace(",00", "")
    y = height - 18
    body.append(f'<rect x="8" y="{y - 28}" width="{nice * k + 20:.0f}" height="38" fill="#fff" fill-opacity="0.88"/>')
    body.append(f'<path d="M18 {y}h{nice * k:.0f}" stroke="#131416" stroke-width="3"/><text x="18" y="{y - 8}" font-size="15" font-family="IBM Plex Sans, sans-serif" fill="#131416">{escape(label)}</text>')
    if geo.get("sites"):  # places are small on the map of a city, so each is marked with its number
        for i, site in enumerate(geo["sites"], 1):
            (x, yy), = project(shapely.get_coordinates(crs.transform(shapely.point_on_surface(shapely.from_geojson(json.dumps(site))), 4326, srid)))
            body.append(f'<circle cx="{x:.1f}" cy="{yy:.1f}" r="12" fill="#131416" stroke="#fff" stroke-width="2"/><text x="{x:.1f}" y="{yy + 5:.1f}" text-anchor="middle" font-size="14" font-weight="600" font-family="IBM Plex Sans, sans-serif" fill="#fff">{i}</text>')
    for p in [geo["point"]] if geo.get("point") else geo.get("ends") or []:
        (x, yy), = project(shapely.get_coordinates(crs.transform(shapely.Point(p), 4326, srid)))
        body.append(f'<circle cx="{x:.1f}" cy="{yy:.1f}" r="7" fill="#131416" stroke="#fff" stroke-width="2.5"/>')
    run_legend = [(c, legend_label(key, geo, lang)) for c, key in legend]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">{"".join(body)}</svg>'
    return json.dumps({"svg": svg, "legend": run_legend, "title": texts.metric(geo["title"], lang) if geo["scale"] != "change" else texts.analysis("temporal_change", lang)["title"]})


def legend_label(key: str, geo: dict, lang: str) -> str:
    if geo["scale"] == "category":
        return texts.value(key, lang) if key in texts.VALUES else texts.landuse(key, lang)
    if geo["scale"] == "change":
        return texts.value(key, lang)
    if geo["scale"] == "steps":
        return texts.quantity(int(key), "min", lang).replace(".0", "").replace(",0", "")
    return key.replace(".", ",") if lang == "ru" and geo["scale"] in ("count", "diverging") else key
