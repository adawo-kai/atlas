"""The HTTP API.

    uvicorn atlas.main:app --host 127.0.0.1 --port 8010
"""
import asyncio
import logging
import time
import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import events, texts
from .access import COOKIE, DB, PERMISSIONS, client_ip
from .api import analysis, assistant, auth, collaboration, data, maps, organizations, quality, scenarios, workspaces
from .config import settings
from .errors import install
from .geo.importer import FORMATS
from .models import CATEGORIES, ROLES
from .reports.build import KINDS

log = logging.getLogger("atlas.api")
SAFE = {"GET", "HEAD", "OPTIONS"}
AT_ONCE, WAITING = 10, 200  # requests of one signed-in browser that run together, and that may wait for their turn
HEADERS = [
    (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"same-origin"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"), (b"cross-origin-resource-policy", b"same-origin"),
]


class Turns:
    """One person cannot take all threads and database connections: requests over the limit wait for the person's earlier ones."""

    def __init__(self):
        self.open: dict[bytes, list] = {}  # session cookie -> [requests, semaphore]

    def enter(self, key: bytes) -> asyncio.Semaphore | None:
        entry = self.open.setdefault(key, [0, asyncio.Semaphore(AT_ONCE)])
        if entry[0] >= WAITING:
            return None
        entry[0] += 1
        return entry[1]

    def leave(self, key: bytes) -> None:
        entry = self.open[key]
        entry[0] -= 1
        if not entry[0]:
            del self.open[key]


class Guard:
    """Protects every request before it reaches a route: cross-site requests, body size, security headers, request log.

    Cookies are SameSite=Lax. On top of that a request that changes something must carry X-Atlas-Request, which a page of another
    site cannot add without a CORS permission, and CORS is never granted.
    """

    def __init__(self, app: ASGIApp):
        self.app, self.turns = app, Turns()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        path, method, started, request_id = scope["path"], scope["method"], time.perf_counter(), uuid.uuid4().hex[:12]
        state = {"status": 500}

        async def out(message: Message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                present = {k.lower() for k, _ in message["headers"]}
                extra = [(k, v) for k, v in HEADERS if k not in present and not (path.startswith("/api/docs") and k == b"content-security-policy")]
                if b"cache-control" not in present:
                    extra.append((b"cache-control", b"no-store"))
                message["headers"] = [*message["headers"], *extra, (b"x-request-id", request_id.encode())]
            await send(message)

        async def refuse(status: int, code: str, message: str) -> None:
            await JSONResponse({"error": {"code": code, "message": message, "details": {}}}, status)(scope, receive, out)

        limit = (settings().max_upload_mb + 1 << 20) if headers.get(b"content-type", b"").startswith(b"multipart/form-data") else 4 << 20
        seen = 0

        async def counted() -> Message:
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise HTTPException(413, "The request is too large")  # FastAPI passes only this type through its body parser
            return message

        try:
            if method not in SAFE and not self._same_site(headers):
                await run_in_threadpool(events.record, "refused_cross_site", None, client_ip(Request(scope)), request_id, path=path[:200], method=method)
                return await refuse(403, "cross_site", "The request did not come from ATLAS")
            length = headers.get(b"content-length", b"0")
            if not length.isdigit() or int(length) > limit:
                return await refuse(413, "body_too_big", "The request is too large")
            key = self._session(headers)
            if key is None:
                await self.app(scope, counted, out)
            elif (turn := self.turns.enter(key)) is None:
                await refuse(429, "rate_limited", "Too many requests at once")
            else:
                try:
                    async with turn:
                        await self.app(scope, counted, out)
                finally:
                    self.turns.leave(key)
        except Exception as e:
            log.exception("request %s failed: %s %s", request_id, method, path)
            await run_in_threadpool(events.record, "server_error", None, None, request_id, path=path[:200], method=method, error=type(e).__name__)
            if state["status"] == 500:
                await refuse(500, "internal_error", "An unexpected error. It is written to the server log.")
        finally:
            # Path only: a query can hold what a person searched for.
            log.info("%s %s %s %s %.0fms", request_id, method, path, state["status"], (time.perf_counter() - started) * 1000)

    @staticmethod
    def _session(headers: dict[bytes, bytes]) -> bytes | None:
        name = COOKIE.encode() + b"="
        return next((c.strip()[len(name):] for c in headers.get(b"cookie", b"").split(b";") if c.strip().startswith(name)), None)

    @staticmethod
    def _same_site(headers: dict[bytes, bytes]) -> bool:
        if headers.get(b"x-atlas-request") != b"1":
            return False
        if headers.get(b"sec-fetch-site", b"same-origin") not in (b"same-origin", b"none"):
            return False
        origin = headers.get(b"origin")
        if not origin:
            return True
        host = headers.get(b"x-forwarded-host") or headers.get(b"host", b"")
        return urlsplit(origin.decode("latin1")).netloc == host.decode("latin1")


def create_app() -> FastAPI:
    docs = not settings().is_production
    app = FastAPI(title="ATLAS API", version="1.0", description="Urban Intelligence & Digital Twin Platform. Errors have one shape: {error: {code, message, details}}. Lists have one shape: {items, total, limit, offset}.",
                  openapi_url="/api/openapi.json" if docs else None, docs_url="/api/docs" if docs else None, redoc_url=None)
    install(app)
    v1 = APIRouter(prefix="/api/v1")
    for module in (auth, organizations, workspaces, data, quality, maps, analysis, scenarios, assistant, collaboration):
        v1.include_router(module.router)

    @v1.get("/meta", tags=["system"])
    def meta(locale: str = "en"):
        lang = "ru" if locale == "ru" else "en"
        return {"categories": [{"key": c, "label": texts.category(c, lang)} for c in CATEGORIES], "roles": ROLES, "permissions": {k: sorted(v) for k, v in PERMISSIONS.items()}, "formats": FORMATS,
                "report_kinds": list(KINDS), "max_upload_mb": settings().max_upload_mb, "registration": settings().allow_registration}

    app.include_router(v1)

    @app.get("/healthz", tags=["system"])
    def health():
        return {"status": "ok"}

    @app.get("/readyz", tags=["system"])
    def ready(db: DB):
        db.execute(select(text("PostGIS_Lib_Version()")))
        return {"status": "ready"}

    app.add_middleware(Guard)
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
app = create_app()
