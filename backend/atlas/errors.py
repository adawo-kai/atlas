"""One error shape for the whole API: {"error": {"code", "message", "details"}}."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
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
