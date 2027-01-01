import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from app.api.v1 import agents, applications, auth, communication, jobs, profile, resumes, users
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import AppError
from app.core.logging import configure_logging, request_id_var
from app.core.redis import get_redis

log = logging.getLogger("app.http")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    yield
    get_engine().dispose()


def _error(
    status: int, code: str, message: str, details: dict | None = None, headers: dict | None = None
) -> JSONResponse:
    body = {"code": code, "message": message, "details": details or {}, "request_id": request_id_var.get()}
    return JSONResponse({"error": body}, status, headers)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="CareerSync AI API", version="0.1.0", lifespan=lifespan,
        description="Sign in at POST /api/v1/auth/login and send the access token as a Bearer token.",
        docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
    )  # fmt: skip

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        given = request.headers.get("x-request-id", "")
        request_id = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else uuid.uuid4().hex
        token, started = request_id_var.set(request_id), time.monotonic()
        try:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("unhandled error in %s %s", request.method, request.url.path)
                response = _error(
                    500, "internal_error", "Something went wrong. Quote the request id if you report this."
                )
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers.setdefault("X-Frame-Options", "DENY")
            log.info(
                "%s %s %s %dms",
                request.method,
                request.url.path,
                response.status_code,
                (time.monotonic() - started) * 1000,
            )
            return response
        finally:
            request_id_var.reset(token)

    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )  # fmt: skip

    @app.exception_handler(AppError)
    def app_error(_: Request, exc: AppError):
        headers = {"Retry-After": str(exc.details["retry_after"])} if "retry_after" in exc.details else None
        if exc.status_code == 401:
            headers = {"WWW-Authenticate": "Bearer"}
        return _error(exc.status_code, exc.code, exc.message, exc.details, headers)

    @app.exception_handler(RequestValidationError)
    def validation_error(_: Request, exc: RequestValidationError):
        # Never echo the input: it may be a password.
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "message": e["msg"].removeprefix("Value error, ")}
                  for e in exc.errors()]  # fmt: skip
        return _error(422, "validation_error", "Some fields are not valid", {"fields": fields})

    @app.exception_handler(HTTPException)
    def http_error(_: Request, exc: HTTPException):
        return _error(
            exc.status_code,
            "not_found" if exc.status_code == 404 else "http_error",
            str(exc.detail),
            headers=exc.headers,
        )

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        """The process is up."""
        return {"status": "ok"}

    @app.get("/api/ready", tags=["system"])
    def ready():
        """The process can reach what it depends on."""
        checks = {}
        for name, check in (("database", _check_database), ("redis", lambda: get_redis().ping())):
            try:
                check()
                checks[name] = "ok"
            except Exception as exc:
                log.warning("readiness: %s failed: %s", name, type(exc).__name__)
                checks[name] = "unavailable"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ok" if ok else "unavailable", "checks": checks}, 200 if ok else 503)

    v1 = APIRouter(prefix="/api/v1")
    for router in (
        auth.router, auth.refresh_router, users.router, profile.router, resumes.router, jobs.router, jobs.match_router,
        agents.router, agents.mcp_router, agents.automation_router, applications.router, applications.approval_router,
        communication.email_router, communication.integration_router, communication.interview_router,
        communication.analytics_router, communication.notification_router,
    ):  # fmt: skip
        v1.include_router(router)
    app.include_router(v1)
    return app


def _check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))


app = create_app()
