"""Built form, land use, green space, distribution."""
import numpy as np
import shapely
from pydantic import Field
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..geo import effective
from . import core, people
from .core import AREA, Env, Params, collection, feature, hex_grid


class DensityParams(Params):
    cell_m: float = Field(100, ge=50, le=500, description="Edge of a map cell, metres")


def building_density(env: Env, p: DensityParams) -> None:
    env.need("eff", ["building"])
    r = env.q(f"""
        with b as (select ST_Intersects(ST_PointOnSurface(geom), {AREA}) as inside, hypothetical,
                          case when props->>'building:levels' ~ '^[0-9]{{1,3}}([.][0-9])?$' then (props->>'building:levels')::float end lv, geom
                     from eff where ST_Dimension(geom) = 2)
        select count(*) filter (where inside) n, count(*) filter (where inside and lv > 0) n_lv,
               sum(ST_Area(geom) * lv) filter (where inside and lv > 0) floor, sum(ST_Area(geom)) filter (where inside and lv > 0) fp_lv,
               sum(ST_Area(geom)) filter (where inside) fp_all, percentile_cont(0.5) within group (order by ST_Area(geom)) filter (where inside) median
          from b""").one()
    points = env.q("select count(*) from eff where ST_Dimension(geom) < 2").scalar_one()
    merged = _merged(env, "eff")  # overlapping outlines are counted once
    footprint = float(shapely.area(merged).sum())
    env.metric("building_count", r.n, "count", "observed")
    env.metric("building_footprint_area", footprint, "m2")
    env.metric("building_coverage", footprint / env.area.m2 * 100, "pct")
    env.metric("buildings_per_ha", r.n / env.area.m2 * 10_000, "per_ha")
    env.metric("building_median_footprint", r.median, "m2")
    share = (r.fp_lv or 0) / r.fp_all if r.fp_all else 0
    env.metric("floor_area_known", r.floor, "m2")
    env.complete("building_levels", share)
    env.limit("footprint_not_population")
    if share < 1:
        env.limit("levels_partial", pct=round(share * 100))
    if points:
        env.limit("buildings_without_outline", n=points)

    grid = hex_grid(env, p.cell_m)
    values = _covered_share(grid, merged)
    env.geo = collection([feature(env.lonlat(c), value=round(float(v) * 100, 1)) for c, v in zip(grid.cells, values)], "value", "share", unit="pct",
                         title="building_coverage", cell_m=grid.edge_m)


def _merged(env: Env, table: str) -> np.ndarray:
    """Union of the polygons in the table, cut to the study area, as separate parts."""
    return united(shapely.from_wkb(env.q(f"select ST_AsBinary(geom) from {table} where ST_Dimension(geom) = 2 order by id").scalars().all()), env.area.metric)


def united(shapes: np.ndarray, area) -> np.ndarray:
    """Only polygons that touch each other are united: one union of a whole city takes many times longer and gives the same."""
    shapely.prepare(area)
    cut = ~shapely.covers(area, shapes)
    shapes[cut] = shapely.intersection(shapes[cut], area)
    shapes = shapely.get_parts(shapes)
    shapes = shapes[shapely.area(shapes) > 0]
    if not len(shapes):
        return shapes
    a, b = shapely.STRtree(shapes).query(shapes, predicate="intersects")
    touching = a < b
    _, group = connected_components(coo_matrix((np.ones(touching.sum()), (a[touching], b[touching])), shape=(len(shapes),) * 2), directed=False)
    order = np.argsort(group, kind="stable")
    bundles = np.split(shapes[order], np.flatnonzero(np.diff(group[order])) + 1)
    parts = shapely.get_parts([x[0] if len(x) == 1 else shapely.union_all(x) for x in bundles])
    return parts[shapely.get_dimensions(parts) == 2]


def _covered_share(grid: core.Grid, parts: np.ndarray) -> np.ndarray:
    out = np.zeros(len(grid.cells))
    if len(parts):
        p, c = grid.tree.query(parts, predicate="intersects")
        cells = grid.cells[c]
        shapely.prepare(grid.cells)
        inside = shapely.covers(cells, parts[p])  # most buildings lie in one cell, nothing to cut
        np.add.at(out, c[inside], shapely.area(parts[p[inside]]))
        np.add.at(out, c[~inside], shapely.area(shapely.intersection(parts[p[~inside]], cells[~inside])))
    return out / shapely.area(grid.cells)


class PlainParams(Params):
    pass


def land_use(env: Env, p: PlainParams) -> None:
    env.need("eff", ["landuse", "park", "green", "water"])
    rows = env.q(f"""
        with u as (select category, case when category = 'landuse' then coalesce(kind, 'unknown') else category end k, ST_Intersection(geom, {AREA}) g
                     from eff where ST_Dimension(geom) = 2)
        select k, count(*) n, ST_Area(ST_Union(g)) a from u group by k having ST_Area(ST_Union(g)) > 0 order by a desc""").all()
    total = env.q(f"select ST_Area(ST_Union(ST_Intersection(geom, {AREA}))) from eff where ST_Dimension(geom) = 2").scalar() or 0
    env.metric("classified_area", total, "m2")
    env.metric("classified_share", total / env.area.m2 * 100, "pct")
    env.metric("unclassified_area", max(0, env.area.m2 - total), "m2")
    env.metric("land_use_kinds", len(rows), "count", "observed")
    env.table("land_use", [("land_use", "landuse"), ("objects", "count"), ("area", "m2"), ("share", "pct")],
              [[r.k, r.n, r.a, r.a / env.area.m2 * 100] for r in rows])
    env.complete("land_use_classified", total / env.area.m2)
    env.limit("land_use_unclassified", pct=round(max(0, 1 - total / env.area.m2) * 100))
    overlap = sum(r.a for r in rows) - total
    if overlap > env.area.m2 * 0.002:
        env.limit("land_use_overlap", pct=round(overlap / env.area.m2 * 100, 1))
    shapes = env.q(f"""select case when category = 'landuse' then coalesce(kind, 'unknown') else category end k, name, hypothetical,
                       ST_AsBinary(ST_SimplifyPreserveTopology(ST_Intersection(geom, {AREA}), 0.5)) g from eff
                       where ST_Dimension(geom) = 2 order by ST_Area(geom) desc limit 4000""").all()
    env.geo = collection([feature(env.lonlat(shapely.from_wkb(r.g)), value=r.k, name=r.name) for r in shapes], "value", "category", unit="landuse", title="land_use")


class GreenParams(Params):
    min_park_ha: float = Field(0, ge=0, le=20, description="Ignore parks smaller than this when counting parks")


def green_space(env: Env, p: GreenParams) -> None:
    found = env.load("eff", ["park", "green"])
    if not found and not _category_mapped(env, ["park", "green"]):
        env.need("eff", ["park", "green"])  # raises no_data: absence of data is not a zero
    r = env.q(f"""with g as (select category, name, geom, ST_Intersection(geom, {AREA}) i from eff where ST_Dimension(geom) = 2)
        select coalesce(ST_Area(ST_Union(i)), 0) total, coalesce(ST_Area(ST_Union(i) filter (where category = 'park')), 0) parks,
               count(*) filter (where category = 'park' and ST_Area(geom) >= :min) n from g""", min=p.min_park_ha * 10_000).one()
    env.metric("green_area", r.total, "m2")
    env.metric("green_share", r.total / env.area.m2 * 100, "pct")
    env.metric("park_area", r.parks, "m2")
    env.metric("park_count", r.n, "count", "observed")
    rows = env.q(f"""select coalesce(name, '') name, category, hypothetical, ST_Area(ST_Intersection(geom, {AREA})) a from eff
                     where ST_Dimension(geom) = 2 order by a desc limit 12""").all()
    env.table("largest_green", [("name", "text"), ("category", "category"), ("area", "m2")], [[r.name or None, r.category, r.a] for r in rows if r.a > 0])
    if env.load("eff_tree", ["tree"]):
        env.metric("tree_count", env.q(f"select count(*) from eff_tree where ST_Intersects(geom, {AREA})").scalar_one(), "count", "observed")
    env.limit("green_mapped_only")
    found = people.residents(env.db, env.state)
    if found is None:
        env.limit("no_population_data")
    elif (living := float(core.buildings(env).people.sum() if len(found.ids) else 0)) > 0:
        env.metric("people_total", round(living), "count", "estimated")
        env.metric("green_per_person", r.total / living, "m2", "estimated")
        env.metric("park_per_person", r.parks / living, "m2", "estimated")
    shapes = env.q(f"""select category, name, hypothetical, ST_AsBinary(ST_SimplifyPreserveTopology(ST_Intersection(geom, {AREA}), 0.5)) g from eff
                       where ST_Dimension(geom) = 2 order by ST_Area(geom) desc limit 4000""").all()
    env.geo = collection([feature(env.lonlat(shapely.from_wkb(r.g)), value=r.category, name=r.name, hypothetical=r.hypothetical) for r in shapes],
                         "value", "category", unit="category", title="green_area")


def _category_mapped(env: Env, categories: list[str]) -> bool:
    """True when the workspace has data of the category or service at all, so an empty area is a real zero."""
    asked = [(b, k) for c in categories for b, kinds in [effective.SERVICES.get(c, (c, ("*",)))] for k in kinds]
    return env.q("""select exists(select 1 from features f join unnest(cast(:c as text[]), cast(:k as text[])) w(category, kind) on w.category = f.category and (w.kind = '*' or w.kind = coalesce(f.kind, ''))
                    where f.version_id = any(cast(:v as uuid[])))""", v=list(env.state.versions.values()), c=[b for b, _ in asked], k=[k or "" for _, k in asked]).scalar_one()


class DistributionParams(Params):
    category: str = Field("building", pattern="^[a-z_]{3,30}$")
    cell_m: float = Field(150, ge=50, le=1000)


def spatial_distribution(env: Env, p: DistributionParams) -> None:
    env.need("eff", [p.category])
    pts = np.array(env.q(f"""select ST_X(c), ST_Y(c) from (select ST_PointOnSurface(geom) c, id from eff) s
                             where ST_Intersects(c, {AREA}) order by id""").all(), dtype=float).reshape(-1, 2)
    grid = hex_grid(env, p.cell_m)
    idx = grid.index(pts)
    counts = np.bincount(idx[idx >= 0], minlength=len(grid.cells))
    n = len(pts)
    env.metric("object_count", n, "count", "observed", category=p.category)
    env.metric("objects_per_km2", n / env.area.m2 * 1e6, "per_km2", category=p.category)
    env.metric("cells_empty_share", float((counts == 0).mean() * 100), "pct")
    top = np.sort(counts)[::-1][: max(1, len(counts) // 10)].sum()
    env.metric("top_decile_share", top / n * 100 if n else None, "pct")
    # Clark–Evans nearest neighbour index. A verdict is given only for 30 or more objects and |z| > 1.96.
    if n >= 30:
        d = core.network.cKDTree(pts).query(pts, k=2)[0][:, 1]
        density = n / env.area.m2
        expected = 0.5 / np.sqrt(density)
        z = (d.mean() - expected) / (0.26136 / np.sqrt(n * density))
        env.metric("nearest_neighbour_distance", d.mean(), "m")
        env.metric("nearest_neighbour_index", d.mean() / expected, "ratio")
        env.metric("nearest_neighbour_z", z, "ratio")
        env.metric("pattern", "clustered" if z < -1.96 else "dispersed" if z > 1.96 else "random", "pattern")
        env.limit("nni_no_edge_correction")
    else:
        env.limit("sample_too_small", n=n)
    env.geo = collection([feature(env.lonlat(c), value=int(v)) for c, v in zip(grid.cells, counts)], "value", "count", unit="count", title="object_count", cell_m=grid.edge_m)
