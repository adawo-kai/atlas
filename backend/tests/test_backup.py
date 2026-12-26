"""Archives: a real restore on the test database, damage, a wrong key, a failure that reaches the owners."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import Person
from pydantic import SecretStr
from sqlalchemy import text

from atlas import backup, twofactor, vault
from atlas.config import settings
from atlas.db import new_session

pytestmark = pytest.mark.xdist_group("backup")  # one after another: only one backup may run at a time


@pytest.fixture
def place(tmp_path, monkeypatch):
    s = settings()
    for name, value in {"backup_dir": tmp_path / "archives", "backup_copy_dir": tmp_path / "second", "storage_dir": tmp_path / "storage", "backup_hours": 24}.items():
        monkeypatch.setattr(s, name, value)
    if not s.db_admin_password.get_secret_value():
        pytest.skip("no administrator password of the database")
    org = tmp_path / "storage" / str(uuid.uuid4())
    org.mkdir(parents=True)
    (org / str(uuid.uuid4())).write_bytes(b"uploaded file " * 200_000)  # more than one piece
    return tmp_path


def _databases():
    with backup._admin("postgres") as c:
        return set(c.scalars(text("select datname from pg_database")))


def test_archive_is_restored_and_compared(place, monkeypatch):
    p = Person()
    secret = p.post("/auth/two-step", {"password": p.password}, 200)["secret"]
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(secret, _step())}, 200)
    file = backup.create()
    raw = file.read_bytes()
    assert secret.encode() not in raw and b"uploaded file" not in raw and p.email.encode() not in raw
    assert (place / "second" / file.name).read_bytes() == raw
    before = _databases()
    out = backup.check(file)
    assert out["rows"]["users"] >= 1 and len(out["files"]) == 1
    assert _databases() == before  # the database of the check is gone
    with new_session() as s:
        state = backup.state(s)
    assert state["last_good"]["check_ok"] is True and state["last_good"]["copied"] is True and not state["overdue"]

    # Beside the working data; the working database is not touched. The copy is removed by name.
    result = backup.restore(file)
    try:
        assert result["database"] in _databases() and (place / result["files"]).exists()
        with backup._admin(result["database"]) as c:
            assert c.scalar(text("select count(*) from users where email = :e"), {"e": p.email}) == 1
        # The whole way of a disaster: the restored data takes the place of a working database, which here is the restored one, and that one is kept.
        env = {**os.environ, "ATLAS_DATABASE_URL": os.environ["ATLAS_DATABASE_URL"].replace("/atlas_test", f"/{result['database']}"), "ATLAS_STORAGE_DIR": result["files"]}
        done = subprocess.run([sys.executable, "-m", "atlas.backup", "restore", str(file), "--replace"], env=env, cwd=Path(__file__).parents[1], capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stderr[-500:]
        assert len([d for d in _databases() if d.startswith(f"{result['database']}_before_")]) == 1 and Path(result["files"]).is_dir()
        assert settings().backup_key.get_secret_value() not in done.stdout + done.stderr
    finally:
        assert result["database"].startswith("atlas_test_restored_")
        for name in [d for d in _databases() if d.startswith(result["database"])]:
            with backup._admin("postgres") as c:
                c.execute(text(f'drop database "{name}"'))


def _step():
    import time
    return int(time.time()) // twofactor.STEP_S


def test_damaged_and_foreign_archives_do_not_open(place, monkeypatch):
    file = backup.create()
    raw = bytearray(file.read_bytes())
    for name, data in {"changed": raw[:5000] + bytes([raw[5000] ^ 1]) + raw[5001:], "cut": raw[:-40], "short": raw[: len(raw) // 2], "other": b"PGDMP" + raw}.items():
        bad = place / f"{name}.atlasbak"
        bad.write_bytes(data)
        with pytest.raises(backup.BackupError):
            backup.unpack(bad)
    monkeypatch.setattr(settings(), "backup_key", SecretStr(vault.new_key()))
    with pytest.raises(backup.BackupError, match="another key"):
        backup.unpack(file)


def test_failure_reaches_the_owners(place, monkeypatch):
    p = Person()
    p.post("/organizations", {"name": "Owners"})
    monkeypatch.setattr(backup, "_pg", lambda *a: (_ for _ in ()).throw(backup.BackupError("pg_dump: disk full")))
    for _ in range(2):
        with pytest.raises(backup.BackupError):
            backup.create()
    notes = [n for n in p.get("/notifications")["items"] if n["code"] == "backup_failed"]
    assert len(notes) == 1 and notes[0]["data"]["error"] == "pg_dump: disk full"  # once a day, not every hour
    assert not list((place / "archives").glob("*"))  # nothing half made is left
    with new_session() as s:
        assert backup.state(s)["last"]["status"] == "failed"


def test_second_place_that_is_gone(place, monkeypatch):
    blocked = place / "blocked"
    blocked.write_text("a file where the folder should be")
    monkeypatch.setattr(settings(), "backup_copy_dir", blocked)
    assert backup.create().exists()
    with new_session() as s:
        last = backup.state(s)["last"]
    assert last["status"] == "succeeded" and last["copied"] is False


def test_only_automatic_archives_are_rotated(place, monkeypatch):
    monkeypatch.setattr(settings(), "backup_keep", 1)
    folder = place / "archives"
    folder.mkdir()
    for name in ("atlas-auto-20200101-000000.atlasbak", "atlas-20200101-000000.atlasbak", "atlas-20200101-000000.dump"):
        (folder / name).write_bytes(b"x")
    with new_session() as db:
        db.query(backup.BackupRun).delete()
        db.commit()
    made = backup.auto()
    assert {p.name for p in folder.iterdir()} == {made.name, "atlas-20200101-000000.atlasbak", "atlas-20200101-000000.dump"}


def test_old_records_are_removed_but_never_the_last_good_one():
    from datetime import UTC, datetime, timedelta

    from atlas import jobs
    from atlas.models import BackupRun
    old = datetime.now(UTC) - timedelta(days=jobs.BACKUP_RECORD_DAYS + 5)
    with new_session() as db:
        db.query(BackupRun).delete()
        db.add_all([BackupRun(status="failed", started_at=old), BackupRun(status="succeeded", started_at=old, file_name="kept"), BackupRun(status="failed")])
        db.commit()
    jobs.clean_up()
    with new_session() as db:
        assert sorted((r.status, r.file_name) for r in db.query(BackupRun)) == [("failed", None), ("succeeded", "kept")]
        db.query(BackupRun).delete()
        db.commit()


def test_a_lost_key_of_two_step_does_not_keep_the_data_back(place, monkeypatch):
    p = Person()
    secret = p.post("/auth/two-step", {"password": p.password}, 200)["secret"]
    p.post("/auth/two-step/confirm", {"code": twofactor.code_at(secret, _step())}, 200)
    file = backup.create()
    monkeypatch.setattr(settings(), "secret_keys", SecretStr(vault.new_key()))
    out = backup.check(file)
    assert "does not open" in out["detail"] and "reset-two-step" in out["detail"]
    before = _databases()
    result = backup.restore(file)
    assert "does not open" in result["attention"] and result["database"].startswith("atlas_test_restored_")
    with backup._admin("postgres") as c:
        c.execute(text(f'drop database "{result["database"]}"'))
    assert _databases() == before


def test_old_archives_stay_while_checks_fail(place, monkeypatch):
    p = Person()
    p.post("/organizations", {"name": "Owners"})
    monkeypatch.setattr(settings(), "backup_keep", 1)
    folder = place / "archives"
    folder.mkdir()
    (folder / "atlas-auto-20200101-000000.atlasbak").write_bytes(b"x")
    before = _databases()
    with new_session() as db:
        db.query(backup.BackupRun).delete()
        db.commit()
    real = backup._fill
    monkeypatch.setattr(backup, "_fill", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(backup.BackupError, match="OSError"):
        backup.auto()
    assert len(list(folder.glob("*.atlasbak"))) == 2 and _databases() == before
    assert [n["data"]["error"] for n in p.get("/notifications")["items"] if n["code"] == "backup_check_failed"] == ["OSError"]
    with new_session() as db:
        run = backup.last_good(db)
        assert run.check_ok is False
        run.checked_at = run.check_ok = None  # as if the computer had been switched off during the check
        db.commit()
        name = run.file_name
    monkeypatch.setattr(backup, "_fill", real)
    assert backup.auto().name == name and [f.name for f in folder.glob("*.atlasbak")] == [name]  # checked now, not made again
    assert backup.auto() is None


def test_leftovers_of_a_cut_off_backup_are_removed(place):
    left = place / "archives" / "checking-abc"
    left.mkdir(parents=True)
    (left / "database.dump").write_bytes(b"open copy")
    name = backup._check_name("0123abcd")
    with backup._admin("postgres") as c:
        c.execute(text(f'create database "{name}"'))
    backup.check(backup.create())
    assert not left.exists() and name not in _databases()
