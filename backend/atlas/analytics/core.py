"""Shared pieces of the analytics engine."""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field, field_validator
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import AtlasError
from ..geo import crs, network
from ..geo.effective import Area, State, fingerprint, materialize
from ..models import Workspace
from . import people

# "school" and "healthcare" are whole categories (a university and a pharmacy too). Older results use them, so they stay; new questions name the service itself.
Facility = Literal["general_school", "kindergarten", "clinic", "family_doctor", "pharmacy", "park", "transit_stop", "public_facility", "public_space", "school", "healthcare"]
DAILY: list[Facility] = ["general_school", "clinic", "park", "transit_stop"]  # what a calculation asks about when nobody has chosen
COUNTED: list[Facility] = ["general_school", "kindergarten", "clinic", "pharmacy", "park", "public_facility", "transit_stop", "public_space"]  # what is counted around a point


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WholeWorkspace(Strict):
    type: Literal["workspace"] = "workspace"


class FeatureArea(Strict):
    type: Literal["feature"]
    id: uuid.UUID


def check_geometry(value: dict, allowed: tuple[str, ...], max_vertices: int = 5000) -> dict:
    """Validate GeoJSON sent by a client and return a clean copy with nothing but type and coordinates."""
    try:
        g = shapely.from_geojson(json.dumps({"type": value.get("type"), "coordinates": value.get("coordinates")}))
    except Exception:
        raise ValueError("not a valid GeoJSON geometry") from None
    if g is None or g.is_empty or g.geom_type not in allowed:
        raise ValueError(f"expected {' or '.join(allowed)}")
    if shapely.get_num_coordinates(g) > max_vertices:
        raise ValueError(f"more than {max_vertices} vertices")
    west, south, east, north = g.bounds
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        raise ValueError("coordinates must be longitude and latitude in degrees")
    return json.loads(shapely.to_geojson(shapely.force_2d(g)))


class DrawnArea(Strict):
    type: Literal["polygon"]
    geometry: dict
    name: str | None = Field(None, max_length=120)

    @field_validator("geometry")
    @classmethod
    def _polygon(cls, v):
        return check_geometry(v, ("Polygon", "MultiPolygon"))


AreaSpec = Annotated[WholeWorkspace | FeatureArea | DrawnArea, Field(discriminator="type")]


class Params(Strict):
    area: AreaSpec = WholeWorkspace()
    datasets: list[uuid.UUID] | None = Field(None, max_length=50, description="Use only these datasets")


Speed = Annotated[float, Field(ge=2, le=7, description="Walking speed, km/h")]
Minutes = Annotated[int, Field(ge=3, le=45)]
Position = Annotated[list[float], Field(min_length=2, max_length=2)]


SEPARATE = {"one_area_clipped", "category_missing", "block_unavailable"}  # name different things, never merged


@dataclass
class Env:
    db: Session
    ws: Workspace
    state: State
    area: Area
    metrics: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    limitations: list[dict] = field(default_factory=list)
    assumptions: list[dict] = field(default_factory=list)
    completeness: list[dict] = field(default_factory=list)
    geo: dict | None = None
    memo: dict | None = None  # shared by the two sides of a comparison of one area

    def once(self, key: tuple, categories: list[str], work: Callable[[], Any]) -> Any:
        """What `work` returns. In a comparison it is done once for both sides, unless a scenario touches one of the categories that `work` reads."""
        if self.memo is None:
            return work()
        key = (*key, fingerprint(self.db, self.state, categories))
        if key not in self.memo:
            self.memo[key] = work()
        return self.memo[key]

    def metric(self, key: str, value: Any, unit: str, kind: str = "calculated", **params) -> None:
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, float) and not np.isfinite(value):
            value = None
        self.metrics.append({"key": key, "value": value, "unit": unit, "kind": kind, **({"params": params} if params else {})})

    def limit(self, code: str, **params) -> None:
        """Add a limitation. The same limitation with other numbers (several areas or states) becomes one entry with a range."""
        entry = {"code": code, "params": params}
        same = next((x for x in self.limitations if x["code"] == code), None)
        if same is None or code in SEPARATE:
            if entry not in self.limitations:
                self.limitations.append(entry)
            return
        for k, v in params.items():
            numbers = [float(x) for x in (*str(same["params"].get(k, v)).split("–"), *str(v).split("–"))]
            low, high = min(numbers), max(numbers)
            low, high = (int(x) if x == int(x) else x for x in (low, high))
            same["params"][k] = low if low == high else f"{low:g}–{high:g}" if high < 100_000 else f"{low}–{high}"

    def assume(self, code: str, **params) -> None:
        entry = {"code": code, "params": params}
        if entry not in self.assumptions:
            self.assumptions.append(entry)

    def complete(self, key: str, share: float) -> None:
        self.completeness.append({"key": key, "share": round(float(share), 4)})

    def table(self, key: str, columns: list[tuple[str, str]], rows: list[list]) -> None:
        self.tables.append({"key": key, "columns": [{"key": k, "unit": u} for k, u in columns], "rows": rows})

    def load(self, name: str, categories: list[str], buffer_m: float = 0) -> int:
        return materialize(self.db, self.state, name, categories, self.area.metric, buffer_m)

    def need(self, name: str, categories: list[str], buffer_m: float = 0) -> int:
        n = self.load(name, categories, buffer_m)
        if n == 0:
            raise AtlasError("no_data", "There is no data of the required category in this area", 422, {"categories": categories})
        return n

    def q(self, sql: str, **params):
        return self.db.execute(text(sql), {"area": shapely.to_wkb(self.area.metric), "srid": self.ws.metric_srid, **params})

    @property
    def network(self) -> network.Network:
        net = network.load(self.db, self.state)
        if not len(net.xy):
            raise AtlasError("no_network", "There are no streets or paths in this workspace, so walking distance cannot be calculated", 422)
        self.complete("network_connected", net.connected_share)
        self.limit("network_model")
        if net.unjoined:
            self.limit("path_not_joined", n=net.unjoined)
        return net

    def lonlat(self, geom):
        return crs.transform(geom, self.ws.metric_srid, 4326)

    def result(self) -> dict:
        if self.area.clipped_share:
            self.limit("area_clipped", pct=round(self.area.clipped_share * 100, 1))
        return {
            "area": {"name": self.area.name, "m2": self.area.m2, "clipped_share": self.area.clipped_share, "outline": outline(self)},
            "metrics": self.metrics, "tables": self.tables, "limitations": self.limitations, "assumptions": self.assumptions,
            "completeness": self.completeness,
        }


AREA = "ST_GeomFromWKB(:area, :srid)"


def geojson(geom, digits: int = 6) -> dict:
    return json.loads(shapely.to_geojson(shapely.set_precision(geom, 10**-digits, mode="pointwise")))


def outline(env: Env) -> dict:
    return geojson(shapely.simplify(env.area.geom, 0.00002))


def collection(features: list[dict], measure: str, scale: str, **extra) -> dict:
    """measure: property that colours the map; scale: share | count | diverging | category"""
    return {"type": "FeatureCollection", "measure": measure, "scale": scale, **extra, "features": features}


def feature(geom, **props) -> dict:
    return {"type": "Feature", "geometry": geojson(geom), "properties": props}


@dataclass
class Grid:
    cells: np.ndarray  # shapely polygons, metric CRS, cut to the study area
    tree: shapely.STRtree
    edge_m: float

    def index(self, xy: np.ndarray) -> np.ndarray:
        """Cell number of every point, -1 outside."""
        out = np.full(len(xy), -1)
        if len(xy):
            p, c = self.tree.query(shapely.points(xy), predicate="intersects")
            out[p[::-1]] = c[::-1]
        return out


def hex_grid(env: Env, edge_m: float) -> Grid:
    """Hexagons over the study area. The edge grows when the area would need more than about 4000 cells."""
    edge = max(edge_m, float(np.sqrt(env.area.m2 / 4000 / 2.598)))
    rows = env.q(f"""select ST_AsBinary(ST_Intersection(h.geom, {AREA})) from ST_HexagonGrid(:edge, {AREA}) h
                     where ST_Intersects(h.geom, {AREA}) order by h.i, h.j""", edge=edge).scalars().all()
    cells = shapely.from_wkb(rows)
    cells = cells[(shapely.get_dimensions(cells) == 2) & (shapely.area(cells) > 1)]
    return Grid(cells, shapely.STRtree(cells), edge)


@dataclass
class Origins:
    """Places walks start from: buildings, or cell centres where no buildings are mapped."""
    xy: np.ndarray
    from_buildings: bool
    people: np.ndarray | None = None  # estimated residents of every building, when the workspace has a population grid


def buildings(env: Env) -> Origins:
    """Buildings of the study area with the people who live in them."""
    rows = env.q(f"""select id::text, ST_X(p), ST_Y(p) from (select ST_PointOnSurface(geom) p, id from eff_origin where ST_Dimension(geom) = 2) b
                     where ST_Intersects(p, {AREA}) order by id""").all() if env.load("eff_origin", ["building"]) else []
    xy = np.array([r[1:3] for r in rows], dtype=float).reshape(-1, 2)
    found = people.residents(env.db, env.state) if rows else None
    if found is None:
        return Origins(xy, True)
    env.limit("population_estimate", n=round(found.total))
    if found.unplaced >= 1:
        env.limit("population_unplaced", n=round(found.unplaced))
    return Origins(xy, True, people.of(found, np.array([r[0] for r in rows], dtype="U36")))


def origins(env: Env, grid: Grid) -> Origins:
    start = buildings(env)
    if len(start.xy):
        if start.people is None:
            env.limit("buildings_not_people")
        return start
    env.limit("no_buildings_cells_used")
    return Origins(shapely.get_coordinates(shapely.point_on_surface(grid.cells)), False)


def geoms_of(env: Env, table: str, category: str) -> list:
    rows = env.db.execute(text(f"select ST_AsBinary(geom) from {table} where category = :c order by id"), {"c": category}).scalars().all()
    return list(shapely.from_wkb(rows)) if rows else []


def without_containers(named: list[tuple[str, BaseGeometry]]) -> list[tuple[str, BaseGeometry]]:
    """An outline that holds two or more of the others is the city, not one of its districts, and would count everything twice."""
    def holds(i: int) -> int:
        return sum(named[i][1].area > g.area and shapely.intersection(named[i][1], g).area > 0.9 * g.area > 0 for j, (_, g) in enumerate(named) if j != i)
    return [x for i, x in enumerate(named) if holds(i) < 2]
