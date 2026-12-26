"""Turns an uploaded file into a dataset version."""
import json
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path

import shapely
from geoalchemy2.shape import to_shape
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..models import (
    CATEGORIES,
    Dataset,
    DatasetVersion,
    ImportError_,
    Job,
    Layer,
    Workspace,
)
from . import importer

MAX_STORED_ERRORS = 2000
GROUPS = {
    **dict.fromkeys(("building", "landuse", "boundary", "public_facility", "school", "healthcare", "public_space", "population"), "urban"),
    **dict.fromkeys(("road", "path", "transit_stop", "transit_route"), "mobility"), **dict.fromkeys(("park", "green", "water", "tree"), "environment"),
}
# Bottom to top: areas, lines, points.
ORDER = ["population", "landuse", "green", "park", "water", "boundary", "public_space", "building", "road", "path", "custom", "transit_route", "tree", "transit_stop", "public_facility", "healthcare", "school"]
INSERT = text("""insert into features(id, version_id, category, kind, name, source_ref, props, origin, geom, created_by)
    values (gen_random_uuid(), :v, :category, :kind, :name, :ref, cast(:props as jsonb), 'imported', ST_GeomFromWKB(:geom, 4326), :user)""")


def ingest(db: Session, ws: Workspace, dataset: Dataset, path: Path, file_name: str, *, srid: int | None = None, category: str = "auto",
           observed_on: date | None = None, sha256: str | None = None, job: Job | None = None, user_id: uuid.UUID | None = None,
           on_progress: Callable[[str, int], None] = lambda step, pct: None) -> tuple[DatasetVersion, dict]:
    """Read, check and store a file as the next version of the dataset, make it active, add map layers for new categories."""
    if category != "auto" and category not in CATEGORIES:
        raise importer.ImportFailed("category_invalid", "Unknown category")
    version = DatasetVersion(
        dataset_id=dataset.id, observed_on=observed_on, file_name=file_name[:255], file_sha256=sha256, created_by=user_id,
        number=(db.scalar(select(func.max(DatasetVersion.number)).where(DatasetVersion.dataset_id == dataset.id)) or 0) + 1)
    db.add(version)
    db.flush()
    extent = to_shape(ws.extent)
    shapely.prepare(extent)
    issues: Counter = Counter()
    kinds: Counter = Counter()
    geometry_types: Counter = Counter()
    attributes: dict[str, dict] = {}
    bounds = None
    batch, stored, seen, outside = [], 0, 0, 0
    problems: list[importer.Problem] = []
    refs: set[str] = set()

    def log(p: importer.Problem):
        issues[(p.severity, p.code)] += 1
        if len(problems) < MAX_STORED_ERRORS:
            problems.append(p)

    with importer.private_dir() as tmp:
        on_progress("reading", 5)
        source = importer.open_source(path, file_name, srid, Path(tmp))
        version.source_srid = source.srid
        for n in source.notices:
            log(n)
        on_progress("checking", 15)
        for item in importer.read_records(source):
            seen += 1
            if isinstance(item, importer.Problem):
                log(item)
                continue
            if item.repaired:
                log(importer.Problem(item.row, "geometry_repaired", item.repaired, "repaired"))
            cat, kind = importer.classify(item.props) if category == "auto" else (category, importer.classify(item.props)[1])
            if item.ref and item.ref in refs:
                log(importer.Problem(item.row, "duplicate_id", item.ref, "notice"))
                item.ref = None  # a repeated id cannot be used to match objects between versions
            elif item.ref:
                refs.add(item.ref)
            outside += not extent.intersects(item.geom)
            kinds[cat] += 1
            geometry_types[item.geom.geom_type] += 1
            for k, v in item.props.items():
                a = attributes.setdefault(k, {"name": k, "type": type(v).__name__, "filled": 0}) if len(attributes) < 300 or k in attributes else None
                if a:
                    a["filled"] += 1
            b = item.geom.bounds
            bounds = b if bounds is None else (min(bounds[0], b[0]), min(bounds[1], b[1]), max(bounds[2], b[2]), max(bounds[3], b[3]))
            batch.append({"v": version.id, "category": cat, "kind": kind, "name": importer.display_name(item.props), "ref": item.ref,
                          "props": json.dumps(item.props, ensure_ascii=False), "geom": shapely.to_wkb(item.geom), "user": user_id})
            if len(batch) >= 2000:
                db.execute(INSERT, batch)
                stored += len(batch)
                batch = []
                on_progress("storing", min(90, 20 + stored // 1000))
        if batch:
            db.execute(INSERT, batch)
            stored += len(batch)
    rejected = sum(n for (sev, _), n in issues.items() if sev == "rejected")
    if stored == 0:
        failure = importer.ImportFailed("nothing_imported", f"None of the {seen} records could be imported" if seen else "The file has no records")
        failure.problems = problems
        raise failure
    if outside:
        log(importer.Problem(None, "outside_workspace", str(outside), "notice"))
    on_progress("finishing", 95)
    if job is not None:
        store_problems(db, job.id, problems)
    version.feature_count, version.rejected_count = stored, rejected
    version.repaired_count = sum(n for (sev, _), n in issues.items() if sev == "repaired")
    version.geometry_types = [{"type": k, "count": n} for k, n in geometry_types.most_common()]
    version.attributes = sorted(attributes.values(), key=lambda a: -a["filled"])[:100]
    version.bbox = [round(v, 7) for v in bounds]
    newest = db.scalar(select(DatasetVersion.observed_on).where(DatasetVersion.id == dataset.active_version_id)) if dataset.active_version_id else None
    # An older snapshot added later goes to the history and does not replace the current data.
    if not (newest and observed_on and observed_on < newest):
        dataset.active_version_id = version.id
    dataset.category = next(iter(kinds)) if len(kinds) == 1 else "mixed"
    add_layers(db, ws, dataset, list(kinds))
    db.flush()
    db.execute(text("analyze features"))
    summary = {"dataset_id": str(dataset.id), "version_id": str(version.id), "version": version.number, "format": source.format, "srid": source.srid,
               "read": seen, "stored": stored, "rejected": rejected, "repaired": version.repaired_count, "outside_workspace": outside,
               "categories": dict(kinds), "issues": [{"severity": s, "code": c, "count": n} for (s, c), n in issues.most_common()],
               "active": dataset.active_version_id == version.id}
    return version, summary


def store_problems(db: Session, job_id: uuid.UUID, problems: list[importer.Problem]) -> None:
    db.add_all(ImportError_(job_id=job_id, row_number=p.row, severity=p.severity, code=p.code, detail=p.detail[:1000] or None) for p in problems)


def add_layers(db: Session, ws: Workspace, dataset: Dataset, categories: list[str]) -> None:
    have = set(db.scalars(select(Layer.category).where(Layer.dataset_id == dataset.id)))
    for c in categories:
        if c not in have:
            db.add(Layer(workspace_id=ws.id, dataset_id=dataset.id, name=dataset.name, group=GROUPS.get(c, "custom"), category=c, style={},
                         position=ORDER.index(c) * 10 if c in ORDER else 95, visible=c not in ("population", "landuse", "boundary", "transit_stop", "public_facility")))
    db.flush()
