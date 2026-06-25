"""
App entrypoint. Mounts the JSON API and serves the built React frontend.

On startup: create the SQLite schema and (optionally) start a background import
loop driven by AUTO_IMPORT_INTERVAL.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .api import router
from .config import settings
from .sources import admin_usage, otel, transcripts

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("aitokenadvisor10")

# Frontend build is copied here in the Docker image (see backend/Dockerfile).
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "static"


async def _auto_import_loop() -> None:
    interval = settings.auto_import_interval
    if interval <= 0:
        return
    logger.info("Auto-import every %ss", interval)
    while True:
        try:
            if settings.admin_enabled:
                admin_usage.import_all()
            transcripts.import_all()
            otel.import_all()
        except Exception:  # noqa: BLE001
            logger.exception("auto-import failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    logger.info("DB ready at %s", settings.database_path)
    task = None
    if settings.auto_import_interval > 0:
        task = asyncio.create_task(_auto_import_loop())
    yield
    if task:
        task.cancel()


app = FastAPI(title="aitokenadvisor10", version="0.1.0", lifespan=lifespan)
app.include_router(router)


# Serve the SPA. API routes are registered above; everything else falls through
# to the static build (with index.html for client-side routes).
if FRONTEND_DIR.exists():
    if (FRONTEND_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        candidate = FRONTEND_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        index = FRONTEND_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return JSONResponse({"detail": "frontend not built"}, status_code=404)
else:
    @app.get("/")
    def root():
        return {
            "app": "aitokenadvisor10",
            "note": "Frontend not built. API is at /api/. See /api/health.",
        }
