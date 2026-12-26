"""ATLAS local control: python scripts/dev.py <command>

  setup      create .env, the local database cluster, roles, both databases, and run the migrations
  start      start the database, API (8010), worker and web app (3010) in the background; makes a backup when the last one is older than a day
  stop       stop everything this script started
  status     show what is running
  db-start / db-stop
  migrate    apply database migrations
  seed       create the demonstration organization (safe to repeat; add --ru for Russian)
  reset-demo delete and recreate only the demonstration organization
  test       run the backend tests
  backup     write a pg_dump archive to .local/backups. Such archives are never deleted by this script
  auto-backup  the same, called by start: only the last 7 automatic archives are kept
  check-backup [file]  restore an archive (the newest by default) into a separate database, compare the numbers of rows, remove that database

The database is the portable PostgreSQL in .local/pgsql. With Docker use docker compose instead.
"""
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL, BACKEND, WEB = ROOT / ".local", ROOT / "backend", ROOT / "web"
PGBIN, PGDATA, RUN = LOCAL / "pgsql" / "bin", LOCAL / "pgdata", LOCAL / "run"
PGPORT, API_PORT, WEB_PORT = 5439, 8010, 3010
WIN = os.name == "nt"
PY = BACKEND / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {}


def exe(name):
    return str(PGBIN / (name + (".exe" if WIN else "")))


def read_env():
    env = ROOT / ".env"
    if not env.exists():
        return {}
    pairs = (line.split("=", 1) for line in env.read_text("utf-8").splitlines() if "=" in line and not line.startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run(*cmd, check=True, **kw):
    return subprocess.run([str(c) for c in cmd], check=check, **{**QUIET, **kw})


def setup():
    env_file = ROOT / ".env"
    if not env_file.exists():
        app, admin = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        text = (ROOT / ".env.example").read_text("utf-8")
        env_file.write_text(text.replace("CHANGE_ME_APP", app).replace("CHANGE_ME_ADMIN", admin), "utf-8")
        print("created .env with random database passwords")
    env = read_env()
    if not PGDATA.exists():
        pw = LOCAL / "tmp" / "pw"
        pw.parent.mkdir(parents=True, exist_ok=True)
        pw.write_text(env["ATLAS_DB_ADMIN_PASSWORD"])
        try:
            run(exe("initdb"), "-D", PGDATA, "-U", "atlas_admin", "-A", "scram-sha-256", f"--pwfile={pw}", "-E", "UTF8", "--locale=C", stdout=subprocess.DEVNULL)
        finally:
            pw.unlink()
        with open(PGDATA / "postgresql.conf", "a", encoding="utf-8") as f:
            f.write(f"\nport = {PGPORT}\nlisten_addresses = '127.0.0.1'\nshared_buffers = 256MB\nwork_mem = 32MB\nmax_connections = 60\n")
    db_start()
    admin = {**os.environ, "PGPASSWORD": env["ATLAS_DB_ADMIN_PASSWORD"]}

    def sql(db, statement):
        return run(exe("psql"), "-h", "127.0.0.1", "-p", PGPORT, "-U", "atlas_admin", "-d", db, "-v", "ON_ERROR_STOP=1", "-Atq", "-f", "-",
                   input=statement, text=True, env=admin, capture_output=True).stdout.strip()

    if not sql("postgres", "select 1 from pg_roles where rolname='atlas'"):
        # The application role owns its databases and nothing else: no superuser, no role or database creation.
        sql("postgres", f"create role atlas login password '{env['ATLAS_DB_APP_PASSWORD']}' nosuperuser nocreatedb nocreaterole")
    for db in ("atlas", "atlas_test"):
        if not sql("postgres", f"select 1 from pg_database where datname='{db}'"):
            sql("postgres", f"create database {db} owner atlas")
            sql(db, "create extension postgis; create extension pg_trgm; revoke all on schema public from public; grant all on schema public to atlas;")
    migrate()
    print("setup finished")


def db_start():
    if listening(PGPORT):
        return
    RUN.mkdir(parents=True, exist_ok=True)
    # pg_ctl drops administrator rights and returns when the server accepts connections. The server must not
    # inherit our output handles, or a caller that pipes this script would wait for the database to stop.
    run(exe("pg_ctl"), "-D", PGDATA, "-l", RUN / "postgres.log", "-w", "start", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    print("database: started")


def db_stop():
    if listening(PGPORT):
        run(exe("pg_ctl"), "-D", PGDATA, "-m", "fast", "-w", "stop", stdout=subprocess.DEVNULL)
        print("database: stopped")


def migrate():
    run(PY, "-m", "alembic", "upgrade", "head", cwd=BACKEND)


def spawn(name, cmd, cwd, env=None):
    RUN.mkdir(parents=True, exist_ok=True)
    pid_file = RUN / f"{name}.pid"
    if pid_file.exists() and alive(int(pid_file.read_text())):
        print(f"{name}: already running")
        return
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if WIN else {"start_new_session": True}
    log = open(RUN / f"{name}.log", "ab")
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdout=log, stderr=log, stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})}, **flags)
    pid_file.write_text(str(p.pid))
    print(f"{name}: started (pid {p.pid})")


def alive(pid):
    if WIN:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="ignore", **QUIET).stdout
        # Windows reuses process ids, so the program is checked too: a stale file must not point at someone else's process.
        return f'"{pid}"' in out and out.lower().startswith(('"python', '"node'))
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start():
    if PGDATA.exists():
        db_start()
    spawn("api", [PY, "-m", "uvicorn", "atlas.main:app", "--host", "127.0.0.1", "--port", API_PORT, "--no-server-header"], BACKEND)
    spawn("worker", [PY, "-m", "atlas.jobs"], BACKEND)
    if not (WEB / ".next" / "BUILD_ID").exists():
        print("web: building for the first time, about a minute")
        run("npm.cmd" if WIN else "npm", "run", "build", cwd=WEB)
    spawn("web", ["node", WEB / "server.mjs"], WEB, {"ATLAS_API_URL": f"http://127.0.0.1:{API_PORT}", "ATLAS_WEB_PORT": str(WEB_PORT)})
    for _ in range(60):
        if listening(API_PORT) and listening(WEB_PORT):
            print(f"ATLAS is ready: http://127.0.0.1:{WEB_PORT}")
            last = newest_backup()
            if PGDATA.exists() and (not last or time.time() - last.stat().st_mtime > 86400):
                spawn("backup", [PY, Path(__file__).resolve(), "auto-backup"], ROOT)
            return
        time.sleep(0.5)
    print("not ready after 30 s, see .local/run/*.log")


def stop():
    for name in ("web", "worker", "api"):
        pid_file = RUN / f"{name}.pid"
        if not pid_file.exists():
            continue
        pid = int(pid_file.read_text())
        if alive(pid):
            if WIN:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **QUIET)
            else:
                os.killpg(pid, 15)
            print(f"{name}: stopped")
        pid_file.unlink()
    if PGDATA.exists():
        db_stop()


def status():
    for name, port in (("database", PGPORT), ("api", API_PORT), ("web", WEB_PORT)):
        print(f"{name}: {'running' if listening(port) else 'stopped'} on {port}")
    pid = RUN / "worker.pid"
    print("worker:", "running" if pid.exists() and alive(int(pid.read_text())) else "stopped")


BACKUPS, KEEP_AUTO = LOCAL / "backups", 7


def newest_backup():
    return max(BACKUPS.glob("atlas-*.dump"), key=lambda p: p.stat().st_mtime, default=None)


def backup(prefix="atlas-"):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    out = BACKUPS / time.strftime(f"{prefix}%Y%m%d-%H%M%S.dump")
    part = out.with_suffix(".part")  # an interrupted archive must not look like a good one
    env = {**os.environ, "PGPASSWORD": read_env()["ATLAS_DB_APP_PASSWORD"]}
    try:
        # Ready map tiles are left out, they draw themselves again.
        run(exe("pg_dump"), "-h", "127.0.0.1", "-p", PGPORT, "-U", "atlas", "-Fc", "--exclude-table-data=tile_cache", "-f", part, "atlas", env=env)
        run(exe("pg_restore"), "--list", part, stdout=subprocess.DEVNULL)
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    print(f"{out} ({out.stat().st_size // 1024} KB). Uploaded files are in storage/, copy that folder too.")


def auto_backup():
    backup("atlas-auto-")
    for old in sorted(BACKUPS.glob("atlas-auto-*.dump"))[:-KEEP_AUTO]:
        old.unlink()


def check_backup():
    file = Path(sys.argv[2]) if len(sys.argv) > 2 else newest_backup()
    if not file or not file.exists():
        sys.exit("There is no archive, make one with: python scripts/dev.py backup")
    name = "atlas_restore_check"
    where = ("-h", "127.0.0.1", "-p", PGPORT, "-U", "atlas_admin")
    env = {**os.environ, "PGPASSWORD": read_env()["ATLAS_DB_ADMIN_PASSWORD"]}

    def sql(db, statement):
        return run(exe("psql"), *where, "-d", db, "-v", "ON_ERROR_STOP=1", "-Atqc", statement, env=env, capture_output=True, text=True).stdout

    def rows(db):
        tables = sql(db, "select tablename from pg_tables where schemaname = 'public' and tablename not in ('spatial_ref_sys', 'tile_cache') order by 1").split()
        return dict(line.split("|") for line in sql(db, " union all ".join(f"select '{t}', count(*) from {t}" for t in tables)).split())

    sql("postgres", f"drop database if exists {name}")
    sql("postgres", f"create database {name} owner atlas")
    try:
        run(exe("pg_restore"), *where, "--exit-on-error", "-d", name, file, env=env)
        saved, now = rows(name), rows("atlas")
    finally:
        sql("postgres", f"drop database if exists {name}")
    print(f"{file.name}: restored, {len(saved)} tables, {sum(map(int, saved.values()))} rows")
    different = {t: (saved.get(t), n) for t, n in now.items() if saved.get(t) != n}
    print("The working database has the same number of rows in every table." if not different else
          "Different from the working database, which is normal when people worked after the backup:\n" + "\n".join(f"  {t}: {a} in the archive, {b} now" for t, (a, b) in different.items()))


COMMANDS = {
    "auto-backup": auto_backup, "check-backup": check_backup,
    "setup": setup, "start": start, "stop": stop, "status": status, "db-start": db_start, "db-stop": db_stop, "migrate": migrate, "backup": backup,
    "seed": lambda: run(PY, "-m", "atlas.demo.seed", *sys.argv[2:], cwd=BACKEND),
    "reset-demo": lambda: run(PY, "-m", "atlas.demo.seed", "--reset", *sys.argv[2:], cwd=BACKEND),
    "test": lambda: run(PY, "-m", "pytest", *sys.argv[2:], cwd=BACKEND),
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]]()
