"""Data Quality Center: checks of one version of a dataset, and corrections of it.

A check only reads. A correction never touches the version it is made from: it writes a new version of the dataset, so that going back is choosing the
earlier version again. Every rule is one SQL query that names the objects it finds; what a rule means and what its correction does is worded in texts.py.
"""
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from .errors import AtlasError
from .geo.effective import follow_objects
from .models import Dataset, DatasetVersion, QualityIssue, QualityReport, Workspace

RULES = "1"  # raised when the rules change, because then two reports cannot be compared
KEEP = 1000  # objects of one kind that are stored by name; the number found is always exact
NAMED = ("park", "school", "healthcare", "public_facility", "boundary")
GROUPS = {  # rule: (group, severity)
    "empty_geometry": ("geometry", "error"), "wrong_shape": ("geometry", "warning"), "tiny": ("geometry", "warning"), "huge": ("geometry", "warning"), "overlapping_buildings": ("geometry", "warning"),
    "same_geometry": ("duplicates", "warning"), "repeated_ref": ("duplicates", "warning"),
    "swapped_coordinates": ("position", "error"), "outside_workspace": ("position", "warning"),
    "no_ref": ("identity", "info"), "no_name": ("attributes", "info"), "untidy_name": ("attributes", "warning"), "garbled_text": ("attributes", "warning"), "unreadable_levels": ("attributes", "warning"), "no_attributes": ("attributes", "info"),
    "no_date": ("source", "warning"), "old_data": ("source", "info"), "no_license": ("source", "warning"), "no_provider": ("source", "warning"), "crs_assumed": ("source", "info"), "rejected_records": ("source", "warning"), "repaired_records": ("source", "info"),
}
FIXES = ("empty_geometry", "same_geometry", "swapped_coordinates", "outside_workspace", "untidy_name")
OLD_YEARS, HISTORY = 3, 30  # reports kept for one dataset

# Every query gives feature_id and detail. :v is the version, :ws the workspace, :srid its metric projection.
_EXTENT = "(select extent from workspaces where id = :ws)"
_GARBLED = "'(\ufffd|Ð[^ ]|Ã[^ ]|\\?{3,})'"
SQL = {
    "empty_geometry": "select id, null from features where version_id = :v and ST_IsEmpty(geom)",
    "wrong_shape": """select id, category || ': ' || GeometryType(geom) from features where version_id = :v and not ST_IsEmpty(geom) and (
        (category in ('road', 'path') and ST_Dimension(geom) = 0) or (category in ('building', 'park', 'green', 'landuse', 'boundary') and ST_Dimension(geom) = 1) or (category in ('landuse', 'boundary') and ST_Dimension(geom) = 0))""",
    "tiny": """select id, round(size::numeric, 2)::text from (select id, ST_Dimension(geom) as d, case ST_Dimension(geom) when 2 then ST_Area(ST_Transform(geom, :srid)) when 1 then ST_Length(ST_Transform(geom, :srid)) end as size
        from features where version_id = :v and ST_Dimension(geom) > 0) x where (d = 2 and size < 2) or (d = 1 and size < 0.5)""",
    "huge": "select id, round(ST_Area(ST_Transform(geom, :srid)))::text from features where version_id = :v and category = 'building' and ST_Dimension(geom) = 2 and ST_Area(ST_Transform(geom, :srid)) > 150000",
    # "is true" keeps the index of the ids out of the plan: with 150,000 real buildings the database read it again for every one of them.
    "overlapping_buildings": """select b.id, a.id::text from features a join features b on b.version_id = :v and b.category = 'building' and (b.id > a.id) is true and ST_Intersects(a.geom, b.geom)
        where a.version_id = :v and a.category = 'building' and ST_Dimension(a.geom) = 2 and ST_Dimension(b.geom) = 2 and not ST_Equals(a.geom, b.geom)
          and ST_Area(ST_Intersection(a.geom, b.geom)) > 0.5 * least(ST_Area(a.geom), ST_Area(b.geom))""",
    # The first object of the same kind and shape stays, the others are the repeats.
    "same_geometry": """select id, first::text from (select id, first_value(id) over w as first, row_number() over w as n from features where version_id = :v and not ST_IsEmpty(geom)
        window w as (partition by category, md5(ST_AsBinary(ST_Normalize(geom))) order by (name is null), source_ref nulls last, id)) x where n > 1""",
    "repeated_ref": "select id, source_ref from (select id, source_ref, count(*) over (partition by source_ref) as n from features where version_id = :v and source_ref is not null) x where n > 1",
    "swapped_coordinates": f"select id, null from features where version_id = :v and not ST_IsEmpty(geom) and not ST_Intersects(geom, {_EXTENT}) and ST_XMax(geom) <= 90 and ST_XMin(geom) >= -90 and ST_Intersects(ST_FlipCoordinates(geom), {_EXTENT})",
    "outside_workspace": f"""select id, null from features where version_id = :v and not ST_IsEmpty(geom) and not ST_Intersects(geom, {_EXTENT})
        and not (ST_XMax(geom) <= 90 and ST_XMin(geom) >= -90 and ST_Intersects(ST_FlipCoordinates(geom), {_EXTENT}))""",
    "no_ref": "select id, null from features where version_id = :v and source_ref is null and origin = 'imported'",
    "no_name": f"select id, category from features where version_id = :v and coalesce(btrim(name), '') = '' and category in {NAMED}",
    "untidy_name": r"select id, name from features where version_id = :v and name is not null and name <> btrim(regexp_replace(name, '\s+', ' ', 'g'))",
    "garbled_text": f"select id, name from features where version_id = :v and name ~ {_GARBLED}",
    "unreadable_levels": r"select id, props->>'building:levels' from features where version_id = :v and props ? 'building:levels' and not (props->>'building:levels' ~ '^\s*\d{1,3}([.,]\d+)?\s*$')",
    "no_attributes": "select id, null from features where version_id = :v and origin = 'imported' and name is null and kind is null and props = '{}'::jsonb",
}


def _source(ds: Dataset, v: DatasetVersion) -> dict[str, tuple[int, str | None]]:
    """What is known about the whole version: where it comes from and what the import did."""
    out: dict[str, tuple[int, str | None]] = {}
    if not v.observed_on and ds.origin == "imported":
        out["no_date"] = (1, None)
    elif v.observed_on and (date.today() - v.observed_on).days > 365 * OLD_YEARS:
        out["old_data"] = (1, v.observed_on.isoformat())
    if ds.origin == "imported":
        if not ds.license:
            out["no_license"] = (1, None)
        if not ds.provider:
            out["no_provider"] = (1, None)
        if v.file_name and not v.source_srid:
            out["crs_assumed"] = (1, None)
    if v.rejected_count:
        out["rejected_records"] = (v.rejected_count, None)
    if v.repaired_count:
        out["repaired_records"] = (v.repaired_count, None)
    return out


def check(db: Session, ws: Workspace, report: QualityReport, progress=lambda step, pct: None) -> None:
    ds = db.get(Dataset, report.dataset_id)
    # A version of drawn objects is replaced with every drawing. A check that waited meanwhile looks at the present one.
    v = db.get(DatasetVersion, report.version_id or ds.active_version_id)
    report.version_id, report.version_number = v.id, v.number
    args = {"v": v.id, "ws": ws.id, "srid": ws.metric_srid}
    total = db.scalar(text("select count(*) from features where version_id = :v"), args)
    db.execute(text("create temp table if not exists q_found (code text, feature_id uuid, detail text) on commit drop"))
    db.execute(text("truncate q_found"))
    found: dict[str, int] = {}
    for i, (code, sql) in enumerate(SQL.items()):
        progress(code, 5 + 85 * i // len(SQL))
        found[code] = db.execute(text(f"insert into q_found select '{code}', * from ({sql}) q(feature_id, detail)"), args).rowcount
    db.execute(text("""insert into quality_issues(report_id, code, feature_id, detail) select :r, code, feature_id, left(detail, 300)
        from (select *, row_number() over (partition by code order by feature_id) as n from q_found) x where n <= :keep"""), {"r": report.id, "keep": KEEP})
    weighty = [c for c, (_, sev) in GROUPS.items() if sev != "info"]
    marked = db.scalar(text("select count(distinct feature_id) from q_found where code = any(:c)"), {"c": weighty})
    source = _source(ds, v)
    db.add_all(QualityIssue(report_id=report.id, code=c, detail=d) for c, (_, d) in source.items())
    shapes = db.execute(text("select GeometryType(geom), count(*) from features where version_id = :v group by 1 order by 2 desc"), args).all()
    kinds = db.execute(text("select category, count(*), count(name), count(*) filter (where kind is not null), count(source_ref) from features where version_id = :v group by 1 order by 2 desc"), args).all()
    share = lambda n, of: round(100 * n / of, 1) if of else None  # noqa: E731
    cover = db.scalar(text(f"select ST_Area(ST_Intersection(ST_SetSRID(ST_Extent(geom)::geometry, 4326), {_EXTENT})) / nullif(ST_Area({_EXTENT}), 0) from features where version_id = :v and ST_Intersects(geom, {_EXTENT})"),
                      args) if total else None
    report.summary = {
        "issues": [{"code": c, "group": GROUPS[c][0], "severity": GROUPS[c][1], "count": n, "share": share(n, total) if c in SQL else None, "stored": min(n, KEEP) if c in SQL else 0, "fix": c in FIXES and ds.origin == "imported"}
                   for c, n in [*((c, n) for c, n in found.items() if n), *((c, n) for c, (n, _) in source.items())]],
        "objects": total, "objects_without_remarks": total - marked, "clean_share": share(total - marked, total),
        "shapes": [{"type": s, "count": n} for s, n in shapes],
        "categories": [{"category": c, "count": n, "named": share(a, n), "typed": share(k, n), "identified": share(r, n)} for c, n, a, k, r in kinds],
        "facts": {"srid": v.source_srid, "observed_on": v.observed_on.isoformat() if v.observed_on else None, "file_name": v.file_name, "extent_share": round(min(1.0, float(cover)) * 100, 1) if cover is not None else None},
    }
    report.objects, report.clean, report.rules = total, total - marked, RULES
    report.errors = sum(x["count"] for x in report.summary["issues"] if x["severity"] == "error")
    report.warnings = sum(x["count"] for x in report.summary["issues"] if x["severity"] == "warning")
    report.status, report.finished_at = "succeeded", datetime.now(UTC)


def fix(db: Session, ws: Workspace, report: QualityReport, codes: list[str], user_id: uuid.UUID | None, progress=lambda step, pct: None) -> tuple[DatasetVersion, dict]:
    """Write a corrected copy of the version as the next version of the dataset and make it the active one."""
    ds = db.scalar(select(Dataset).where(Dataset.id == report.dataset_id).with_for_update())
    if ds.active_version_id != report.version_id:
        raise AtlasError("report_outdated", "The dataset has another active version now. Check it again.", 409)
    old = db.get(DatasetVersion, report.version_id)
    args = {"v": old.id, "ws": ws.id, "srid": ws.metric_srid}
    progress("finding", 10)
    drop = [SQL[c] for c in ("empty_geometry", "same_geometry", "outside_workspace") if c in codes]
    db.execute(text("create temp table if not exists q_drop (id uuid primary key) on commit drop"))
    db.execute(text("truncate q_drop"))
    for sql in drop:
        db.execute(text(f"insert into q_drop select feature_id from ({sql}) q(feature_id, detail) on conflict do nothing"), args)
    removed = db.scalar(text("select count(*) from q_drop"))
    if removed == old.feature_count:
        raise AtlasError("nothing_left", "The correction would remove every object", 422)
    geom, moved = "f.geom", 0
    if "swapped_coordinates" in codes:
        geom = f"case when f.id in (select feature_id from ({SQL['swapped_coordinates']}) q(feature_id, detail)) then ST_FlipCoordinates(f.geom) else f.geom end"
        moved = db.scalar(text(f"select count(*) from ({SQL['swapped_coordinates']}) q"), args)
    name, tidied = "f.name", 0
    if "untidy_name" in codes:
        name = r"nullif(btrim(regexp_replace(f.name, '\s+', ' ', 'g')), '')"
        tidied = db.scalar(text(f"select count(*) from ({SQL['untidy_name']}) q(feature_id, detail) where feature_id not in (select id from q_drop)"), args)
    if not (removed or moved or tidied):
        raise AtlasError("nothing_to_fix", "There is nothing to correct", 409)
    new = DatasetVersion(dataset_id=ds.id, number=db.scalar(select(func.max(DatasetVersion.number)).where(DatasetVersion.dataset_id == ds.id)) + 1, observed_on=old.observed_on, file_name=old.file_name, source_srid=old.source_srid,
                         rejected_count=old.rejected_count, repaired_count=old.repaired_count, attributes=old.attributes, made_from=old.id, created_by=user_id,
                         corrections={"codes": sorted(codes), "removed": removed, "moved": moved, "renamed": tidied, "report_id": str(report.id)})
    db.add(new)
    db.flush()
    progress("writing", 30)
    new.feature_count = db.execute(text(f"""insert into features(id, copied_from, version_id, category, kind, name, source_ref, props, origin, geom, created_at, created_by)
        select gen_random_uuid(), f.id, :n, f.category, f.kind, {name}, f.source_ref, f.props, f.origin, {geom}, f.created_at, f.created_by from features f where f.version_id = :v and not exists (select 1 from q_drop d where d.id = f.id)"""),
                                   args | {"n": new.id}).rowcount
    new.geometry_types = [{"type": t, "count": n} for t, n in db.execute(text("select replace(initcap(replace(replace(GeometryType(geom), 'MULTI', 'multi '), 'LINESTRING', 'line string')), ' ', ''), count(*) from features where version_id = :n group by 1 order by 2 desc"), {"n": new.id})]
    box = db.execute(text("select ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) from (select ST_Extent(geom) as e from features where version_id = :n) x"), {"n": new.id}).one()
    new.bbox = [round(x, 7) for x in box]
    ds.active_version_id = new.id
    db.flush()
    follow_objects(db, ws, old.id, new.id)
    db.execute(text("analyze features"))
    return new, new.corrections


def request(db: Session, ws: Workspace, ds: Dataset, user_id: uuid.UUID | None) -> QualityReport:
    """A report that waits for the worker."""
    from .jobs import enqueue
    r = QualityReport(workspace_id=ws.id, dataset_id=ds.id, version_id=ds.active_version_id, version_number=db.get(DatasetVersion, ds.active_version_id).number, created_by=user_id)
    db.add(r)
    db.flush()
    old = select(QualityReport.id).where(QualityReport.dataset_id == ds.id, QualityReport.status.in_(("succeeded", "failed"))).order_by(QualityReport.created_at.desc()).offset(HISTORY)
    db.execute(delete(QualityReport).where(QualityReport.id.in_(old)))
    r.job_id = enqueue(db, ws, "quality", {"name": ds.name, "dataset_id": str(ds.id), "report_id": str(r.id)}, user_id).id
    return r


