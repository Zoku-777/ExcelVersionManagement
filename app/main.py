"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, config, permissions
from .database import Base, SessionLocal, engine
from .routers import auth, projects, roles, users
from .seed import seed_database

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("evm")

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.ensure_dirs()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
    # One-time cleanup of orphaned version files from removed projects.
    logger.info("data directory: %s", config.DATA_DIR)
    logger.info("database: %s", config.DB_PATH)
    yield


app = FastAPI(
    title="Excel Version Management",
    version=__version__,
    description="Manage Excel workbooks as versioned projects with a full audit trail.",
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.exception_handler(RequestValidationError)
async def _validation_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    location = ".".join(str(part) for part in first.get("loc", [])[1:]) or "body"
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "validation.error",
                "message": first.get("msg", "Invalid request"),
                "params": {"field": location},
            }
        },
    )


@app.exception_handler(StarletteHTTPException)
async def _http_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail:
        return JSONResponse(status_code=exc.status_code, content={"detail": detail})
    if exc.status_code == 404:
        detail = {
            "code": "http.not_found",
            "message": "Resource not found",
            "params": {},
        }
    elif exc.status_code == 405:
        detail = {
            "code": "http.method_not_allowed",
            "message": "Method not allowed",
            "params": {},
        }
    else:
        detail = {"code": "http.error", "message": str(detail), "params": {}}
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.get("/api/health")
def health() -> dict:
    # Make the container health check meaningful: a running process with an
    # unusable database must report unhealthy rather than accepting traffic.
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__}


@app.get("/api/meta")
def meta() -> dict:
    return {
        "version": __version__,
        "permissions": permissions.PERMISSION_CATALOGUE,
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "max_sheet_rows": config.MAX_SHEET_ROWS,
    }


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(roles.router)
app.include_router(projects.router)

if STATIC_DIR.exists():

    class SPAStaticFiles(StaticFiles):
        """Serve the SPA shell, but always revalidate so upgrades are picked up.

        The assets are tiny and served from the same host; the browser caching
        them stale after a container upgrade is far more annoying than the
        extra 304 round-trips.
        """

        async def get_response(self, path: str, scope):  # type: ignore[override]
            response = await super().get_response(path, scope)
            if response.status_code == 200:
                response.headers["Cache-Control"] = "no-cache"
            return response

    app.mount("/", SPAStaticFiles(directory=str(STATIC_DIR), html=True), name="static")
else:  # pragma: no cover - only when the static assets are missing
    logger.warning("static directory not found at %s", STATIC_DIR)
