"""The effective state of a city: active dataset versions, plus the changes of a scenario version when one is given.

Every calculation reads this view and nothing else, so the baseline and a scenario are measured by exactly the same code.
"""
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

import shapely
from geoalchemy2.shape import to_shape
from shapely.geometry.base import BaseGeometry
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..errors import AtlasError, not_found
from ..models import (
    Dataset,
    DatasetVersion,
    Feature,
    Scenario,
    ScenarioVersion,
    Workspace,
)
from . import crs


@dataclass
class Area:
    """A study area. geom is in EPSG:4326, metric in the workspace's metric CRS, both cut to the workspace extent."""
    geom: BaseGeometry
    metric: BaseGeometry
    name: str | None
    clipped_share: float  # part of the requested area that lies outside the workspace extent, 0..1
    request: dict

    @property
    def m2(self) -> float:
        return self.metric.area


def resolve_area(db: Session, ws: Workspace, spec: dict | None) -> Area:
    spec = spec or {"type": "workspace"}
    extent = to_shape(ws.extent)
    name = None
    if spec["type"] == "workspace":
        geom = extent
    elif spec["type"] == "feature":
        row = db.execute(select(Feature.geom, Feature.name).join(DatasetVersion, DatasetVersion.id == Feature.version_id)
                         .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                         .where(Feature.id == uuid.UUID(str(spec["id"])), Dataset.workspace_id == ws.id)).first()
        if not row:
            raise not_found("Area")
        geom, name = to_shape(row[0]), row[1]
    else:
        geom, name = shapely.from_geojson(json.dumps(spec["geometry"])), spec.get("name")
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise AtlasError("area_not_polygon", "The study area must be a polygon", 422)
    if not geom.is_valid:
        raise AtlasError("area_invalid", "The outline of the study area crosses itself", 422)
    full = crs.transform(geom, 4326, ws.metric_srid).area if geom.intersects(extent) else 0
    inside = shapely.intersection(geom, extent)
    metric = crs.transform(inside, 4326, ws.metric_srid)
    if metric.area < 100:
        raise AtlasError("area_outside", "The study area is outside the workspace or smaller than 100 m²", 422)
    return Area(inside, metric, name, max(0.0, 1 - metric.area / full) if metric.area < full * 0.999 else 0.0, spec)


@dataclass
class State:
    """Which data a calculation uses."""
    ws: Workspace
    versions: dict[uuid.UUID, uuid.UUID]  # dataset -> version
    scenario_version: ScenarioVersion | None = None
    dataset_filter: list[uuid.UUID] | None = None
    used: dict[uuid.UUID, int] = field(default_factory=dict)  # version -> features read

    def add_used(self, used: dict[uuid.UUID, int]) -> None:
        for version, n in used.items():
            self.used[version] = max(n, self.used.get(version, 0))


def load_state(db: Session, ws: Workspace, scenario_version_id: uuid.UUID | None = None, datasets: list[uuid.UUID] | None = None) -> State:
    versions = dict(db.execute(select(Dataset.id, Dataset.active_version_id).where(Dataset.workspace_id == ws.id, Dataset.active_version_id.is_not(None))).all())
    sv = None
    if scenario_version_id:
        sv = db.scalar(select(ScenarioVersion).join(Scenario).where(ScenarioVersion.id == scenario_version_id, Scenario.workspace_id == ws.id))
        if not sv:
            raise not_found("Scenario version")
        if sv.baseline is not None:  # a saved version keeps the data it was built on
            pinned = {uuid.UUID(d): uuid.UUID(v) for d, v in sv.baseline.items()}
            alive = set(db.scalars(select(DatasetVersion.id).join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(Dataset.workspace_id == ws.id, DatasetVersion.id.in_(pinned.values()))))
            versions = {d: v for d, v in pinned.items() if v in alive}
    if datasets:
        versions = {d: v for d, v in versions.items() if d in set(datasets)}
    return State(ws, versions, sv)


def fingerprint(db: Session, state: State, categories: Iterable[str]) -> tuple:
    """Two states with the same fingerprint give `materialize` the same objects of these categories. A scenario counts only when it touches them:
    an object that it changes or removes belongs to the category it has in the data as well as to the one it gets."""
    touched = state.scenario_version is not None and db.execute(text("""select exists (select 1 from scenario_changes c left join features f on f.id = c.target_ref
        where c.version_id = :sv and (c.category = any(:cats) or f.category = any(:cats)))"""), {"sv": state.scenario_version.id, "cats": list(categories)}).scalar_one()
    return tuple(sorted(map(str, state.versions.values()))), str(state.scenario_version.id) if touched else None


def materialize(db: Session, state: State, name: str, categories: list[str], area: BaseGeometry | None = None, buffer_m: float = 0) -> int:
    """Create temp table <name>(id, category, kind, name, props, hypothetical, geom) in the metric CRS. Dropped at commit."""
    assert name.isidentifier()
    srid = int(state.ws.metric_srid)
    if area is not None:
        zone = crs.transform(area.buffer(buffer_m) if buffer_m else area, srid, 4326)
        where, wkb = "and ST_Intersects({g}, ST_GeomFromWKB(:area, 4326))", shapely.to_wkb(zone)
    else:
        where, wkb = "", None
    params = {"versions": list(state.versions.values()), "cats": categories, "sv": state.scenario_version.id if state.scenario_version else None}
    if wkb:
        params["area"] = wkb
    db.execute(text(f"drop table if exists {name}"))
    db.execute(text(f"""
        create temp table {name} on commit drop as
        select f.id, f.version_id, f.category, f.kind, f.name, f.props, false as hypothetical, ST_Transform(f.geom, {srid}) as geom
          from features f
         where f.version_id = any(cast(:versions as uuid[])) and f.category = any(:cats) {where.format(g='f.geom')}
           and not exists (select 1 from scenario_changes c where c.version_id = cast(:sv as uuid) and c.target_ref = f.id)
        union all
        select c.id, null, c.category, c.kind, c.name, c.props, true, ST_Transform(c.geom, {srid})
          from scenario_changes c
         where c.version_id = cast(:sv as uuid) and c.op in ('add', 'modify') and c.category = any(:cats) {where.format(g='c.geom')}"""), params)
    db.execute(text(f"create index on {name} using gist(geom)"))
    db.execute(text(f"analyze {name}"))
    counts = dict(db.execute(text(f"select version_id, count(*) from {name} group by 1")).all())
    state.add_used({version: n for version, n in counts.items() if version})
    return sum(counts.values())


def sources_of(db: Session, state: State) -> list[dict]:
    """Provenance of every dataset version that contributed at least one feature."""
    rows = db.execute(select(Dataset, DatasetVersion).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
                      .where(DatasetVersion.id.in_(state.used)).order_by(Dataset.name)).all()
    return [{
        "dataset_id": str(d.id), "version_id": str(v.id), "name": d.name, "version": v.number, "provider": d.provider, "url": d.source_url,
        "license": d.license, "attribution": d.attribution, "observed_on": v.observed_on.isoformat() if v.observed_on else None,
        "imported_at": v.created_at.isoformat(), "synthetic": d.is_synthetic, "origin": d.origin, "features_used": state.used[v.id],
    } for d, v in rows]


def stale_targets(db: Session, state: State) -> int:
    """Scenario changes that point at objects missing from the data in use (for example after a new import)."""
    if not state.scenario_version:
        return 0
    return db.execute(text("""select count(*) from scenario_changes c where c.version_id = :sv and c.target_ref is not null
        and not exists (select 1 from features f where f.id = c.target_ref and f.version_id = any(cast(:v as uuid[])))"""),
        {"sv": state.scenario_version.id, "v": list(state.versions.values())}).scalar_one()
