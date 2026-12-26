"""Residents and lines of public transport for a city that extract.py has made:

    uv run --no-project --with rasterio --with shapely python scripts/osm_city/extra.py people <folder> <population.tif> <date>
    python scripts/osm_city/extra.py routes <folder> <country.osm.pbf> <date> <relation id>,<relation id>...
    python scripts/osm_city/extra.py taken <folder> <country.osm.pbf> <date>
    python scripts/osm_city/bishkek_bus.py <folder>          the lines of Bishkek as the city publishes them
    python scripts/osm_city/extra.py add <folder> "<name of the city in ATLAS>"

People: the grid of WorldPop, https://data.worldpop.org (CC BY 4.0), "Global_2015_2030 ... constrained". A cell belongs to the city when its centre lies in the outline of city.json.
Routes: only lines named by their relation, because old lines stay on the map for years. Those make files, "add" puts them into a city; what the city already has stays as it is, only the lines of the city take the place of the few from OpenStreetMap.
Taken land: markets, prisons, car parks, railway lines and the like, so that nothing new is proposed on them.
Run the last four with the Python of backend/.venv.
"""
import gzip
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import shapely

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
WORLDPOP = {"provider": "WorldPop, University of Southampton", "source_url": "https://www.worldpop.org", "license": "CC BY 4.0", "attribution": "© WorldPop (www.worldpop.org), CC BY 4.0",
            "scale_note": "Cells of about 100 m, a model fitted to census totals"}
WORDS = {
    "people": ("population", ("Residents", "Estimated residents in cells of about 100 m", "A model, not a census: the total of a city is close to official figures, single cells may be far off."),
               ("Жители", "Оценка числа жителей по ячейкам около 100 м", "Это модель, а не перепись: сумма по городу близка к официальной, а отдельные ячейки могут сильно отличаться.")),
    "routes": ("transit_route", ("Bus lines", "The few bus lines that are mapped and still run", "Only a small part of the lines of the city, without a timetable. The course of a line may have changed."),
               ("Маршруты автобусов", "Несколько автобусных маршрутов, которые есть на карте и работают", "Это малая часть маршрутов города, без расписания. Схема движения могла измениться.")),
    "lines": ("transit_route", ("City bus lines", "Buses, electric buses and minibuses of the city and its suburbs, each direction on its own", "No timetable and no intervals. Some lines are drawn roughly. Night variants are left out. Suburban lines are cut at the edge of the map."),
              ("Маршруты города", "Автобусы, электробусы и микроавтобусы города и пригорода, каждое направление отдельно", "Расписания и интервалов нет. Некоторые линии нарисованы грубо. Ночные варианты не вошли. Пригородные маршруты обрезаны по краю карты.")),
}
WORDS["taken"] = ("custom", ("Land in other use", "Markets, prisons, car parks, petrol stations, railway lines", "Only what is on the map. Used by “Where to build”, so that nothing is proposed there."),
                  ("Занятая земля", "Рынки, тюрьмы, стоянки, заправки, железные дороги", "Только то, что есть на карте. Нужно расчёту «Где построить», чтобы он не предлагал эти места."))
TAKEN = {"amenity": ("marketplace", "prison", "parking", "fuel", "bus_station", "grave_yard"), "railway": ("rail", "light_rail"), "power": ("substation",)}
CITY_HALL = {"provider": "Мэрия Бишкека, портал e-meria.kg", "source_url": "https://e-meria.kg/transport-map", "license": "Not stated by the source: ask cdt@meria.kg before publishing",
             "attribution": "© Мэрия города Бишкек, e-meria.kg", "scale_note": "Lines drawn along streets, usually within 25 m of them"}
SOURCES = {"people": WORLDPOP, "lines": CITY_HALL}


def write(folder: Path, stem: str, features: list[dict], observed: str) -> None:
    with gzip.open(folder / f"{stem}.geojson.gz", "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump({"type": "FeatureCollection", "observed_on": observed, "features": features}, f, ensure_ascii=False)
    print(f"{stem}: {len(features)} objects")


def extent_of(folder: Path):
    return shapely.from_geojson(json.dumps(json.loads((folder / "city.json").read_text("utf-8"))["extent"]))


def people(folder: Path, tif: str, observed: str) -> None:
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    extent = extent_of(folder)
    with rasterio.open(tif) as r:
        assert r.crs.to_epsg() == 4326, "expected longitude and latitude"
        window = from_bounds(*extent.bounds, r.transform).round_offsets().round_lengths()
        grid, t = r.read(1, window=window), r.window_transform(window)
        grid = np.where((grid == r.nodata) | (grid < 0), 0, grid)
    shapely.prepare(extent)
    rows, cols = np.nonzero(grid)
    x, y = t.c + (cols + 0.5) * t.a, t.f + (rows + 0.5) * t.e
    inside = shapely.contains_xy(extent, x, y)
    out = []
    for row, col in zip(rows[inside], cols[inside]):
        west, north = t.c + col * t.a, t.f + row * t.e
        ring = [[round(a, 7), round(b, 7)] for a, b in ((west, north + t.e), (west + t.a, north + t.e), (west + t.a, north), (west, north), (west, north + t.e))]
        out.append({"type": "Feature", "id": f"cell/{west:.5f}/{north:.5f}", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {"people": round(float(grid[row, col]), 2)}})
    write(folder, "people", out, observed)
    print(f"residents: {sum(f['properties']['people'] for f in out):,.0f}")


def routes(folder: Path, pbf: str, observed: str, relations: str) -> None:
    import pyogrio
    ids = [str(int(i)) for i in relations.split(",")]
    with tempfile.TemporaryDirectory() as tmp:
        conf = Path(tmp) / "osmconf.ini"
        conf.write_text("attribute_name_laundering=no\n[multilinestrings]\nosm_id=yes\nattributes=name,route,ref,from,to,interval\n", "utf-8")
        pyogrio.set_gdal_config_options({"OSM_CONFIG_FILE": str(conf)})
        meta, _, wkb, columns = pyogrio.raw.read(pbf, layer="multilinestrings", where=f"osm_id in ({', '.join(repr(i) for i in ids)})")
    fields, extent, out = list(meta["fields"]), extent_of(folder), []
    for geom, row in zip(shapely.from_wkb(wkb), zip(*columns)):
        tags = {k: v for k, v in zip(fields, row) if v not in (None, "") and k in ("name", "route", "ref", "from", "to", "interval")}
        tags["name"] = f"№{tags['ref']}" if "ref" in tags else tags.get("name", "")
        line = shapely.intersection(shapely.line_merge(geom), extent)
        parts = [p for p in shapely.get_parts(line) if p.geom_type == "LineString"]
        out.append({"type": "Feature", "id": f"relation/{row[fields.index('osm_id')]}", "geometry": json.loads(shapely.to_geojson(shapely.MultiLineString(parts))), "properties": tags})
    write(folder, "routes", out, observed)


def taken(folder: Path, pbf: str, observed: str) -> None:
    from extract import read
    extent, out, seen = extent_of(folder), [], set()
    shapely.prepare(extent)
    for layer in ("lines", "multipolygons"):
        for ref, tags, geom in read(pbf, layer, extent.bounds):
            kind = next((v for k, values in TAKEN.items() if (v := tags.get(k)) in values), None)
            if kind is None or ref in seen or not extent.intersects(geom) or tags.get("tunnel") == "yes" or tags.get("parking") == "underground":
                continue
            seen.add(ref)
            out.append({"type": "Feature", "id": ref, "geometry": json.loads(shapely.to_geojson(geom)), "properties": {"atlas:kind": "railway" if "railway" in tags and kind in TAKEN["railway"] else kind} | {k: v for k, v in tags.items() if k in ("name", "name:ru")}})
    write(folder, "taken", out, observed)


def add(folder: Path, title: str) -> None:
    from sqlalchemy import select

    from atlas import quality
    from atlas.db import session_scope
    from atlas.demo.build import OSM
    from atlas.geo.ingest import ingest
    from atlas.models import Dataset, Feature, Layer, Organization, Workspace
    with session_scope(600) as db:
        found = db.scalars(select(Workspace).where(Workspace.name == title)).all()
        if len(found) != 1:
            sys.exit(f"There are {len(found)} cities named {title}")
        ws = found[0]
        ru = db.get(Organization, ws.org_id).default_locale == "ru"
        for stem, (category, *words) in WORDS.items():
            file = folder / f"{stem}.geojson.gz"
            if not file.exists():
                continue
            there = db.scalars(select(Dataset).where(Dataset.workspace_id == ws.id, Dataset.id.in_(
                select(Dataset.id).join(Feature, Feature.version_id == Dataset.active_version_id).where(Dataset.workspace_id == ws.id, Feature.category == category)))).all()
            if stem == "lines" and there and all(d.provider == OSM["provider"] for d in there):
                for d in there:  # its version stays and can be made active again
                    d.active_version_id = None
                    print(f"taken out of use: {d.name}")
            elif there:
                print(f"{stem}: the city already has them, nothing is changed")
                continue
            name, about, gaps = words[ru]
            raw = gzip.open(file).read()
            ds = Dataset(org_id=ws.org_id, workspace_id=ws.id, name=name, description=about, limitations=gaps, category="custom", created_by=ws.created_by, **SOURCES.get(stem, OSM))
            db.add(ds)
            db.flush()
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"{stem}.geojson"
                path.write_bytes(raw)
                _, done = ingest(db, ws, ds, path, path.name, category=category, observed_on=date.fromisoformat(json.loads(raw)["observed_on"]), user_id=ws.created_by)
            for layer in db.scalars(select(Layer).where(Layer.dataset_id == ds.id)):
                layer.name = name
            quality.request(db, ws, ds, ws.created_by)
            print(f"{stem}: {done['stored']} stored, {done['rejected']} rejected, {done['repaired']} repaired, {done['outside_workspace']} outside")


if __name__ == "__main__":
    commands = {"people": (people, 5), "routes": (routes, 6), "taken": (taken, 5), "add": (add, 4)}
    if len(sys.argv) < 2 or sys.argv[1] not in commands or len(sys.argv) != commands[sys.argv[1]][1]:
        sys.exit(__doc__)
    commands[sys.argv[1]][0](Path(sys.argv[2]), *sys.argv[3:])
