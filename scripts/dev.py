"""ATLAS local control: python scripts/dev.py <command>

  setup      create .env, the local database cluster, roles, both databases, and run the migrations
  start      start the database, API (8010), worker and web app (3010) in the background; the worker makes and checks a backup every day
  stop       stop everything this script started
  status     show what is running
  db-start / db-stop
  migrate    apply database migrations
  seed       create the demonstration organization (safe to repeat; add --ru for Russian)
  reset-demo delete and recreate only the demonstration organization
  test       run the backend tests
  backup     make an encrypted archive of the database and the uploaded files in .local/backups. Such archives are never deleted
  backups    list the archives
  check-backup [file]  restore an archive (the newest by default) into a separate database, compare every table and file, remove that database
  export-key <file>    save the keys to a file, for a USB stick or a password manager. Without the key no archive can be opened
  second-disk <folder>  from now on every archive is also put into this folder on another disk; one is made at once. Restart ATLAS afterwards
  restore <file> [--replace]  restore beside the working data; with --replace (after "stop" and "db-start") it takes the place of the working data, which is renamed and kept

The database is the portable PostgreSQL in .local/pgsql. With Docker use docker compose instead.
"""
import base64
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


def ensure_keys():
    """Keys for secrets in the database and for archives. An existing key is never replaced: what was closed with it could not be opened again."""
    have, new = read_env(), []
    for name in ("ATLAS_SECRET_KEYS", "ATLAS_BACKUP_KEY"):
        if not have.get(name):
            new.append(f"{name}={base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()}")
    if new and (ROOT / ".env").exists():
        text = (ROOT / ".env").read_text("utf-8")
        with open(ROOT / ".env", "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if text.endswith("\n") else "\n") + "\n".join(new) + "\n")
        print("made encryption keys in .env. Save a copy outside this computer: python scripts/dev.py export-key <file>")


def paths():
    return [Path(a).resolve() for a in sys.argv[2:3]]


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run(*cmd, check=True, **kw):
    if not kw.get("capture_output"):
        # A program without a window of its own prints nowhere on Windows unless it is given our output.
        for name, stream in (("stdout", sys.stdout), ("stderr", sys.stderr)):
            kw.setdefault(name, stream)
        sys.stdout.flush()
    return subprocess.run([str(c) for c in cmd], check=check, **{**QUIET, **kw})


def setup():
    env_file = ROOT / ".env"
    if not env_file.exists():
        app, admin = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        text = (ROOT / ".env.example").read_text("utf-8")
        env_file.write_text(text.replace("CHANGE_ME_APP", app).replace("CHANGE_ME_ADMIN", admin), "utf-8")
        print("created .env with random database passwords")
    ensure_keys()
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
    ensure_keys()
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
    ensure_keys()
    if PGDATA.exists():
        db_start()
    # The API keeps a quiet connection longer than the web server does. Otherwise it may close one just as the next request is sent over it, and a visitor sees an error 500.
    spawn("api", [PY, "-m", "uvicorn", "atlas.main:app", "--host", "127.0.0.1", "--port", API_PORT, "--no-server-header", "--timeout-keep-alive", 75], BACKEND)
    spawn("worker", [PY, "-m", "atlas.jobs"], BACKEND)
    spawn("worker-2", [PY, "-m", "atlas.jobs"], BACKEND, {"ATLAS_WORKER_HELPER": "true"})
    if not (WEB / ".next" / "BUILD_ID").exists():
        print("web: building for the first time, about a minute")
        run("npm.cmd" if WIN else "npm", "run", "build", cwd=WEB)
    spawn("web", ["node", WEB / "server.mjs"], WEB, {"ATLAS_API_URL": f"http://127.0.0.1:{API_PORT}", "ATLAS_WEB_PORT": str(WEB_PORT)})
    for _ in range(60):
        if listening(API_PORT) and listening(WEB_PORT):
            print(f"ATLAS is ready: http://127.0.0.1:{WEB_PORT}")
            return
        time.sleep(0.5)
    print("not ready after 30 s, see .local/run/*.log")


def stop():
    for name in ("web", "worker-2", "worker", "api"):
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
    for name in ("worker", "worker-2"):
        pid = RUN / f"{name}.pid"
        print(f"{name}:", "running" if pid.exists() and alive(int(pid.read_text())) else "stopped")


def backup_tool(*args):
    """Archives are made and opened by backend/atlas/backup.py, the same code that the worker runs every day."""
    db_start()
    ensure_keys()
    sys.exit(run(PY, "-m", "atlas.backup", *args, cwd=BACKEND, check=False).returncode)


def disk_of(path):
    """Number of the physical disk, because C: and D: may be parts of one. None when it cannot be told."""
    if not WIN or not path.drive:
        return os.stat(path.anchor).st_dev if not WIN else None
    out = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Partition -DriveLetter {path.drive[0]}).DiskNumber"], capture_output=True, text=True, **QUIET).stdout.strip()
    return int(out) if out.isdigit() else None


def second_disk():
    if len(sys.argv) != 3:
        sys.exit("Name a folder on the other disk: python scripts/dev.py second-disk E:\\atlas")
    folder = paths()[0]
    if not Path(folder.anchor).exists():
        sys.exit(f"There is no disk {folder.anchor}")
    here, there = disk_of(ROOT), disk_of(folder)
    if here is not None and here == there:
        sys.exit(f"{folder.anchor} is a part of the same physical disk as ATLAS. If that disk breaks, the copies are lost with it. Choose an external disk or a USB stick.")
    if there is None:
        print("It could not be checked that this is another physical disk.")
    folder.mkdir(parents=True, exist_ok=True)
    env_file, line = ROOT / ".env", f"ATLAS_BACKUP_COPY_DIR={folder.as_posix()}"
    old = env_file.read_text("utf-8").splitlines()
    env_file.write_text("\n".join([x for x in old if not x.startswith("ATLAS_BACKUP_COPY_DIR=")] + [line]) + "\n", "utf-8")
    print(f"Archives also go to {folder}. Making one now. Then restart ATLAS (stop, start).")
    print("Keep the keys somewhere else, never beside the archives: python scripts/dev.py export-key <file>")
    sys.stdout.flush()
    backup_tool("create")


COMMANDS = {
    "second-disk": second_disk,
    "check-backup": lambda: backup_tool("check", *paths()), "backups": lambda: backup_tool("list"), "export-key": lambda: backup_tool("export-key", *paths()), "restore": lambda: backup_tool("restore", *paths(), *sys.argv[3:]),
    "setup": setup, "start": start, "stop": stop, "status": status, "db-start": db_start, "db-stop": db_stop, "migrate": migrate, "backup": lambda: backup_tool("create"),
    "seed": lambda: run(PY, "-m", "atlas.demo.seed", *sys.argv[2:], cwd=BACKEND),
    "reset-demo": lambda: run(PY, "-m", "atlas.demo.seed", "--reset", *sys.argv[2:], cwd=BACKEND),
    "test": lambda: run(PY, "-m", "pytest", *sys.argv[2:], cwd=BACKEND),
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]]()
