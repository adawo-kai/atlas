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

from ..analytics import registry
from ..geo import crs
from ..geo.ingest import ingest
from ..models import (
    AnalysisRun,
    Dataset,
    DatasetVersion,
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
    translate(db, ws, ru)
    progress("demo_scenario", 95)
    _scenario(db, ws, ru)
    first_results(db, ws)


# Places the source names only in the local language, or not in both of ours. The original name stays in the attributes.
PLACES = {
    "Эркиндик бульвары": ("Erkindik Boulevard", "Бульвар Эркиндик"), "Э.З. Гареев атындагы ботаникалык бак": ("Gareev Botanical Garden", "Ботанический сад им. Гареева"),
    "Элдер достугу сквери": ("Friendship of Peoples Square", "Сквер Дружбы народов"), "Вокзалдын жанындагы сквер": ("Station Square Garden", "Сквер у вокзала"),
    "Парк имени Кычана Джакыпова": ("Kychan Dzhakypov Park", "Парк имени Кычана Джакыпова"), "Сквер Театральный": ("Theatre Garden", "Театральный сквер"),
    "Т. Усубалиев атындагы аянты": ("T. Usubaliev Square", "Площадь Т. Усубалиева"), "Ала-Арча көрүстөнү": ("Ala-Archa Cemetery", "Кладбище Ала-Арча"),
    "Таттыбүбү атындагы гүл бакча": ("Tattybubu Garden", "Сквер имени Таттыбюбю Турсунбаевой"), "Жаштар сейил багы": ("Youth Park", "Молодёжный парк"),
    "Чыгыш Чоң Чүй каналы": ("Eastern Big Chuy Canal", "Восточный Большой Чуйский канал"), "Т. Садыков атындагы музей": ("T. Sadykov Museum", "Музей Т. Садыкова"),
    "Радуга бала бакчасы": ("Raduga Kindergarten", "Детский сад «Радуга»"), "№10 мектеп": ("School No. 10", "Школа № 10"), "№12 мектеп": ("School No. 12", "Школа № 12"),
    "№4 жалпы билим берүү мектеби": ("School No. 4", "Школа № 4"), "Жоомарт Бөкөнбаев": ("Zhoomart Bokonbaev", "Жоомарта Боконбаева"),
    "М.М. Мамакеев атындагы Улуттук хирургия борбору": ("Mamakeev National Surgery Centre", "Национальный хирургический центр им. М. М. Мамакеева"),
    "К. И. Скрябин атындагы Кыргыз улуттук агрардык университети": ("Skryabin National Agrarian University", "Национальный аграрный университет им. К. И. Скрябина"),
    "Т.Сатылганов атындагы №69 окуу-тарбия комплекс-гимназиясы": ("T. Satylganov Gymnasium No. 69", "Гимназия № 69 им. Т. Сатылганова"),
    "Мүмкүнчүлүгү чектелген балдар үчүн №30 жардамчы мектеби": ("Special School No. 30", "Вспомогательная школа № 30"),
    "Б.Н. Ельцин атындагы Кыргыз-Орус Славян университети": ("Kyrgyz-Russian Slavic University", "Кыргызско-Российский Славянский университет"),
}
STREETS = ((" тар көчөсү", (" Lane", ", переулок")), (" көчөсү", (" St", ", улица")), (" проспекти", (" Avenue", ", проспект")))  # the longer ending first


def translate(db: Session, ws: Workspace, ru: bool) -> None:
    """Names in the language of the organization, where the source gives one or the ending of a street says what it is. The original stays in the attributes."""
    db.execute(text("""update features f set name = coalesce(f.props->>:key, f.name) from dataset_versions v join datasets d on d.id = v.dataset_id
        where f.version_id = v.id and d.workspace_id = :ws and f.props ? :key"""), {"key": "name:ru" if ru else "name:en", "ws": ws.id})
    mine = "from dataset_versions v join datasets d on d.id = v.dataset_id where f.version_id = v.id and d.workspace_id = :ws"
    for source, names in PLACES.items():
        db.execute(text(f"update features f set name = :to {mine} and f.name = :name"), {"ws": ws.id, "name": source, "to": names[ru]})
    for word, to in STREETS:
        db.execute(text(f"update features f set name = left(f.name, -length(:word)) || :to {mine} and f.name like '%' || :word"), {"ws": ws.id, "word": word, "to": to[ru]})


def first_results(db: Session, ws: Workspace, area: dict | None = None) -> None:
    """Ordinary calculations put into the queue, so a new city opens with an overview and not with empty pages."""
    from .. import jobs  # jobs imports this module

    version = db.scalar(select(ScenarioVersion.id).join(Scenario).where(Scenario.workspace_id == ws.id))
    buildings = db.scalar(select(DatasetVersion.dataset_id).join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(Dataset.workspace_id == ws.id, Dataset.category == "building").limit(1))
    dated = db.scalars(select(DatasetVersion.id).where(DatasetVersion.dataset_id == buildings).order_by(DatasetVersion.observed_on)).all()
    wanted = [("district_overview", {"minutes": 10, "categories": ["general_school", "clinic", "park", "transit_stop"]}, None), ("green_space", {}, None),
              ("facility_coverage", {"category": "park", "minutes": 10}, None), ("scenario_comparison", {"minutes": 10}, version)]
    if len(dated) > 1:
        wanted.append(("temporal_change", {"dataset_id": str(buildings), "from_version": str(dated[0]), "to_version": str(dated[-1])}, None))
    for kind, params, scenario in wanted:
        if kind == "scenario_comparison" and not scenario:
            continue
        params = params | ({"area": area} if area else {})
        job = jobs.enqueue(db, ws, "analysis", {"name": kind}, ws.created_by)
        db.add(AnalysisRun(workspace_id=ws.id, kind=kind, params=registry.parse_params(kind, params).model_dump(mode="json"), scenario_version_id=scenario, created_by=ws.created_by, job_id=job.id))
    db.flush()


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
