"""A whole city out of an OpenStreetMap file of its country (run it with the Python of backend/.venv):

    python scripts/osm_city/extract.py <relation id of the city> <folder for the result> <now.osm.pbf> <date> [<then.osm.pbf> <date>]

Country files: https://download.geofabrik.de. They are read here, nothing is asked from the public servers of OpenStreetMap.
The result is one GeoJSON file for every dataset and city.json with the outline of the city and the dates. Around the city a margin is kept, so that
services just behind the border count for the people who live at it. Names of mappers and contacts are left out, see osmconf.ini.
"""
import gzip
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pyogrio
import shapely

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from atlas.geo import crs  # noqa: E402
from atlas.geo.importer import classify  # noqa: E402

MARGIN_M = 1500
AREAS = ("Polygon", "MultiPolygon")
LAYERS = ("points", "lines", "multipolygons")


def read(file: str, layer: str, box: tuple) -> list[tuple[str, dict, object]]:
    """(reference, tags, geometry) of every object of a layer that touches the box."""
    pyogrio.set_gdal_config_options({"OSM_CONFIG_FILE": str(Path(__file__).with_name("osmconf.ini"))})
    meta, _, wkb, columns = pyogrio.raw.read(file, layer=layer, bbox=box)
    fields, geoms = list(meta["fields"]), shapely.from_wkb(wkb)
    out = []
    for geom, row in zip(geoms, zip(*columns)):
        tags = {k: v for k, v in zip(fields, row) if v not in (None, "")}
        way, own = tags.pop("osm_way_id", None), tags.pop("osm_id", None)
        ref = f"way/{way}" if way else f"{'node' if layer == 'points' else 'way' if layer == 'lines' else 'relation'}/{own}"
        if geom is not None and not geom.is_empty:
            out.append((ref, tags, geom))
    return out


def outline(city, srid: int):
    """The city with its margin as one polygon without holes. Parts that lie apart are joined by the shortest bridge that a growing margin makes."""
    metric, reach = crs.transform(city, 4326, srid), MARGIN_M
    while True:
        shape = metric.buffer(reach).buffer(MARGIN_M - reach)
        if shape.geom_type == "Polygon":
            return crs.transform(shapely.Polygon(shape.exterior).simplify(30), srid, 4326)
        reach += 250


def write(folder: Path, name: str, rows: list, ok, shapes: tuple | None = None) -> None:
    out, seen, lost = [], set(), 0
    for ref, tags, geom in rows:
        if ref in seen or not ok(tags, ref):
            continue
        if shapes and geom.geom_type not in shapes:
            lost += 1
            continue
        seen.add(ref)
        out.append((ref, f'{{"type":"Feature","id":"{ref}","geometry":{shapely.to_geojson(geom)},"properties":{json.dumps(tags, ensure_ascii=False)}}}'))
    path = folder / f"{name}.geojson.gz"
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=5) as f:
        f.write('{"type":"FeatureCollection","features":[\n' + ",\n".join(text for _, text in sorted(out)) + "\n]}")
    print(f"{name}: {len(out)} objects" + (f", {lost} of another shape left out" if lost else "") + f", {path.stat().st_size // 1024} KB")


def main() -> None:
    if len(sys.argv) not in (5, 7):
        sys.exit(__doc__)
    relation, folder, files = sys.argv[1], Path(sys.argv[2]), list(zip(sys.argv[3::2], sys.argv[4::2]))
    folder.mkdir(parents=True, exist_ok=True)
    started, wide = time.time(), None
    pyogrio.set_gdal_config_options({"OSM_CONFIG_FILE": str(Path(__file__).with_name("osmconf.ini"))})
    _, _, wkb, columns = pyogrio.raw.read(files[0][0], layer="multipolygons", where=f"osm_id = '{int(relation)}'", columns=["name", "name:en", "name:ru"])
    if not len(wkb):
        sys.exit(f"There is no area with the relation {relation} in {files[0][0]}")
    city = shapely.from_wkb(wkb[0])
    x, y = city.centroid.coords[0]
    srid = crs.metric_srid_for(x, y)
    extent = outline(city, srid)
    shapely.prepare(extent)
    wide = extent.bounds
    with ProcessPoolExecutor(4) as pool:
        parts = {(file, layer): pool.submit(read, file, layer, wide) for file, _ in files for layer in LAYERS}
        parts = {k: [r for r in v.result() if extent.intersects(r[2])] for k, v in parts.items()}

    own = lambda t: "building" not in t  # noqa: E731
    for n, (file, _) in enumerate(files):
        points, lines, areas = (parts[file, layer] for layer in LAYERS)
        end = "-now" if n == 0 else "-then"
        write(folder, "buildings" + end, areas, lambda t, r: t.get("building", "no") != "no")
        write(folder, "green" + end, areas, lambda t, r: own(t) and classify(t)[0] in ("park", "green"))
        write(folder, "services" + end, points + areas, lambda t, r: classify(t)[0] in ("school", "healthcare", "public_facility"))
        if n == 0:
            write(folder, "landuse", areas, lambda t, r: own(t) and classify(t)[0] == "landuse")
            write(folder, "water", areas + lines, lambda t, r: own(t) and classify(t)[0] == "water")
            write(folder, "public-spaces", points + areas, lambda t, r: own(t) and "highway" not in t and classify(t)[0] == "public_space")
            write(folder, "streets", lines, lambda t, r: "highway" in t and t.get("area") != "yes", ("LineString",))
            write(folder, "transit", points, lambda t, r: t.get("highway") == "bus_stop")
            write(folder, "trees", points, lambda t, r: t.get("natural") == "tree")
            # The city itself and its districts. Neighbouring districts that only touch the margin are not districts of this city.
            inside = {r for r, t, g in areas if t.get("boundary") == "administrative" and t.get("admin_level") == "6" and shapely.intersection(shapely.make_valid(g), city).area > 0.5 * g.area}
            write(folder, "districts", areas, lambda t, r, inside=inside: r in inside or r == f"relation/{relation}")
    names = dict(zip(("name", "en", "ru"), (c[0] for c in columns)))
    (folder / "city.json").write_text(json.dumps({"relation": relation, "names": names, "srid": srid, "dates": [d for _, d in files], "city_km2": round(crs.transform(city, 4326, srid).area / 1e6, 1),
                                                  "extent_km2": round(crs.transform(extent, 4326, srid).area / 1e6, 1), "extent": json.loads(shapely.to_geojson(extent))}, ensure_ascii=False), "utf-8")
    print(f"done in {time.time() - started:.0f} s")


if __name__ == "__main__":
    main()
