"""Reads uploaded files into geometry + attributes. Uploaded content is untrusted.

GeoJSON, CSV, KML and GeoPackage are parsed here. Only a Shapefile goes through GDAL (pyogrio), under fixed file names and
after its signature is checked, so an upload can never choose another GDAL driver (VRT, for example, can point at other
files or URLs). A GeoPackage must not be given to GDAL: it is an SQLite database, and the SQLite inside GDAL has virtual
tables (VirtualText, VirtualOGR) that a crafted file can use to read any other file of the server.
Every record leaves the reader either as a Record or as a Problem; nothing is dropped silently.
"""
import csv
import io
import json
import math
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import shapely
from defusedxml import ElementTree
from shapely import wkt
from shapely.geometry import (
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
    shape,
)
from shapely.geometry.base import BaseGeometry

from ..config import settings
from . import crs

FORMATS = ("geojson", "csv", "kml", "shapefile", "gpkg")


class ImportFailed(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message
        self.problems: list[Problem] = []  # what was found before the failure, shown to the user


@dataclass
class Record:
    row: int
    geom: BaseGeometry
    props: dict
    ref: str | None = None
    repaired: str | None = None


@dataclass
class Problem:
    row: int | None
    code: str
    detail: str = ""
    severity: str = "rejected"


@dataclass
class Source:
    format: str
    srid: int
    rows: Iterator[tuple[int, object, dict, str | None]]
    notices: list[Problem] = field(default_factory=list)


def detect(path: Path, name: str) -> str:
    head = path.open("rb").read(4096)
    if not head.strip():
        raise ImportFailed("file_empty", "The file is empty")
    suffix = Path(name).suffix.lower()
    if head.startswith(b"SQLite format 3\x00"):
        if head[68:72] in (b"GPKG", b"GP10", b"GP11"):
            return "gpkg"
        raise ImportFailed("format_unknown", "This is a SQLite file, but not a GeoPackage")
    if head.startswith(b"PK\x03\x04"):
        return "shapefile"
    text = head.lstrip(b"\xef\xbb\xbf \r\n\t")
    if text.startswith(b"{") and suffix in (".geojson", ".json"):
        return "geojson"
    if text.startswith(b"<") and suffix == ".kml":
        return "kml"
    if suffix in (".csv", ".tsv", ".txt") and b"\x00" not in head:
        return "csv"
    raise ImportFailed("format_unknown", "Supported files: GeoJSON, CSV, KML, zipped Shapefile, GeoPackage")


def open_source(path: Path, name: str, srid: int | None, workdir: Path) -> Source:
    if srid is not None and not crs.valid_srid(srid):
        raise ImportFailed("crs_invalid", f"EPSG:{srid} is not a known coordinate system")
    kind = detect(path, name)
    return {"geojson": _geojson, "csv": _csv, "kml": _kml, "shapefile": _shapefile, "gpkg": _gpkg}[kind](path, srid, workdir)


# ——— readers
def _text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ImportFailed("encoding", "The text is neither UTF-8 nor Windows-1251")


def _geojson(path, srid, _):
    try:
        data = json.loads(_text(path))
    except (json.JSONDecodeError, RecursionError) as e:
        raise ImportFailed("json_invalid", f"The file is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ImportFailed("geojson_invalid", "A GeoJSON file must contain an object")
    notices = []
    named = ((data.get("crs") or {}).get("properties") or {}).get("name") if isinstance(data.get("crs"), dict) else None
    if named and srid is None:
        m = re.search(r"EPSG:+(\d+)$", str(named))
        srid = int(m[1]) if m else 4326 if "CRS84" in str(named) else None
        if srid is None or not crs.valid_srid(srid):
            raise ImportFailed("crs_unknown", "The file names a coordinate system that could not be recognised. Enter its EPSG code")
        notices.append(Problem(None, "crs_from_file", f"EPSG:{srid}", "notice"))
    kind = data.get("type")
    items = data.get("features") if kind == "FeatureCollection" else [data] if kind == "Feature" else [{"type": "Feature", "geometry": data, "properties": {}}] if kind else None
    if not isinstance(items, list):
        raise ImportFailed("geojson_invalid", "No GeoJSON features found")

    def rows():
        for i, f in enumerate(items, 1):
            if not isinstance(f, dict):
                yield i, None, {}, None
                continue
            props = f.get("properties") if isinstance(f.get("properties"), dict) else {}
            ref = f.get("id") if f.get("id") is not None else props.get("@id") or props.get("id")
            yield i, f.get("geometry"), props, None if ref is None else str(ref)
    return Source("geojson", srid or 4326, rows(), notices)


LAT = ("lat", "latitude", "y", "широта", "lat_wgs84")
LON = ("lon", "lng", "long", "longitude", "x", "долгота", "lon_wgs84")
WKT = ("wkt", "geom", "geometry", "the_geom")


def _csv(path, srid, _):
    text = _text(path)
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    csv.field_size_limit(10_000_000)
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    names = {(n or "").strip().lower(): n for n in reader.fieldnames or []}
    lat, lon, geo = (next((names[c] for c in cols if c in names), None) for cols in (LAT, LON, WKT))
    if not (lat and lon) and not geo:
        raise ImportFailed("csv_columns", "Add columns named lat and lon, or a wkt column with the geometry")

    def number(v):
        return float(str(v).strip().replace(",", "."))

    def rows():
        for i, r in enumerate(reader, 2):  # row 1 is the header
            props = {k: v for k, v in r.items() if k and k not in (lat, lon, geo) and v not in (None, "")}
            try:
                g = Point(number(r[lon]), number(r[lat])) if lat and lon else wkt.loads(r[geo])
            except Exception:
                g = None
            yield i, g, props, props.get("id")
    return Source("csv", srid or 4326, rows())


def _kml(path, srid, _):
    if srid not in (None, 4326):
        raise ImportFailed("crs_invalid", "KML is always in EPSG:4326")
    try:
        root = ElementTree.fromstring(path.read_bytes(), forbid_dtd=True)
    except Exception as e:
        raise ImportFailed("kml_invalid", f"The KML file could not be read: {type(e).__name__}") from None
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else el.tag

    def coords(el):
        return [tuple(float(v) for v in c.split(",")[:2]) for c in (el.findtext("coordinates") or "").split()]

    def geometry(el):
        if el.tag == "Point":
            return Point(coords(el)[0])
        if el.tag == "LineString":
            return LineString(coords(el))
        if el.tag == "Polygon":
            rings = [coords(r) for p in ("outerBoundaryIs", "innerBoundaryIs") for r in el.findall(f"{p}/LinearRing")]
            return Polygon(rings[0], rings[1:])
        parts = [geometry(c) for c in el if c.tag in ("Point", "LineString", "Polygon", "MultiGeometry")]
        return shapely.geometrycollections(parts)

    def rows():
        for i, pm in enumerate(root.iter("Placemark"), 1):
            props = {d.get("name"): d.findtext("value") for d in pm.iter("Data") if d.get("name")}
            props |= {d.get("name"): d.text for d in pm.iter("SimpleData") if d.get("name")}
            props |= {k: pm.findtext(k) for k in ("name", "description") if pm.findtext(k)}
            el = next((c for c in pm if c.tag in ("Point", "LineString", "Polygon", "MultiGeometry")), None)
            try:
                g = geometry(el) if el is not None else None
            except (ValueError, IndexError, RecursionError):
                g = None
            yield i, g, props, pm.get("id")
    return Source("kml", 4326, rows())


def _shapefile(path, srid, workdir):
    """Unpacks only the parts of one shapefile, by fixed names, with a limit on the real unpacked size."""
    limit = settings().max_unzipped_mb * 1024 * 1024
    try:
        z = zipfile.ZipFile(path)
        shp = [n for n in z.namelist() if n.lower().endswith(".shp") and "__MACOSX" not in n]
    except zipfile.BadZipFile:
        raise ImportFailed("zip_invalid", "The ZIP archive is damaged") from None
    if len(z.infolist()) > 200:
        raise ImportFailed("zip_too_many_files", "The ZIP archive has too many files")
    if len(shp) != 1:
        raise ImportFailed("shapefile_count", "Put exactly one .shp file and its .dbf, .shx and .prj files into the ZIP archive")
    stem, written = shp[0][:-4], 0
    for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg"):
        member = next((n for n in z.namelist() if n.lower() == (stem + ext).lower()), None)
        if member is None:
            if ext in (".shx", ".dbf"):
                raise ImportFailed("shapefile_parts", f"The {ext} file is missing from the ZIP archive")
            continue
        with z.open(member) as src, open(workdir / f"data{ext}", "wb") as out:
            while chunk := src.read(1 << 20):
                written += len(chunk)
                if written > limit:
                    raise ImportFailed("zip_too_big", "The unpacked archive is larger than allowed")
                out.write(chunk)
    target = workdir / "data.shp"
    if target.open("rb").read(4) != b"\x00\x00\x27\x0a":
        raise ImportFailed("format_unknown", "The .shp file is not a shapefile")
    prj = workdir / "data.prj"
    if srid is None:
        srid = crs.srid_from_wkt(prj.read_text("utf-8", "ignore")) if prj.exists() else None
        if srid is None:
            raise ImportFailed("crs_unknown", "The coordinate system is not stated in the file. Enter its EPSG code")
    return Source("shapefile", srid, _gdal_rows(target, None))


MAX_CELL = 32 * 1024 * 1024  # bytes in one value of a GeoPackage
_ENVELOPE = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def _gpkg_shape(blob) -> BaseGeometry | None:
    """The GeoPackage header (magic, version, flags, srs id, envelope) and then ordinary WKB."""
    if not isinstance(blob, bytes) or len(blob) < 8 or blob[:2] != b"GP":
        return None
    envelope = _ENVELOPE.get(blob[3] >> 1 & 7)
    if envelope is None:
        return None
    try:
        return shapely.from_wkb(blob[8 + envelope:])
    except shapely.errors.GEOSException:
        return None


def _gpkg(path, srid, workdir):
    """Plain tables of the GeoPackage, read with the SQLite of Python: it has no module that opens other files.

    Views, virtual tables and generated columns are never read, so nothing written by the author of the file is executed."""
    target = workdir / "data.gpkg"
    shutil.copyfile(path, target)
    db = sqlite3.connect(f"{target.as_uri()}?mode=ro&immutable=1", uri=True)
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_CELL)
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    db.text_factory = lambda b: b.decode("utf-8", "replace")

    def quoted(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    try:
        db.execute("pragma trusted_schema = off")
        plain = {n for n, sql in db.execute("select name, sql from sqlite_master where type = 'table'") if not re.match(r"\s*create\s+virtual", sql or "", re.I)}
        if not {"gpkg_contents", "gpkg_geometry_columns", "gpkg_spatial_ref_sys"} <= plain:
            raise ImportFailed("gpkg_invalid", "The GeoPackage could not be read")
        layers = [x for x in db.execute("select c.table_name, g.column_name, g.srs_id from gpkg_contents c join gpkg_geometry_columns g on g.table_name = c.table_name "
                                        "where c.data_type = 'features' order by c.rowid limit 1000") if x[0] in plain]
        if not layers:
            raise ImportFailed("no_geometry", "The GeoPackage has no layer with geometry")
        layer, geom, srs = layers[0]
        columns = [c[1] for c in db.execute(f"pragma table_info({quoted(layer)})")]  # generated columns are not in this list
        key = next((c[1] for c in db.execute(f"pragma table_info({quoted(layer)})") if c[5]), None)
        if geom not in columns:
            raise ImportFailed("gpkg_invalid", "The GeoPackage could not be read")
        system = db.execute("select organization, organization_coordsys_id, definition from gpkg_spatial_ref_sys where srs_id = ?", (srs,)).fetchone()
    except ImportFailed:
        db.close()
        raise
    except (sqlite3.Error, ValueError, TypeError, OverflowError):
        db.close()
        raise ImportFailed("gpkg_invalid", "The GeoPackage could not be read") from None
    notices = [Problem(None, "other_layers_skipped", ", ".join(str(x[0]) for x in layers[1:6])[:500], "notice")] if len(layers) > 1 else []
    if srid is None and system:
        org, code, definition = system
        srid = code if str(org).upper() == "EPSG" and isinstance(code, int) and crs.valid_srid(code) else crs.srid_from_wkt(str(definition))
    if srid is None:
        db.close()
        raise ImportFailed("crs_unknown", "The coordinate system is not stated in the file. Enter its EPSG code")
    names = [c for c in columns if c not in (geom, key)][:200]

    def rows():
        try:
            wanted = ", ".join(quoted(c) for c in [geom, *([key] if key else []), *names])
            for i, row in enumerate(db.execute(f"select {wanted} from {quoted(layer)}"), 1):
                values = row[2:] if key else row[1:]
                yield i, _gpkg_shape(row[0]), {n: v for n, v in zip(names, values) if not isinstance(v, bytes)}, str(row[1]) if key else None
        except sqlite3.Error:
            raise ImportFailed("file_unreadable", "The file could not be read, it may be damaged") from None
        finally:
            db.close()
    return Source("gpkg", srid, rows(), notices)


def _gdal_rows(target: Path, layer: str | None, chunk=20_000):
    from pyogrio.raw import read
    start = 0
    while True:
        try:
            meta, fids, wkb, data = read(target, layer=layer, skip_features=start, max_features=chunk, return_fids=True)
        except Exception:
            raise ImportFailed("file_unreadable", "The file could not be read, it may be damaged") from None
        n = 0 if wkb is None else len(wkb)
        for i in range(n):
            props = {str(f): col[i] for f, col in zip(meta["fields"], data)}
            try:
                g = shapely.from_wkb(wkb[i]) if wkb[i] is not None else None
            except shapely.errors.GEOSException:
                g = None
            yield start + i + 1, g, props, str(fids[i])
        if n < chunk:
            return
        start += n


# ——— cleaning
def clean_value(v):
    if isinstance(v, np.generic):
        v = v.item()
    if v is None or isinstance(v, bool | int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict | list):
        v = json.dumps(v, ensure_ascii=False)
    return str(v).replace("\x00", "")[:2000]


def clean_props(props: dict) -> dict:
    out = {}
    for k, v in list(props.items())[:200]:
        v = clean_value(v)
        if v is not None and v != "":
            out[str(k).replace("\x00", "")[:120]] = v
    return out


REPAIR_SECONDS = 60  # for all broken outlines of one file


def _tangled(g: BaseGeometry) -> bool:
    """Whether an outline crosses itself so often that repairing it could take minutes and gigabytes.

    Counts pairs of edges whose boxes meet, in small portions, and stops at the limit."""
    c, ring = shapely.get_coordinates(shapely.get_rings(shapely.get_parts(g)), return_index=True)
    same = ring[:-1] == ring[1:]
    edges = shapely.linestrings(np.stack([c[:-1][same], c[1:][same]], axis=1))
    tree, left = shapely.STRtree(edges), 200_000 + 20 * len(edges)
    for i in range(0, len(edges), 16):
        left -= tree.query(edges[i:i + 16]).shape[1]
        if left < 0:
            return True
    return False


def _same_dimension(fixed: BaseGeometry, original: BaseGeometry) -> BaseGeometry | None:
    """make_valid may return a mix of types; keep the parts with the dimension of the original."""
    dim = shapely.get_dimensions(original)
    parts = [p for p in shapely.get_parts(shapely.get_parts(fixed)).tolist() if shapely.get_dimensions(p) == dim and not p.is_empty]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {0: MultiPoint, 1: MultiLineString, 2: MultiPolygon}[dim](parts)


def read_records(source: Source) -> Iterator[Record | Problem]:
    cap = settings().max_vertices_per_feature
    repairing = 0.0
    for row, raw, props, ref in source.rows:
        if row > settings().max_features_per_import + 1:
            raise ImportFailed("too_many_features", f"The file has more than {settings().max_features_per_import} records. Split it into parts")
        props = clean_props(props)
        if raw is None:
            yield Problem(row, "geometry_missing")
            continue
        try:
            g = shape(raw) if isinstance(raw, dict) else raw
            if g.is_empty:
                yield Problem(row, "geometry_empty")
                continue
            if shapely.get_num_coordinates(g) > cap:
                yield Problem(row, "geometry_too_complex", str(shapely.get_num_coordinates(g)))
                continue
            g = shapely.force_2d(g)
            if not np.isfinite(shapely.get_coordinates(g)).all():
                yield Problem(row, "coordinates_invalid")
                continue
            g = crs.transform(g, source.srid, 4326)
            west, south, east, north = g.bounds
        except Exception as e:
            yield Problem(row, "geometry_unreadable", f"{type(e).__name__}"[:200])
            continue
        if not all(map(math.isfinite, (west, south, east, north))) or west < -180 or east > 180 or south < -90 or north > 90:
            yield Problem(row, "coordinates_out_of_range", f"{west:.5g}, {south:.5g}")
            continue
        note = None
        if not g.is_valid:
            note = shapely.is_valid_reason(g)[:200]
            started = time.monotonic()
            if repairing > REPAIR_SECONDS or (shapely.get_dimensions(g) == 2 and _tangled(g)):
                yield Problem(row, "geometry_too_complex", note)
                continue
            # "structure" is hundreds of times faster on tangled outlines than the default method
            g = _same_dimension(shapely.make_valid(g, method="structure", keep_collapsed=False), g)
            repairing += time.monotonic() - started
            if g is None or not g.is_valid:
                yield Problem(row, "geometry_invalid", note)
                continue
        if g.geom_type == "GeometryCollection":
            yield Problem(row, "geometry_mixed", "A record must hold points, lines or polygons, not a mix")
            continue
        yield Record(row, g, props, ref[:120] if ref else None, note)


# ——— classification of OpenStreetMap-style attributes
_AMENITY = {
    "school": "school", "kindergarten": "school", "university": "school", "college": "school",
    "hospital": "healthcare", "clinic": "healthcare", "doctors": "healthcare", "pharmacy": "healthcare",
    **dict.fromkeys(("library", "police", "fire_station", "post_office", "townhall", "community_centre", "theatre", "arts_centre",
                     "courthouse", "social_facility", "public_building"), "public_facility"),
}
_PATHS = {"footway", "path", "pedestrian", "steps", "cycleway", "track", "bridleway", "corridor", "platform"}
_LEISURE = {"park": "park", "garden": "green", "playground": "public_space", "pitch": "public_space", "common": "public_space"}
_NATURAL = {"water": "water", "wood": "green", "scrub": "green", "grassland": "green", "tree": "tree"}
_GREEN_LANDUSE = {"grass", "forest", "meadow", "village_green", "recreation_ground", "flowerbed"}


def classify(props: dict) -> tuple[str, str | None]:
    """(category, kind) from OpenStreetMap tags; anything else is 'custom'. Nothing is guessed from geometry."""
    p = {k.lower(): str(v).lower() for k, v in props.items()}
    if p.get("amenity") in _AMENITY:
        category = _AMENITY[p["amenity"]]
        if category in ("school", "healthcare") and p.get("atlas:kind"):  # a list of a city can say more than the tags of the map
            return category, p["atlas:kind"][:80]
        # Laboratories and dentists are mapped as clinics as well; nobody who looks for a doctor is served by them.
        return category, p["healthcare"] if category == "healthcare" and p.get("healthcare") in ("laboratory", "dentist") else p["amenity"]
    if p.get("tourism") == "museum":
        return "public_facility", "museum"
    if p.get("highway") == "bus_stop" or p.get("public_transport") == "platform":
        return "transit_stop", "bus_stop" if p.get("highway") == "bus_stop" else "platform"
    if p.get("route") in ("bus", "trolleybus", "minibus", "share_taxi", "tram"):
        return "transit_route", p["route"]
    if p.get("boundary") == "administrative":
        return "boundary", f"admin_level_{p.get('admin_level', '')}".rstrip("_")
    if "building" in p and p["building"] != "no":
        return "building", None if p["building"] == "yes" else p["building"][:80]
    if "highway" in p:
        return ("path" if p["highway"] in _PATHS else "road"), p["highway"][:80]
    if p.get("leisure") in _LEISURE:
        return _LEISURE[p["leisure"]], p["leisure"]
    if p.get("natural") in _NATURAL:
        return _NATURAL[p["natural"]], p["natural"]
    if "waterway" in p:
        return "water", p["waterway"][:80]
    if p.get("place") == "square":
        return "public_space", "square"
    if "landuse" in p:
        return ("green" if p["landuse"] in _GREEN_LANDUSE else "landuse"), p["landuse"][:80]
    return "custom", p.get("atlas:kind", "")[:80] or None


def display_name(props: dict) -> str | None:
    lower = {k.lower(): v for k, v in props.items()}
    for key in ("name", "title", "name:en", "name_en", "название", "наименование"):
        if lower.get(key):
            return str(lower[key])[:300]
    return None


def private_dir():
    return tempfile.TemporaryDirectory(prefix="atlas-", ignore_cleanup_errors=True)
