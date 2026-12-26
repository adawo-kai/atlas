"""Encrypted archives of everything that cannot be made again: the database and the uploaded files.

    python -m atlas.backup create            make an archive now; such archives are never deleted
    python -m atlas.backup auto              make one if the last good one is older than ATLAS_BACKUP_HOURS, then check it (the worker does this every hour)
    python -m atlas.backup check [file]      restore an archive (the newest by default) into a separate database, compare every table and file, remove that database
    python -m atlas.backup list
    python -m atlas.backup export-key <file> save the key of the archives to a file, for a USB stick or a password manager
    python -m atlas.backup restore <file> [--replace]
                                             restore beside the working data; with --replace the restored data takes the place of the working data, which is renamed and kept

An archive is a tar stream (database.dump, files/..., manifest.json) closed piece by piece with AES-256-GCM. The key of each archive is derived from
ATLAS_BACKUP_KEY, the pieces are numbered and the last one is marked, so a changed, shortened or rearranged archive does not open.
"""
import contextlib
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import String, cast, create_engine, func, select, text
from sqlalchemy.engine import URL, make_url

from . import vault
from .config import ROOT, settings
from .db import engine, session_scope
from .models import BackupRun, Membership, Notification

log = logging.getLogger("atlas.backup")
MAGIC, PIECE = b"ATLASBK1", 1 << 20
SKIPPED = {"spatial_ref_sys", "tile_cache"}  # PostGIS brings the first, the second is drawn again
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
LOCK = 727_402_003


class BackupError(Exception):
    """The text is shown to administrators, so it holds no addresses with passwords and no keys."""


# ——— the closed container
def _file_key(salt: bytes) -> bytes:
    raw = settings().backup_key.get_secret_value()
    if not raw:
        raise BackupError("ATLAS_BACKUP_KEY is not set, so archives cannot be made or opened")
    try:
        master = vault.parse_key(raw)
    except vault.VaultError:
        raise BackupError("ATLAS_BACKUP_KEY is not a valid key") from None
    return HKDF(SHA256(), 32, salt, b"atlas backup 1").derive(master)


class Closer(io.RawIOBase):
    def __init__(self, out):
        salt = secrets.token_bytes(16)
        self.out, self.box, self.number, self.rest, self.digest = out, AESGCM(_file_key(salt)), 0, bytearray(), hashlib.sha256()
        self._put(MAGIC + salt)

    def _put(self, data: bytes) -> None:
        self.out.write(data)
        self.digest.update(data)

    def _piece(self, data: bytes, last: bool) -> None:
        body = self.box.encrypt(self.number.to_bytes(12, "big"), data, b"last" if last else b"more")
        self._put(struct.pack(">I", len(body)) + body)
        self.number += 1

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.rest += data
        while len(self.rest) > PIECE:
            self._piece(bytes(self.rest[:PIECE]), False)
            del self.rest[:PIECE]
        return len(data)

    def finish(self) -> str:
        self._piece(bytes(self.rest), True)
        return self.digest.hexdigest()


class Opener(io.RawIOBase):
    def __init__(self, source):
        head = source.read(len(MAGIC) + 16)
        if head[:len(MAGIC)] != MAGIC:
            raise BackupError("This file is not an archive of ATLAS")
        self.source, self.box, self.number, self.rest, self.ended = source, AESGCM(_file_key(head[len(MAGIC):])), 0, b"", False

    def readable(self) -> bool:
        return True

    def _next(self) -> None:
        size = self.source.read(4)
        body = self.source.read(struct.unpack(">I", size)[0]) if len(size) == 4 else b""
        for mark in (b"more", b"last"):
            with contextlib.suppress(InvalidTag):
                self.rest = self.box.decrypt(self.number.to_bytes(12, "big"), body, mark)
                self.number += 1
                self.ended = mark == b"last"
                return
        raise BackupError("The archive is damaged or was closed with another key")

    def read(self, n: int = -1) -> bytes:
        out = bytearray()
        while n < 0 or len(out) < n:
            if not self.rest:
                if self.ended:
                    break
                self._next()
                continue
            take = len(self.rest) if n < 0 else n - len(out)
            out += self.rest[:take]
            self.rest = self.rest[take:]
        return bytes(out)


# ——— PostgreSQL tools
def _tool(name: str) -> str:
    folder = settings().pg_bin or ROOT / ".local" / "pgsql" / "bin"
    local = folder / (name + (".exe" if os.name == "nt" else ""))
    found = str(local) if local.exists() else shutil.which(name)
    if not found:
        raise BackupError(f"{name} was not found, set ATLAS_PG_BIN")
    return found


def _admin_url(database: str) -> URL:
    s = settings()
    if s.db_admin_url.get_secret_value():
        return make_url(s.db_admin_url.get_secret_value()).set(database=database)
    if not s.db_admin_password.get_secret_value():
        raise BackupError("A restore needs ATLAS_DB_ADMIN_PASSWORD or ATLAS_DB_ADMIN_URL")
    return make_url(s.database_url.get_secret_value()).set(username="atlas_admin", password=s.db_admin_password.get_secret_value(), database=database)


def _pg(tool: str, url: URL, *args) -> None:
    done = subprocess.run([_tool(tool), "-h", url.host or "127.0.0.1", "-p", str(url.port or 5432), "-U", url.username, *map(str, args)], capture_output=True, text=True, errors="replace",  # noqa: S603 - our own tools, no shell
                          env={**os.environ, "PGPASSWORD": url.password or ""}, stdin=subprocess.DEVNULL, **QUIET)
    if done.returncode:
        raise BackupError(f"{tool}: {(done.stderr.strip().splitlines() or ['failed'])[0][:240]}")


def _counts(c) -> dict[str, int]:
    names = [n for n in c.scalars(text("select tablename from pg_tables where schemaname = 'public' order by 1")) if n not in SKIPPED]
    return {n: c.scalar(text(f'select count(*) from "{n}"')) for n in names if re.fullmatch(r"[a-z_0-9]+", n)}


@contextlib.contextmanager
def _admin(database: str) -> Iterator:
    e = create_engine(_admin_url(database), isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        with e.connect() as c:
            yield c
    finally:
        e.dispose()


# ——— making an archive
def _sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _add(tar: tarfile.TarFile, name: str, path: Path) -> dict | None:
    try:
        with path.open("rb") as f:
            info = tar.gettarinfo(arcname=name, fileobj=f)
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            f.seek(0)
            tar.addfile(info, f)
            return {"sha256": digest, "size": info.size}
    except FileNotFoundError:
        return None  # an import finished meanwhile and removed its file


def _write(target: Path) -> dict:
    url = make_url(settings().database_url.get_secret_value())
    storage = settings().storage_dir
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="making-") as tmp:
        dump = Path(tmp) / "database.dump"
        with engine().connect().execution_options(isolation_level="REPEATABLE READ") as c:
            # The dump and the numbers of rows are taken from one moment, so the check later compares exactly.
            c.execute(text("set local statement_timeout = 0"))
            snapshot = c.scalar(text("select pg_export_snapshot()"))
            rows = _counts(c)
            revision = c.scalar(text("select version_num from alembic_version"))
            _pg("pg_dump", url, "-Fc", f"--snapshot={snapshot}", "--exclude-table-data=tile_cache", "-f", dump, url.database)
        files = {}
        with target.open("xb") as out:
            closer = Closer(out)
            with tarfile.open(fileobj=closer, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                database = _add(tar, "database.dump", dump)
                for path in sorted(p for p in storage.rglob("*") if p.is_file()) if storage.exists() else []:
                    name = path.relative_to(storage).as_posix()
                    if entry := _add(tar, f"files/{name}", path):
                        files[name] = entry
                manifest = {"format": 1, "made_at": datetime.now(UTC).isoformat(), "revision": revision, "database": database, "rows": rows, "files": files, "secret_key_id": vault.current_key_id()}
                data = json.dumps(manifest).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            return manifest | {"sha256": closer.finish()}


def unpack(file: Path, target: Path | None = None) -> dict:
    """Read the whole archive and compare every checksum. With a target the content is written there."""
    seen, manifest = {}, None
    with file.open("rb") as source:
        opener = Opener(source)
        try:
            with tarfile.open(fileobj=opener, mode="r|") as tar:
                for item in tar:
                    if item.name == "manifest.json":
                        manifest = json.loads(tar.extractfile(item).read())
                        continue
                    if not item.isfile() or not re.fullmatch(r"database\.dump|files/[\w./-]+", item.name) or ".." in item.name:
                        raise BackupError("The archive holds something unexpected")
                    out = None
                    if target:
                        path = target / item.name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        out = path.open("xb")
                    digest, stream = hashlib.sha256(), tar.extractfile(item)
                    with out or contextlib.nullcontext():
                        while piece := stream.read(PIECE):
                            digest.update(piece)
                            if out:
                                out.write(piece)
                    seen[item.name] = digest.hexdigest()
            opener.read()  # to the marked end, otherwise a cut archive would pass
        except tarfile.TarError:
            raise BackupError("The archive is damaged") from None
    if not manifest:
        raise BackupError("The archive has no manifest")
    wanted = {"database.dump": manifest["database"]["sha256"], **{f"files/{n}": e["sha256"] for n, e in manifest["files"].items()}}
    if seen != wanted:
        raise BackupError("Files in the archive differ from its manifest")
    return manifest


def archives() -> list[Path]:
    folder = settings().backup_dir
    return sorted(folder.glob("atlas-*.atlasbak"), key=lambda p: p.stat().st_mtime) if folder.exists() else []


def _tell_owners(db, code: str, **data) -> None:
    """Every owner is told, but about the same trouble at most once a day."""
    recent = datetime.now(UTC) - timedelta(days=1)
    for user, org in db.execute(select(Membership.user_id, func.min(cast(Membership.org_id, String))).where(Membership.role == "owner").group_by(Membership.user_id)).all():
        if not db.scalar(select(Notification.id).where(Notification.user_id == user, Notification.code == code, Notification.created_at > recent).limit(1)):
            db.add(Notification(user_id=user, org_id=org, code=code, data=data))


@contextlib.contextmanager
def _alone() -> Iterator[None]:
    with engine().connect() as c:
        if not c.scalar(text("select pg_try_advisory_lock(:k)"), {"k": LOCK}):
            raise BackupError("Another backup is running")
        try:
            yield
        finally:
            c.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK})
            c.commit()


def _copy(file: Path, digest: str) -> None:
    folder = settings().backup_copy_dir
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (file.name + ".part")
    try:
        shutil.copyfile(file, part)
        if _sha(part) != digest:
            raise BackupError("The copy differs from the archive")
        part.replace(folder / file.name)
    finally:
        part.unlink(missing_ok=True)


def create(automatic: bool = False) -> Path:
    s = settings()
    s.backup_dir.mkdir(parents=True, exist_ok=True)
    with _alone():
        _clear()
        with session_scope() as db:
            # A run that was cut off, for example by a power failure, must not look as if it still went on.
            for lost in db.scalars(select(BackupRun).where(BackupRun.status == "running")):
                lost.status, lost.error, lost.finished_at = "failed", "The backup was interrupted", datetime.now(UTC)
            run = BackupRun(status="running")
            db.add(run)
            db.flush()
            run_id = run.id
        target = s.backup_dir / datetime.now().strftime(f"atlas-{'auto-' if automatic else ''}%Y%m%d-%H%M%S.atlasbak")
        part = target.with_suffix(".part")
        try:
            manifest = _write(part)
            unpack(part)
            part.replace(target)
        except Exception as e:
            part.unlink(missing_ok=True)
            message = str(e) if isinstance(e, BackupError) else type(e).__name__
            with session_scope() as db:
                run = db.get(BackupRun, run_id)
                run.status, run.error, run.finished_at = "failed", message[:300], datetime.now(UTC)
                _tell_owners(db, "backup_failed", error=message[:300])
            log.error("backup failed: %s", message)
            raise
        copied, trouble = None, None
        if s.backup_copy_dir:
            try:
                _copy(target, manifest["sha256"])
                copied = True
            except (OSError, BackupError) as e:
                copied, trouble = False, f"The archive was made, but not copied to the second place: {type(e).__name__}"
        with session_scope() as db:
            run = db.get(BackupRun, run_id)
            run.status, run.finished_at, run.file_name, run.size_bytes, run.sha256 = "succeeded", datetime.now(UTC), target.name, target.stat().st_size, manifest["sha256"]
            run.files, run.rows, run.copied, run.error = len(manifest["files"]), sum(manifest["rows"].values()), copied, trouble
            if trouble:
                _tell_owners(db, "backup_not_copied", error=trouble)
    log.info("backup made: %s, %s KB", target.name, target.stat().st_size // 1024)
    return target


# ——— restoring
def _restore_into(database: str, folder: Path, manifest: dict) -> str | None:
    """Make a new database from an unpacked archive and compare the rows of every table. When that fails, the new database is removed.

    Returns a remark when some secrets of two-step sign-in do not open: the key they were closed with is gone. That must not keep all other data back."""
    if not re.fullmatch(r"[a-z_0-9]+", database):
        raise BackupError("Wrong name of a database")
    owner = make_url(settings().database_url.get_secret_value()).username
    with _admin("postgres") as c:
        c.execute(text(f'create database "{database}" owner "{owner}" template template0'))
    try:
        return _fill(database, folder, manifest)
    except BaseException:
        with _admin("postgres") as c:
            c.execute(text(f'drop database if exists "{database}" with (force)'))  # made a moment ago, by this function
        raise


def _fill(database: str, folder: Path, manifest: dict) -> str | None:
    _pg("pg_restore", _admin_url(database), "--exit-on-error", "-d", database, folder / "database.dump")
    with _admin(database) as c:
        found = _counts(c)
        if found != manifest["rows"]:
            wrong = [t for t in manifest["rows"] if found.get(t) != manifest["rows"][t]]
            raise BackupError(f"After the restore these tables differ: {', '.join(wrong)[:200]}")
        closed = 0
        for user, secret in c.execute(text("select id, totp_secret from users where totp_secret is not null")).all():
            try:
                vault.reveal(secret, f"totp:{user}")
            except vault.VaultError:
                closed += 1
    if not closed:
        return None
    return (f"Two-step sign-in of {closed} accounts does not open with the present keys. Add the key {manifest.get('secret_key_id')} to ATLAS_SECRET_KEYS "
            "or turn two-step sign-in off for these people: python -m atlas.admin reset-two-step <email>")


def _drop(database: str) -> None:
    if not database.startswith(_check_name("")):
        raise BackupError("Only the database of a check is removed")
    with _admin("postgres") as c:
        c.execute(text(f'drop database if exists "{database}" with (force)'))


def _check_name(tail: str) -> str:
    return f"atlas_restore_check_{make_url(settings().database_url.get_secret_value()).database}_{tail}"


def _clear(databases: bool = False) -> None:
    """What a backup or a check leaves when the computer is switched off in the middle: an open copy of the database. Only under the lock."""
    s = settings()
    for folder in (p for prefix in ("making-*", "checking-*") for p in s.backup_dir.glob(prefix)):
        shutil.rmtree(folder, ignore_errors=True)
    for part in s.backup_dir.glob("atlas-*.part"):
        part.unlink(missing_ok=True)
    if databases:
        with _admin("postgres") as c:
            left = [d for d in c.scalars(text("select datname from pg_database")) if re.fullmatch(re.escape(_check_name("")) + "[0-9a-f]{8}", d)]
        for name in left:
            _drop(name)


def check(file: Path | None = None) -> dict:
    with _alone():
        return _check(file)


def _check(file: Path | None) -> dict:
    file = file or (archives() or [None])[-1]
    if not file or not file.exists():
        raise BackupError("There is no archive")
    name, error, remark, manifest = _check_name(secrets.token_hex(4)), None, None, None
    try:
        _clear(databases=True)
        with tempfile.TemporaryDirectory(dir=settings().backup_dir, prefix="checking-") as tmp:
            manifest = unpack(file, Path(tmp))
            try:
                remark = _restore_into(name, Path(tmp), manifest)
            finally:
                _drop(name)
    except Exception as e:  # whatever it was, the owners must learn that this archive is not known to be good
        error = str(e) if isinstance(e, BackupError | vault.VaultError) else type(e).__name__
    detail = error or f"{len(manifest['rows'])} tables, {sum(manifest['rows'].values())} rows, {len(manifest['files'])} files" + (f". {remark}" if remark else "")
    with session_scope() as db:
        run = db.scalar(select(BackupRun).where(BackupRun.file_name == file.name).order_by(BackupRun.started_at.desc()).limit(1))
        if run:
            run.checked_at, run.check_ok, run.check_detail = datetime.now(UTC), error is None, detail[:300]
        if error:
            _tell_owners(db, "backup_check_failed", error=error[:300])
    if error:
        raise BackupError(error)
    return manifest | {"file": file.name, "detail": detail}


def restore(file: Path, replace: bool = False) -> dict:
    """Nothing is deleted: without `replace` the restored data stands beside the working data, with it the working data is renamed and kept."""
    s, stamp = settings(), datetime.now().strftime("%Y%m%d_%H%M%S")
    working = make_url(s.database_url.get_secret_value()).database
    fresh, kept = f"{working}_restored_{stamp}", f"{working}_before_{stamp}"
    files, old_files = s.storage_dir.with_name(f"{s.storage_dir.name}_restored_{stamp}"), s.storage_dir.with_name(f"{s.storage_dir.name}_before_{stamp}")
    s.backup_dir.mkdir(parents=True, exist_ok=True)
    # Not beside the archive: that may be a USB stick, and what is unpacked is not encrypted.
    with tempfile.TemporaryDirectory(dir=s.backup_dir, prefix="restoring-") as tmp:
        manifest = unpack(file, Path(tmp))
        remark = _restore_into(fresh, Path(tmp), manifest)
        (Path(tmp) / "files").mkdir(exist_ok=True)
        shutil.move(Path(tmp) / "files", files)
    if not replace:
        return {"database": fresh, "files": str(files), "attention": remark, "manifest": manifest}
    engine().dispose()
    with _admin("postgres") as c:
        if n := c.scalar(text("select count(*) from pg_stat_activity where datname = :d and backend_type = 'client backend'"), {"d": working}):
            raise BackupError(f"The working database is in use by {n} connections. Stop ATLAS first. The restored data waits in {fresh}.")
        exists = c.scalar(text("select 1 from pg_database where datname = :d"), {"d": working})
        if exists:
            c.execute(text(f'alter database "{working}" rename to "{kept}"'))
        c.execute(text(f'alter database "{fresh}" rename to "{working}"'))
    if s.storage_dir.exists():
        s.storage_dir.rename(old_files)
    files.rename(s.storage_dir)
    return {"database": working, "files": str(s.storage_dir), "attention": remark, "kept_database": kept if exists else None, "kept_files": str(old_files) if old_files.exists() else None, "manifest": manifest}


# ——— schedule and state
def last_good(db) -> BackupRun | None:
    return db.scalar(select(BackupRun).where(BackupRun.status == "succeeded").order_by(BackupRun.started_at.desc()).limit(1))


def auto() -> Path | None:
    s = settings()
    if not s.backup_hours:
        return None
    with _alone():
        _clear()
    with session_scope() as db:
        good = last_good(db)
        fresh = good is not None and good.started_at > datetime.now(UTC) - timedelta(hours=s.backup_hours)
        waiting = s.backup_dir / good.file_name if fresh and good.checked_at is None and good.file_name else None
    if fresh and not (waiting and waiting.exists()):
        return None
    file = waiting or create(automatic=True)  # an archive whose check was cut off is checked now
    check(file)
    _rotate(file)
    return file


def _rotate(checked: Path) -> None:
    """Old automatic archives go only after a newer one has been restored for a trial. While checks fail, everything stays."""
    s = settings()
    for folder in filter(None, (s.backup_dir, s.backup_copy_dir)):
        if (folder / checked.name).exists():
            for old in sorted(folder.glob("atlas-auto-*.atlasbak"))[:-s.backup_keep]:
                if old.name != checked.name:
                    old.unlink()


def state(db) -> dict:
    s, good = settings(), last_good(db)
    last = db.scalar(select(BackupRun).order_by(BackupRun.started_at.desc()).limit(1))
    now = datetime.now(UTC)
    show = lambda r: r and {"at": r.started_at.isoformat(), "status": r.status, "file": r.file_name, "size_bytes": r.size_bytes, "files": r.files, "rows": r.rows, "copied": r.copied, "error": r.error,  # noqa: E731
                            "checked_at": r.checked_at.isoformat() if r.checked_at else None, "check_ok": r.check_ok, "check_detail": r.check_detail}
    return {"last_good": show(good), "last": show(last), "every_hours": s.backup_hours, "second_place": s.backup_copy_dir is not None, "encrypted": bool(s.backup_key.get_secret_value()),
            "overdue": bool(s.backup_hours) and (good is None or good.started_at < now - timedelta(hours=2 * s.backup_hours)),
            "failed_30_days": db.scalar(select(func.count()).select_from(BackupRun).where(BackupRun.status == "failed", BackupRun.started_at > now - timedelta(days=30)))}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    command = args[0] if args else ""
    try:
        if command == "create":
            print(create())
        elif command == "auto":
            print(auto() or "The last archive is fresh")
        elif command == "check":
            out = check(Path(args[1]) if len(args) > 1 else None)
            print(f"{out['file']}: restored into a separate database and compared: {out['detail']}")
        elif command == "list":
            for p in archives():
                print(f"{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M}  {p.stat().st_size // 1024:>8} KB  {p}")
        elif command == "export-key" and len(args) == 2:
            with open(args[1], "x", encoding="utf-8") as f:
                f.write(f"ATLAS_BACKUP_KEY={settings().backup_key.get_secret_value()}\nATLAS_SECRET_KEYS={settings().secret_keys.get_secret_value()}\n")
            print(f"The keys are in {args[1]}. Keep the file away from the archives: whoever has both can read everything.")
        elif command == "restore" and len(args) == 2:
            out = restore(Path(args[1]), "--replace" in sys.argv)
            print("\n".join(f"{k}: {v}" for k, v in out.items() if k != "manifest" and v))
        else:
            sys.exit(__doc__)
    except (BackupError, vault.VaultError) as e:
        sys.exit(f"Not done: {e}")


if __name__ == "__main__":
    main()
