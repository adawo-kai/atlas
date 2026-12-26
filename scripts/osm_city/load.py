"""The files made by extract.py become a new city in ATLAS (run it with the Python of backend/.venv, ATLAS must be running):

    python scripts/osm_city/load.py <folder> "<name of the city in ATLAS>" [--org "<name of the organization>"]

Nothing that exists is changed. Everything is stored at once or not at all; the first calculations and the checks of the data are left to the worker.
"""
import gzip
import json
import shutil
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import shapely
from geoalchemy2.shape import from_shape
from sqlalchemy import select, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from atlas import quality  # noqa: E402
from atlas.db import session_scope  # noqa: E402
from atlas.demo.build import GAPS, LAYER_NAMES, OSM, SETS, first_results, translate  # noqa: E402
from atlas.geo.ingest import ingest  # noqa: E402
from atlas.models import Dataset, Feature, Layer, Membership, Organization, Workspace  # noqa: E402

LAYERS = LAYER_NAMES | {"tree": ("Trees", "Деревья")}
WORDS = {stem: words for stem, _, _, *words in SETS} | {
    "trees": (("Trees", "Single trees that somebody has mapped, only a small part of all"), ("Деревья", "Отдельные деревья, которые кто-то нанёс, малая часть всех")),
    "districts": (("City and districts", "Outline of the city and of its administrative districts, as mapped"), ("Город и районы", "Границы города и его административных районов, как они нанесены"))}
FILES = [("landuse", "landuse"), ("green", "auto"), ("water", "water"), ("public-spaces", "public_space"), ("buildings", "building"), ("streets", "auto"),
         ("trees", "tree"), ("transit", "transit_stop"), ("services", "auto"), ("districts", "boundary")]


def main() -> None:
    args = sys.argv[1:]
    wanted = args.pop(args.index("--org") + 1) if "--org" in args else None
    args = [a for a in args if a != "--org"]
    if len(args) != 2:
        sys.exit(__doc__)
    folder, title = Path(args[0]), args[1]
    city = json.loads((folder / "city.json").read_text("utf-8"))
    dates = [date.fromisoformat(d) for d in city["dates"]]
    started = time.time()
    with session_scope(600) as db:
        orgs = db.scalars(select(Organization).where(Organization.name == wanted) if wanted else select(Organization)).all()
        if len(orgs) != 1:
            sys.exit(f"Say which organization with --org. There are: {', '.join(o.name for o in db.scalars(select(Organization)))}")
        org = orgs[0]
        if db.scalar(select(Workspace.id).where(Workspace.org_id == org.id, Workspace.name == title)):
            sys.exit(f"There already is a city named {title}")
        ru, owner = org.default_locale == "ru", db.scalar(select(Membership.user_id).where(Membership.org_id == org.id, Membership.role == "owner").limit(1))
        name = city["names"]["ru" if ru else "en"] or city["names"]["name"]
        name = name.removeprefix("город ").removesuffix(" City")
        size = f"{city['city_km2']}".replace(".", "," if ru else ".")
        about = (f"{name}: вся территория в границах OpenStreetMap ({size} км²) и полоса вокруг неё. Данные на {dates[0]:%d.%m.%Y}." if ru
                 else f"{name}: the whole territory within the border in OpenStreetMap ({size} km²) and a margin around it. Data of {dates[0]}.")
        ws = Workspace(org_id=org.id, name=title, city=name, description=about, created_by=owner, extent=from_shape(shapely.from_geojson(json.dumps(city["extent"])), 4326), metric_srid=city["srid"])
        db.add(ws)
        db.flush()
        for stem, category in FILES:
            files = [(folder / f"{stem}-then.geojson.gz", dates[-1]), (folder / f"{stem}-now.geojson.gz", dates[0]), (folder / f"{stem}.geojson.gz", dates[0])]
            title_, description = WORDS[stem][ru]
            ds = Dataset(org_id=org.id, workspace_id=ws.id, name=title_, description=description, category="custom", limitations=GAPS[ru], created_by=owner, **OSM)
            db.add(ds)
            db.flush()
            for file, observed in files:
                if not file.exists():
                    continue
                with tempfile.NamedTemporaryFile(suffix=".geojson", delete=False) as tmp, gzip.open(file) as source:
                    shutil.copyfileobj(source, tmp)
                try:
                    _, done = ingest(db, ws, ds, Path(tmp.name), file.name.removesuffix(".gz"), category=category, observed_on=observed, user_id=owner)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
                print(f"{time.time() - started:4.0f} s  {file.name}: {done['stored']} stored, {done['rejected']} rejected, {done['repaired']} repaired, {done['outside_workspace']} outside")
        for layer in db.scalars(select(Layer).where(Layer.workspace_id == ws.id)):
            layer.name = LAYERS[layer.category][ru] if layer.category in LAYERS else layer.name
        translate(db, ws, ru)
        border = db.scalar(select(Feature.id).join(Dataset, Dataset.active_version_id == Feature.version_id).where(Dataset.workspace_id == ws.id, Feature.source_ref == f"relation/{city['relation']}"))
        first_results(db, ws, {"type": "feature", "id": str(border)})
        for ds in db.scalars(select(Dataset).where(Dataset.workspace_id == ws.id)):
            quality.request(db, ws, ds, owner)
        db.execute(text("analyze features"))
        print(f"{time.time() - started:4.0f} s  the city is stored: {ws.id}")


if __name__ == "__main__":
    main()
