from __future__ import annotations

from fastapi import FastAPI

from app.config import settings
from app.routes.records import router as records_router

app = FastAPI(
    title="Khai Tracker API",
    version="0.0.0",
    description="Scaffold API. Not for clinical use until safety review is complete.",
)
app.include_router(records_router)


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "ok": True,
        "service": "khai-tracker-server",
        "environment": settings.environment,
    }
