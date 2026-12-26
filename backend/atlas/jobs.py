"""Background work. The queue is the jobs table: a worker takes a row with SKIP LOCKED and holds it by a lease that every
progress report renews. A worker that dies loses the lease and the job is taken again, at most MAX_ATTEMPTS times.

    python -m atlas.jobs        run the worker
"""
import logging
import os
import signal
import sys
import threading
import time
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, or_, select, true, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import backup, events, quality, storage
from .ai import agents
from .analytics import registry
from .config import settings
from .db import session_scope
from .demo.build import fill_demo
from .errors import AtlasError
from .geo.importer import ImportFailed
from .geo.ingest import ingest, store_problems
from .models import (
    AnalysisRun,
    AuditLog,
    BackupRun,
    Conversation,
    Dataset,
    Job,
    Notification,
    Organization,
    QualityReport,
    RateBucket,
    Report,
    SystemEvent,
    TileCache,
    UserSession,
    Workspace,
)
from .reports import build as reports

log = logging.getLogger("atlas.jobs")
MAX_ATTEMPTS = 3
QUICK = ("analysis", "report", "mission")  # one lane runs only these, so that a long import does not hold them up
SHORT = ("analysis", "quality", "correction")  # and one lane of the second worker only these, because a report of a whole city takes minutes
FAILED_UPLOAD_DAYS = 7
BACKUP_RECORD_DAYS = 400
TILE_DAYS = 30


class LeaseLost(Exception):
    pass


def enqueue(db: Session, ws: Workspace, kind: str, payload: dict, user_id: uuid.UUID | None) -> Job:
    job = Job(org_id=ws.org_id, workspace_id=ws.id, kind=kind, payload=payload, created_by=user_id)
    db.add(job)
    db.flush()
    return job


def claim(kinds: tuple[str, ...] | None = None, only: uuid.UUID | None = None) -> tuple[uuid.UUID, int] | None:
    now = datetime.now(UTC)
    with session_scope() as db:
        exhausted = select(Job.id).where(Job.status == "running", Job.leased_until < now, Job.attempts >= MAX_ATTEMPTS)
        for job_id in db.scalars(exhausted.with_for_update(skip_locked=True)).all():
            _mark_failed(db, db.get(Job, job_id), "worker_lost", "The work was interrupted several times")
        q = select(Job).where(or_(Job.status == "queued", (Job.status == "running") & (Job.leased_until < now)))
        if kinds:
            q = q.where(Job.kind.in_(kinds))
        if only:
            q = q.where(Job.id == only)
        job = db.scalars(q.order_by(Job.created_at).limit(1).with_for_update(skip_locked=True)).first()
        if not job:
            return None
        job.status, job.attempts, job.started_at = "running", job.attempts + 1, now
        job.leased_until = now + timedelta(seconds=settings().job_lease_seconds)
        return job.id, job.attempts


def _report_progress(job_id: uuid.UUID, attempt: int, step: str, percent: int) -> None:
    with session_scope() as db:
        held = db.execute(update(Job).where(Job.id == job_id, Job.attempts == attempt, Job.status == "running").values(
            step=step[:40], progress=max(0, min(99, percent)), leased_until=datetime.now(UTC) + timedelta(seconds=settings().job_lease_seconds))).rowcount
    if not held:
        raise LeaseLost


def _notify(db: Session, job: Job, code: str, **data) -> None:
    if job.created_by:
        db.add(Notification(user_id=job.created_by, org_id=job.org_id, workspace_id=job.workspace_id, code=code, data={"job_id": str(job.id), **data}))


def _mark_failed(db: Session, job: Job, code: str, message: str) -> None:
    job.status, job.error_code, job.error, job.finished_at, job.leased_until = "failed", code, message, datetime.now(UTC), None
    for model in (AnalysisRun, Report, QualityReport):
        values = {"status": "failed", "error": message} | ({"error_code": code} if model is AnalysisRun else {})
        db.execute(update(model).where(model.job_id == job.id, model.status.in_(("queued", "running"))).values(**values))
    _notify(db, job, f"{job.kind}_failed", error=message, name=job.payload.get("name"))


# ——— handlers: each returns (result, notification data) and works in one transaction
def _import(db: Session, ws: Workspace, job: Job, progress):
    p = job.payload
    dataset = db.get(Dataset, uuid.UUID(p["dataset_id"]))
    if not dataset or dataset.workspace_id != ws.id:
        raise AtlasError("dataset_deleted", "The dataset was deleted before the import finished")
    _, summary = ingest(db, ws, dataset, storage.open_path(p["file_key"]), p["file_name"], srid=p.get("srid"), category=p.get("category") or "auto",
                        observed_on=date.fromisoformat(p["observed_on"]) if p.get("observed_on") else None, sha256=p.get("sha256"), job=job, user_id=job.created_by, on_progress=progress)
    db.add(AuditLog(org_id=job.org_id, workspace_id=ws.id, user_id=job.created_by, action="dataset.imported", subject_type="dataset", subject_id=str(dataset.id),
                    data={"name": dataset.name, "stored": summary["stored"], "rejected": summary["rejected"], "version": summary["version"]}))
    if summary["active"]:
        quality.request(db, ws, dataset, job.created_by)  # new data is checked at once; a check changes nothing
    return summary, {"name": dataset.name, "dataset_id": str(dataset.id), "stored": summary["stored"], "rejected": summary["rejected"]}


def _demo(db: Session, ws: Workspace, job: Job, progress):
    fill_demo(db, ws, progress)
    for dataset in db.scalars(select(Dataset).where(Dataset.workspace_id == ws.id, Dataset.active_version_id.is_not(None))):
        quality.request(db, ws, dataset, job.created_by)
    return {"workspace_id": str(ws.id)}, {"name": ws.name}


def _analysis(db: Session, ws: Workspace, job: Job, progress):
    run = db.scalar(select(AnalysisRun).where(AnalysisRun.job_id == job.id))
    if not run:
        raise AtlasError("run_deleted", "The analysis was deleted before it finished")
    progress(run.kind, 20)
    registry.perform(db, ws, run)
    if run.status == "failed":
        raise AtlasError(run.error_code, run.error)
    return {"run_id": str(run.id)}, None  # quick and watched on screen, so no notification


def _report(db: Session, ws: Workspace, job: Job, progress):
    report = db.scalar(select(Report).where(Report.job_id == job.id))
    if not report:
        raise AtlasError("report_deleted", "The report was deleted before it finished")
    reports.build(db, ws, report, progress)
    return {"report_id": str(report.id)}, {"name": report.title, "report_id": str(report.id)}


def _mission(db: Session, ws: Workspace, job: Job, progress):
    out = agents.run_mission(db, ws, job, progress)
    return out, {"name": job.payload["goal"][:120], "report_id": out["report_id"]}


def _quality_report(db: Session, ws: Workspace, job: Job) -> QualityReport:
    report = db.get(QualityReport, uuid.UUID(job.payload["report_id"]))
    if not report or report.workspace_id != ws.id:
        raise AtlasError("dataset_deleted", "The dataset was deleted before the check finished")
    return report


def _quality(db: Session, ws: Workspace, job: Job, progress):
    report = _quality_report(db, ws, job)
    quality.check(db, ws, report, progress)
    return {"report_id": str(report.id)}, None


def _correction(db: Session, ws: Workspace, job: Job, progress):
    report = _quality_report(db, ws, job)
    version, done = quality.fix(db, ws, report, job.payload["codes"], job.created_by, progress)
    dataset = db.get(Dataset, report.dataset_id)
    db.add(AuditLog(org_id=job.org_id, workspace_id=ws.id, user_id=job.created_by, action="dataset.corrected", subject_type="dataset", subject_id=str(dataset.id), data={"name": dataset.name, "version": version.number, **done}))
    fresh = quality.request(db, ws, dataset, job.created_by)
    return {"dataset_id": str(dataset.id), "version": version.number, "report_id": str(fresh.id), **done}, {"name": dataset.name, "dataset_id": str(dataset.id), "version": version.number}


HANDLERS = {"quality": _quality, "correction": _correction, "import": _import, "demo": _demo, "analysis": _analysis, "report": _report, "mission": _mission}


def run_job(job_id: uuid.UUID, attempt: int) -> str:
    upload, problems = None, []
    try:
        with session_scope(settings().analysis_timeout_seconds) as db:
            job = db.get(Job, job_id)
            ws = db.get(Workspace, job.workspace_id)
            upload = job.payload.get("file_key")
            result, notice = HANDLERS[job.kind](db, ws, job, lambda step, pct: _report_progress(job_id, attempt, step, pct))
            held = db.execute(update(Job).where(Job.id == job_id, Job.attempts == attempt, Job.status == "running").values(
                status="succeeded", progress=100, result=result, finished_at=datetime.now(UTC), leased_until=None)).rowcount
            if not held:
                raise LeaseLost  # someone else took the job; everything done here is rolled back
            if notice is not None:
                _notify(db, job, f"{job.kind}_done", **notice)
        if upload:
            storage.delete(upload)  # the data is in the database now, with the checksum of the file
        return "succeeded"
    except LeaseLost:
        log.warning("job %s: lease lost", job_id)
        return "lost"
    except (AtlasError, ImportFailed) as e:
        code, message, retry = e.code, e.message, False
        problems = getattr(e, "problems", [])
    except OperationalError as e:
        canceled = "statement timeout" in str(e)
        code, message, retry = ("too_long", "The calculation took too long. Choose a smaller area.", False) if canceled else ("database_unavailable", "The database was unavailable", True)
        log.warning("job %s: %s", job_id, code)
    except Exception:
        log.exception("job %s failed", job_id)
        code, message, retry = "internal_error", "An unexpected error. It is written to the server log.", False
        events.record("job_error", job_id=str(job_id), error=type(sys.exception()).__name__)
    with session_scope() as db:
        job = db.scalar(select(Job).where(Job.id == job_id, Job.attempts == attempt).with_for_update())
        if job and job.status == "running":
            if retry and attempt < MAX_ATTEMPTS:
                job.status, job.leased_until, job.step = "queued", None, None
                return "requeued"
            _mark_failed(db, job, code, message)
            store_problems(db, job.id, problems)
    return "failed"


def run_pending_jobs(kinds: tuple[str, ...] | None = None, limit: int = 100) -> int:
    """Work until the queue is empty. Used by tests and by the command line tools."""
    done = 0
    while done < limit and (claimed := claim(kinds)):
        run_job(*claimed)
        done += 1
    return done


def clean_up() -> None:
    """Remove what is past its time: expired sessions, rate counters, old map tiles, old jobs, conversations and audit records, uploads of failed imports."""
    now = datetime.now(UTC)
    with session_scope() as db:
        db.execute(delete(UserSession).where(UserSession.expires_at < now))
        db.execute(delete(RateBucket).where(RateBucket.window < now - timedelta(days=1)))
        db.execute(delete(SystemEvent).where(SystemEvent.created_at < now - timedelta(days=events.KEEP_DAYS)))
        db.execute(delete(TileCache).where(TileCache.created_at < now - timedelta(days=TILE_DAYS)))
        good = backup.last_good(db)
        db.execute(delete(BackupRun).where(BackupRun.started_at < now - timedelta(days=BACKUP_RECORD_DAYS), BackupRun.id != good.id if good else true()))
        stale = select(Job).where(Job.kind == "import", Job.status == "failed", Job.finished_at < now - timedelta(days=FAILED_UPLOAD_DAYS), Job.payload.has_key("file_key"))
        for job in db.scalars(stale):
            storage.delete(job.payload["file_key"])
            job.payload = {k: v for k, v in job.payload.items() if k != "file_key"}
        for org in db.scalars(select(Organization)):
            limit = now - timedelta(days=org.retention_days)
            db.execute(delete(Job).where(Job.org_id == org.id, Job.finished_at < limit))
            db.execute(delete(AuditLog).where(AuditLog.org_id == org.id, AuditLog.created_at < limit))
            db.execute(delete(Conversation).where(Conversation.updated_at < limit, Conversation.workspace_id.in_(select(Workspace.id).where(Workspace.org_id == org.id))))


def _backup() -> None:
    try:
        backup.auto()
    except Exception as e:  # recorded and told to the owners by backup.py
        log.error("automatic backup: %s", e if isinstance(e, backup.BackupError) else type(e).__name__)


def _lane(kinds, stop: threading.Event) -> None:
    pause = 0.25
    while not stop.is_set():
        try:
            claimed = claim(kinds)
            if claimed:
                log.info("job %s: %s", claimed[0], run_job(*claimed))
                pause = 0.25
                continue
        except Exception:
            log.exception("worker lane error")
            pause = 5
        stop.wait(pause)
        pause = min(1.0, pause * 1.2)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: stop.set())
    lanes = [threading.Thread(target=_lane, args=(kinds, stop), daemon=True) for kinds in (None, SHORT if settings().worker_helper else QUICK)]
    for t in lanes:
        t.start()
    log.info("worker started, pid %s", os.getpid())
    next_cleanup = 0.0
    while not stop.is_set():
        if not settings().worker_helper and time.monotonic() >= next_cleanup:
            try:
                clean_up()
            except Exception:
                log.exception("clean up failed")
            threading.Thread(target=_backup, daemon=True).start()
            next_cleanup = time.monotonic() + 3600
        stop.wait(1)
    log.info("stopping, waiting for running jobs")
    for t in lanes:
        t.join(timeout=30)


if __name__ == "__main__":
    main()
