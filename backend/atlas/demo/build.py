"""Creates the demonstration workspace from the OpenStreetMap extract that ships with the code.

These are real, openly licensed observations (ODbL), not synthetic data. Sample scenarios are hypothetical and say so.
"""
import gzip
import json
import shutil
import tempfile
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import shapely
from geoalchemy2.shape import from_shape
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..geo import crs
from ..geo.ingest import ingest
from ..models import (
    Dataset,
    Layer,
    Organization,
    Scenario,
    ScenarioChange,
    ScenarioVersion,
    User,
    Workspace,
)

DATA = Path(__file__).parent / "data"
BBOX = (74.570, 42.850, 74.630, 42.890)  # west, south, east, north
NOW, THEN = date(2026, 12, 25), date(2020, 12, 25)
OSM = {
    "provider": "OpenStreetMap contributors", "source_url": "https://www.openstreetmap.org/copyright", "license": "ODbL 1.0",
    "attribution": "© OpenStreetMap contributors", "scale_note": "Volunteer mapping from satellite imagery and field survey, positional error usually 1–5 m",
}
GAPS = ("Mapped by volunteers: objects that nobody has drawn are missing, and the date shows when the data was read, not when each object was surveyed.",
        "Карту рисуют добровольцы: чего никто не нанёс, того нет, а дата показывает, когда данные прочитаны, а не когда обследован каждый объект.")
SETS = [  # file, category, [(suffix, date)], (name, description) in English and Russian
    ("landuse", "landuse", [("", NOW)], ("Land use", "Residential, commercial, industrial and other mapped land use"), ("Использование земли", "Жилая, коммерческая, промышленная и другая застройка на карте")),
    ("green", "auto", [("-2020", THEN), ("-2026", NOW)], ("Parks and green areas", "Parks, gardens, lawns, woods"), ("Парки и зелёные территории", "Парки, сады, газоны, рощи")),
    ("water", "water", [("", NOW)], ("Rivers, canals and ponds", "Waterways and water bodies"), ("Реки, каналы и пруды", "Водотоки и водоёмы")),
    ("public-spaces", "public_space", [("", NOW)], ("Playgrounds, sports grounds and squares", "Public open spaces"), ("Детские и спортивные площадки, площади", "Открытые общественные пространства")),
    ("buildings", "building", [("-2020", THEN), ("-2026", NOW)], ("Buildings", "Building outlines, some with the number of storeys"), ("Здания", "Контуры зданий, у части указана этажность")),
    ("streets", "auto", [("", NOW)], ("Streets and paths", "Street and footpath centre lines, used for the pedestrian network"), ("Улицы и дорожки", "Осевые линии улиц и дорожек, из них строится пешеходная сеть")),
    ("transit", "transit_stop", [("", NOW)], ("Bus stops", "Public transport stops"), ("Остановки", "Остановки общественного транспорта")),
    ("services", "auto", [("-2020", THEN), ("-2026", NOW)], ("Schools, healthcare and public facilities", "Education, healthcare, culture and administration"),
     ("Школы, медицина, учреждения", "Образование, здравоохранение, культура и управление")),
    ("districts", "boundary", [("", NOW)], ("City districts", "Administrative districts. The extract covers only the central part of each"), ("Районы города", "Административные районы. В выгрузку вошла только центральная часть каждого")),
]
LAYER_NAMES = {
    "building": ("Buildings", "Здания"), "road": ("Streets", "Улицы"), "path": ("Footpaths", "Пешеходные дорожки"), "park": ("Parks", "Парки"), "green": ("Lawns, gardens, woods", "Газоны, сады, рощи"),
    "water": ("Water", "Вода"), "landuse": ("Land use", "Использование земли"), "school": ("Schools and other education", "Школы и другое образование"), "healthcare": ("Healthcare", "Медицина"),
    "public_facility": ("Public facilities", "Учреждения"), "transit_stop": ("Bus stops", "Остановки"), "public_space": ("Playgrounds and squares", "Площадки и площади"), "boundary": ("City districts", "Районы города"),
}


def new_demo_workspace(db: Session, org: Organization, user: User | None) -> Workspace:
    """An empty demonstration workspace. fill_demo() loads the data, in the worker."""
    west, south, east, north = BBOX
    ru = org.default_locale == "ru"  # names and descriptions are stored in the language of the organization
    ws = Workspace(
        org_id=org.id, name="Центр Бишкека (демо)" if ru else "Bishkek centre (demo)", city="Бишкек" if ru else "Bishkek", country="KG", is_demo=True, created_by=user.id if user else None,
        description="ДЕМОНСТРАЦИОННЫЕ ДАННЫЕ. Настоящая выгрузка OpenStreetMap по центру города на 25 декабря 2026 года и снимок 2020 года для сравнения." if ru
        else "DEMONSTRATION DATA. Real OpenStreetMap extract of the city centre, 25 December 2026, with a 2020 snapshot for comparison.",
        extent=from_shape(shapely.box(west, south, east, north), 4326), metric_srid=crs.metric_srid_for((west + east) / 2, (south + north) / 2))
    db.add(ws)
    db.flush()
    return ws


def create_demo(db: Session, org: Organization, user: User | None, progress: Callable[[str, int], None] = lambda s, p: None) -> Workspace:
    ws = new_demo_workspace(db, org, user)
    fill_demo(db, ws, progress)
    return ws


def fill_demo(db: Session, ws: Workspace, progress: Callable[[str, int], None] = lambda s, p: None) -> None:
    ru = db.get(Organization, ws.org_id).default_locale == "ru"
    done, total = 0, sum(len(s[2]) for s in SETS)
    for stem, category, versions, *words in SETS:
        name, description = words[ru]
        ds = Dataset(org_id=ws.org_id, workspace_id=ws.id, name=name, description=description, category="custom", limitations=GAPS[ru], created_by=ws.created_by, **OSM)
        db.add(ds)
        db.flush()
        for suffix, observed in versions:
            progress("demo_data", 5 + done * 85 // total)
            with tempfile.NamedTemporaryFile(suffix=".geojson", delete=False) as tmp, gzip.open(DATA / f"{stem}{suffix}.geojson.gz") as src:
                shutil.copyfileobj(src, tmp)
            try:
                ingest(db, ws, ds, Path(tmp.name), f"{stem}{suffix}.geojson", category=category, observed_on=observed, user_id=ws.created_by)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            done += 1
    for layer in db.scalars(select(Layer).where(Layer.workspace_id == ws.id)):
        layer.name = LAYER_NAMES[layer.category][ru] if layer.category in LAYER_NAMES else layer.name
    # Districts carry official names in several languages; use the one of the organization.
    db.execute(text("""update features f set name = coalesce(f.props->>:key, f.name) from dataset_versions v join datasets d on d.id = v.dataset_id
        where f.version_id = v.id and d.workspace_id = :ws and f.props ? :key"""), {"key": "name:ru" if ru else "name:en", "ws": ws.id})
    progress("demo_scenario", 95)
    _scenario(db, ws, ru)


def _scenario(db: Session, ws: Workspace, ru: bool) -> None:
    spec = json.loads((DATA / "scenario.json").read_text("utf-8"))
    versions = {str(d): str(v) for d, v in db.execute(select(Dataset.id, Dataset.active_version_id).where(Dataset.workspace_id == ws.id))}
    s = Scenario(workspace_id=ws.id, name=spec["name"][ru], description=spec["description"][ru], created_by=ws.created_by)
    db.add(s)
    db.flush()
    v = ScenarioVersion(scenario_id=s.id, number=1, note=spec["note"][ru], baseline=versions, saved_at=datetime.now(UTC), saved_by=ws.created_by)
    db.add(v)
    db.flush()
    for c in spec["changes"]:
        db.add(ScenarioChange(version_id=v.id, op="add", category=c["category"], name=c["name"][ru], geom=from_shape(shapely.from_geojson(json.dumps(c["geometry"])), 4326),
                              created_by=ws.created_by))
    db.flush()
