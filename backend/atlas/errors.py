"""One error shape for the whole API: {"error": {"code", "message", "details"}}."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException


class AtlasError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details or {}


def not_found(what: str = "Object") -> AtlasError:
    # Also used when the caller has no access, so the existence of other tenants' data is not revealed.
    return AtlasError("not_found", f"{what} not found", 404)


def forbidden(message: str = "Your role does not allow this action") -> AtlasError:
    return AtlasError("forbidden", message, 403)


def _body(code, message, details=None):
    return {"error": {"code": code, "message": message, "details": details or {}}}


def install(app: FastAPI) -> None:
    @app.exception_handler(AtlasError)
    async def _atlas(_: Request, e: AtlasError):
        headers = {"Retry-After": str(e.details["retry_after"])} if "retry_after" in e.details else None
        return JSONResponse(_body(e.code, e.message, e.details), e.status, headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 413: "body_too_big"}.get(e.status_code, "http_error")
        return JSONResponse(_body(code, str(e.detail)), e.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        # The rejected input is left out: it may hold a password.
        fields = [{"field": ".".join(str(p) for p in x["loc"][1:]), "message": x["msg"]} for x in e.errors()[:20]]
        return JSONResponse(_body("validation_error", "Some fields are not valid", {"fields": fields}), 422)

    @app.exception_handler(DataError)
    async def _data(_: Request, e: DataError):
        # PostgreSQL refused the value itself: a NUL character in a text, a number out of range.
        logging.getLogger("atlas.api").warning("value refused by the database: %s", type(e.orig).__name__)
        return JSONResponse(_body("invalid_value", "A field holds a character or number that cannot be stored"), 422)

    @app.exception_handler(PoolTimeout)
    async def _busy(_: Request, e: PoolTimeout):
        return JSONResponse(_body("busy", "The server is busy, try again in a moment"), 503, {"Retry-After": "5"})
