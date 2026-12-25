"""Files of every format, and files made to do harm."""
import io
import json
import sqlite3
import zipfile

import numpy as np
import pytest
import shapely

from atlas.geo import importer


def read(tmp_path, name, content, srid=None):
    p = tmp_path / "upload"
    p.write_bytes(content if isinstance(content, bytes) else content.encode())
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    s = importer.open_source(p, name, srid, work)
    rows = list(importer.read_records(s))
    return s, [r for r in rows if isinstance(r, importer.Record)], [r for r in rows if isinstance(r, importer.Problem)]


def fc(*features):
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


def f(geometry, **props):
    return {"type": "Feature", "properties": props, "geometry": geometry}


POINT = {"type": "Point", "coordinates": [74.6, 42.87]}


def test_geojson_keeps_good_records_and_explains_bad_ones(tmp_path):
    bow = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    _, good, bad = read(tmp_path, "a.geojson", fc(
        f(POINT, name="ok"), f(None), f({"type": "Point", "coordinates": [500, 10]}), f({"type": "Point", "coordinates": ["x", 1]}), f(bow), {"nonsense": 1}, 5,
        f({"type": "GeometryCollection", "geometries": [POINT, {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}]})))
    assert [r.props.get("name") for r in good] == ["ok", None]
    assert good[1].repaired and good[1].geom.is_valid
    assert [p.code for p in bad] == ["geometry_missing", "coordinates_out_of_range", "geometry_unreadable", "geometry_missing", "geometry_missing", "geometry_mixed"]
    assert len(good) + len(bad) == 8  # nothing disappears


def test_geojson_with_another_crs(tmp_path):
    x, y = shapely.get_coordinates(shapely.from_wkt("POINT(465000 4746000)"))[0]
    s, good, _ = read(tmp_path, "a.json", json.dumps({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::32643"}}, "features": [f({"type": "Point", "coordinates": [x, y]})]}))
    assert s.srid == 32643
    assert good[0].geom.x == pytest.approx(74.572, abs=0.01)


@pytest.mark.parametrize("nan", ["NaN", "Infinity", "1e999"])
def test_geojson_refuses_infinite_coordinates(tmp_path, nan):
    _, good, bad = read(tmp_path, "a.geojson", '{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[' + nan + ",1]}}")
    assert not good and len(bad) == 1


def test_csv_points_with_decimal_commas_and_cyrillic(tmp_path):
    _, good, bad = read(tmp_path, "a.csv", "имя;широта;долгота\nШкола;42,87;74,6\nПлохо;x;y\n".encode("cp1251"))
    assert good[0].props == {"имя": "Школа"} and good[0].geom.equals(shapely.Point(74.6, 42.87))
    assert bad[0].row == 3


def test_csv_wkt(tmp_path):
    _, good, _ = read(tmp_path, "a.csv", 'id,wkt\n7,"LINESTRING(74 42, 75 43)"\n')
    assert good[0].geom.geom_type == "LineString" and good[0].ref == "7"


def test_csv_without_coordinates(tmp_path):
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, "a.csv", "a,b\n1,2\n")
    assert e.value.code == "csv_columns"


KML = '<?xml version="1.0"?>{dtd}<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>{name}</name><Point><coordinates>74.6,42.87,0</coordinates></Point></Placemark></Document></kml>'


def test_kml(tmp_path):
    _, good, _ = read(tmp_path, "a.kml", KML.format(dtd="", name="Stop"))
    assert good[0].props["name"] == "Stop"


@pytest.mark.parametrize("dtd", ['<!DOCTYPE k [<!ENTITY x SYSTEM "file:///etc/passwd">]>', '<!DOCTYPE k [<!ENTITY a "aaaa"><!ENTITY x "&a;&a;&a;">]>'])
def test_kml_with_entities_is_refused(tmp_path, dtd):
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, "a.kml", KML.format(dtd=dtd, name="&x;"))
    assert e.value.code == "kml_invalid"


def write_gdal(path, driver, crs="EPSG:32643"):
    from pyogrio import raw
    geometry = np.array([shapely.to_wkb(shapely.box(465000, 4746000, 465100, 4746100))], dtype=object)
    raw.write(str(path), geometry=geometry, field_data=[np.array(["Парк"], dtype=object)], fields=["name"], geometry_type="Polygon", crs=crs, driver=driver, encoding="UTF-8")


def zipped(folder, **extra):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in folder.glob("city.*"):
            z.write(p, p.name)
        for n, b in extra.items():
            z.writestr(n, b)
    return out.getvalue()


def test_shapefile(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_gdal(src / "city.shp", "ESRI Shapefile")
    s, good, _ = read(tmp_path, "a.zip", zipped(src))
    assert s.format == "shapefile" and s.srid == 32643
    assert good[0].props["name"] == "Парк" and 74 < good[0].geom.centroid.x < 75


def test_shapefile_without_projection_asks_for_it(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_gdal(src / "city.shp", "ESRI Shapefile")
    (src / "city.prj").unlink()
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, "a.zip", zipped(src))
    assert e.value.code == "crs_unknown"
    assert read(tmp_path, "a.zip", zipped(src), 32643)[1]


def test_geopackage(tmp_path):
    write_gdal(tmp_path / "x.gpkg", "GPKG")
    s, good, _ = read(tmp_path, "a.gpkg", (tmp_path / "x.gpkg").read_bytes())
    assert s.format == "gpkg" and len(good) == 1


def test_zip_paths_cannot_leave_the_folder(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for ext in ("shp", "shx", "dbf"):
            z.writestr(f"../../evil.{ext}", b"\x00\x00\x27\x0a" + b"\0" * 200)
    with pytest.raises(importer.ImportFailed):
        read(tmp_path, "a.zip", out.getvalue())
    assert not list(tmp_path.parent.rglob("evil*"))


def test_zip_bomb(tmp_path, monkeypatch):
    from atlas.config import settings
    monkeypatch.setattr(settings(), "max_unzipped_mb", 1)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.shp", b"\0" * (5 << 20))
        z.writestr("a.shx", b"")
        z.writestr("a.dbf", b"")
    assert len(out.getvalue()) < 50_000
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, "a.zip", out.getvalue())
    assert e.value.code == "zip_too_big"


@pytest.mark.parametrize("name", ["a.vrt", "a.geojson", "a.kml", "a.shp", "a.gpkg"])
def test_gdal_virtual_format_is_never_opened(tmp_path, name):
    vrt = '<OGRVRTDataSource><OGRVRTLayer name="x"><SrcDataSource>/etc/passwd</SrcDataSource></OGRVRTLayer></OGRVRTDataSource>'
    with pytest.raises(importer.ImportFailed):
        _, good, _ = read(tmp_path, name, vrt)
        if not good:
            raise importer.ImportFailed("nothing", "nothing was read")


def test_plain_sqlite_is_not_a_geopackage(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db")
    db.execute("create table t(a)")
    db.commit()
    db.close()
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, "a.gpkg", (tmp_path / "x.db").read_bytes())
    assert e.value.code == "format_unknown"


@pytest.mark.parametrize(("name", "content"), [("a.geojson", ""), ("a.geojson", "{"), ("a.geojson", "{" * 5 + '"a":' * 3), ("a.geojson", '{"type":"FeatureCollection"}'), ("a.zip", b"PK\x03\x04garbage"), ("a.exe", b"MZ\x90"), ("a.gpkg", b"SQLite format 3\x00" + b"\0" * 52 + b"GPKG" + b"\0" * 500)])
def test_broken_files_fail_with_a_reason(tmp_path, name, content):
    with pytest.raises(importer.ImportFailed) as e:
        read(tmp_path, name, content)
    assert e.value.code and e.value.message


def test_too_many_vertices(tmp_path, monkeypatch):
    from atlas.config import settings
    monkeypatch.setattr(settings(), "max_vertices_per_feature", 100)
    _, good, bad = read(tmp_path, "a.geojson", fc(f(shapely.geometry.mapping(shapely.Point(0, 0).buffer(1, quad_segs=100)))))
    assert not good and bad[0].code == "geometry_too_complex"


@pytest.mark.parametrize(("props", "category"), [
    ({"building": "yes"}, "building"), ({"highway": "residential"}, "road"), ({"highway": "footway"}, "path"), ({"amenity": "school", "building": "yes"}, "school"), ({"leisure": "park"}, "park"),
    ({"landuse": "forest"}, "green"), ({"landuse": "retail"}, "landuse"), ({"natural": "water"}, "water"), ({"foo": "bar"}, "custom")])
def test_classification(props, category):
    assert importer.classify(props)[0] == category
