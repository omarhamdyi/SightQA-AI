"""FastAPI application entrypoint for SightQA."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from sightqa.api.deps import get_redis_store
from sightqa.api.routers.auth import router as auth_router
from sightqa.api.routers.cameras import router as cameras_router
from sightqa.api.routers.jobs import router as jobs_router
from sightqa.api.routers.platform import router as platform_router
from sightqa.api.routers.simulator import router as simulator_router
from sightqa.api.routers.team import router as team_router
from sightqa.api.routers.violations import router as violations_router
from sightqa.core.bootstrap import ensure_super_admin
from sightqa.core.config import validate_production_secrets
from sightqa.core.logging import setup_logging
from sightqa.db.session import SessionLocal, get_db
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.services.stream_simulator import stream_simulator

setup_logging()

WEB_INDEX_PATH = Path(__file__).resolve().parent.parent / "web" / "index.html"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Validate production secrets on API startup, bootstrap Super Admin, and clean up simulator."""
    validate_production_secrets()
    db = SessionLocal()
    try:
        ensure_super_admin(db)
    except Exception:
        pass
    finally:
        db.close()
    try:
        yield
    finally:
        stream_simulator.stop_all()


app = FastAPI(
    title="SightQA — Kitchen Hygiene QA API",
    description="Automated Kitchen CCTV Hygiene Compliance & QA Escalation Backend",
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(cameras_router)
app.include_router(violations_router)
app.include_router(jobs_router)
app.include_router(simulator_router)
app.include_router(team_router)
app.include_router(platform_router)


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    """Serve the SightQA web dashboard."""
    return FileResponse(WEB_INDEX_PATH)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Verify that the API service is running."""
    return {"status": "ok"}


@app.get("/health/live", tags=["Health"])
def liveness_check() -> dict[str, str]:
    """Liveness probe confirming the API process is alive."""
    return {"status": "alive"}


@app.get("/health/ready", tags=["Health"])
def readiness_check(
    db: Session = Depends(get_db),
    redis_store: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> dict[str, object]:
    """Readiness probe verifying database and Redis connectivity."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable: {exc}",
        ) from exc
    try:
        if not redis_store.ping():
            raise RuntimeError("Redis ping returned False")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Redis unavailable: {exc}",
        ) from exc
    return {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}
