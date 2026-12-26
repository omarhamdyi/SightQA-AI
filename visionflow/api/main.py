"""FastAPI application entrypoint for VisionFlow."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from visionflow.api.routers.auth import router as auth_router
from visionflow.api.routers.jobs import router as jobs_router
from visionflow.core.logging import setup_logging

setup_logging()

WEB_INDEX_PATH = Path(__file__).resolve().parent.parent / "web" / "index.html"

app = FastAPI(
    title="VisionFlow API",
    description="Smart Traffic & Crowd Video Analysis Backend",
    version="0.1.0",
)

app.include_router(auth_router)
app.include_router(jobs_router)


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    """Serve the VisionFlow web dashboard."""
    return FileResponse(WEB_INDEX_PATH)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Verify that the API service is running."""
    return {"status": "ok"}
