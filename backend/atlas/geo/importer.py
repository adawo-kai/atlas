"""Reads uploaded files into geometry + attributes. Uploaded content is untrusted.

GeoJSON, CSV and KML are parsed here; GeoPackage and Shapefile go through GDAL (pyogrio) only after their signature is
checked, so an upload can never choose another GDAL driver (VRT, for example, can point at other files or URLs).
Every record leaves the reader either as a Record or as a Problem; nothing is dropped silently.
"""
import csv
import io
import json
import math
import re
import tempfile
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


def _gpkg(path, srid, workdir):
    import pyogrio
    target = workdir / "data.gpkg"
    target.write_bytes(path.read_bytes())  # GDAL may write next to a GeoPackage, so it gets a private copy
    try:
        layers = [name for name, geom_type in pyogrio.list_layers(target) if geom_type is not None]
        if not layers:
            raise ImportFailed("no_geometry", "The GeoPackage has no layer with geometry")
        info = pyogrio.read_info(target, layer=layers[0])
    except ImportFailed:
        raise
    except Exception:
        raise ImportFailed("gpkg_invalid", "The GeoPackage could not be read") from None
    notices = [Problem(None, "other_layers_skipped", ", ".join(map(str, layers[1:6])), "notice")] if len(layers) > 1 else []
    if srid is None:
        srid = crs.srid_from_wkt(info["crs"]) if info.get("crs") else None
        if srid is None:
            raise ImportFailed("crs_unknown", "The coordinate system is not stated in the file. Enter its EPSG code")
    return Source("gpkg", srid, _gdal_rows(target, layers[0]), notices)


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


def _same_dimension(fixed: BaseGeometry, original: BaseGeometry) -> BaseGeometry | None:
    """make_valid may return a mix of types; keep the parts with the dimension of the original."""
    dim = shapely.get_dimensions(original)
    parts = [p for p in shapely.get_parts(shapely.get_parts(fixed)).tolist() if shapely.get_dimensions(p) == dim and not p.is_empty]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {0: MultiPoint, 1: MultiLineString, 2: MultiPolygon}[dim](parts)


def read_records(source: Source) -> Iterator[Record | Problem]:
    cap = settings().max_vertices_per_feature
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
            g = _same_dimension(shapely.make_valid(g), g)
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
        return _AMENITY[p["amenity"]], p["amenity"]
    if p.get("tourism") == "museum":
        return "public_facility", "museum"
    if p.get("highway") == "bus_stop" or p.get("public_transport") == "platform":
        return "transit_stop", "bus_stop" if p.get("highway") == "bus_stop" else "platform"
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
    return "custom", None


def display_name(props: dict) -> str | None:
    lower = {k.lower(): v for k, v in props.items()}
    for key in ("name", "title", "name:en", "name_en", "название", "наименование"):
        if lower.get(key):
            return str(lower[key])[:300]
    return None


def private_dir():
    return tempfile.TemporaryDirectory(prefix="atlas-", ignore_cleanup_errors=True)
