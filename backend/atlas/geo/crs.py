"""Coordinate systems.

Storage: EPSG:4326 (longitude, latitude). Measurement: the UTM zone of the workspace centre, because lengths and areas in
degrees or Web Mercator are wrong. Inside a zone UTM scale error is at most 0.04 % at the central meridian and grows to
about 0.1 % at the zone edge, which is why a workspace is limited in size.
"""
import math
from functools import lru_cache

import shapely
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely.geometry.base import BaseGeometry

MAX_EXTENT_KM = 150


def metric_srid_for(lon: float, lat: float) -> int:
    if not (-80 <= lat <= 84):
        raise ValueError("UTM covers latitudes from 80°S to 84°N")
    zone = min(int((lon + 180) // 6) + 1, 60)
    if 56 <= lat < 64 and 3 <= lon < 12:  # south-west Norway
        zone = 32
    if lat >= 72 and 0 <= lon < 42:  # Svalbard
        zone = 31 if lon < 9 else 33 if lon < 21 else 35 if lon < 33 else 37
    return (32600 if lat >= 0 else 32700) + zone


@lru_cache(maxsize=64)
def _transformer(source: int, target: int) -> Transformer:
    return Transformer.from_crs(source, target, always_xy=True)


def transform(geom: BaseGeometry, source: int, target: int) -> BaseGeometry:
    if source == target:
        return geom
    return shapely.transform(geom, _transformer(source, target).transform, interleaved=False)


@lru_cache(maxsize=256)
def valid_srid(srid: int) -> bool:
    try:
        crs = CRS.from_epsg(srid)
        return crs.is_geographic or crs.is_projected
    except CRSError:
        return False


def srid_from_wkt(wkt: str) -> int | None:
    """EPSG code of a .prj file, or None when it cannot be identified with confidence."""
    try:
        return CRS.from_user_input(wkt).to_epsg(min_confidence=70)
    except CRSError:
        return None


def extent_size_km(west: float, south: float, east: float, north: float) -> tuple[float, float]:
    mid = math.radians((south + north) / 2)
    return (east - west) * 111.32 * math.cos(mid), (north - south) * 110.57
