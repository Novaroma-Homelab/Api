"""Error responses. /v1 answers with RFC 9457 problem details; legacy paths keep their old bodies."""
from http import HTTPStatus

import httpx
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.health import UpstreamUnavailable

PROBLEM_JSON = "application/problem+json"
V1_PREFIX = "/v1"


def is_v1(request: Request) -> bool:
    path = request.url.path
    return path == V1_PREFIX or path.startswith(V1_PREFIX + "/")


def _title(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def problem(status: int, detail: str | None = None, headers: dict | None = None, **extra) -> JSONResponse:
    body = {"type": "about:blank", "title": _title(status), "status": status, "detail": detail or _title(status)}
    body.update(extra)
    return JSONResponse(status_code=status, content=body, headers=headers, media_type=PROBLEM_JSON)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if not is_v1(request):
            return await http_exception_handler(request, exc)
        detail = exc.detail if isinstance(exc.detail, str) else None
        return problem(exc.status_code, detail, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic's default "input" and context may contain passwords/tokens, so only location and type are returned.
        errors = [{"loc": e["loc"], "type": e["type"], "msg": "Invalid request value"} for e in exc.errors()]
        if not is_v1(request):
            return JSONResponse(status_code=422, content={"detail": errors})
        return problem(422, "Request validation failed", errors=errors)

    @app.exception_handler(httpx.RequestError)
    async def upstream_transport_error(request: Request, exc: httpx.RequestError):
        # Handled exceptions avoid logging URLs with provider keys in tracebacks.
        if not is_v1(request):
            return JSONResponse(status_code=502, content={"detail": "Upstream service unavailable"})
        return problem(502, "Upstream service unavailable")

    @app.exception_handler(UpstreamUnavailable)
    async def upstream_unavailable(request: Request, exc: UpstreamUnavailable):
        # A breaker is open for this upstream: answer at once instead of waiting for another timeout.
        headers = {"Retry-After": str(max(1, exc.retry_in_s))}
        if not is_v1(request):
            return JSONResponse(status_code=503, content={"detail": "Upstream service temporarily unavailable"},
                                headers=headers)
        return problem(503, "Upstream service temporarily unavailable", headers=headers)
