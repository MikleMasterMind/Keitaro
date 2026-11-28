from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine

from keitaro_app.api.routes import router
from keitaro_app.config import ADMIN_API_PATH, Settings
from keitaro_app.integrations.keitaro import Tracker, TrackerError
from keitaro_app.services.campaigns import CampaignService
from keitaro_app.services.errors import ServiceError
from keitaro_app.services.offers import OfferService

WEB = Path(__file__).with_name("web")


def create_app(
    settings: Settings | None = None, *, tracker_transport: httpx.BaseTransport | None = None
) -> FastAPI:
    """Build the FastAPI app and optionally inject a tracker transport for tests."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Open the tracker client and database engine for the lifetime of the app."""
        config = settings or Settings.from_env()
        engine = create_engine(config.database_url, pool_pre_ping=True)
        try:
            with httpx.Client(
                base_url=f"{config.tracker_url}{ADMIN_API_PATH}/",
                headers={"Api-Key": config.api_key, "Accept": "application/json"},
                timeout=httpx.Timeout(10, connect=5),
                transport=tracker_transport,
            ) as client:
                tracker = Tracker(client)
                app.state.tracker = tracker
                app.state.campaign_service = CampaignService(tracker, engine)
                app.state.offer_service = OfferService(tracker, engine, config.report_timezone)
                yield
        finally:
            engine.dispose()

    app = FastAPI(title="Keitaro Campaign Manager", lifespan=lifespan)
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        """Serve the entry point for the campaign manager interface."""
        return FileResponse(WEB / "index.html")

    @app.exception_handler(ServiceError)
    async def service_error(_request: Request, error: ServiceError) -> JSONResponse:
        """Return a user-facing service error with its assigned HTTP status."""
        return JSONResponse({"detail": str(error)}, status_code=error.status)

    @app.exception_handler(TrackerError)
    async def tracker_error(_request: Request, error: TrackerError) -> JSONResponse:
        """Expose missing tracker records as 404 and other tracker failures as 502."""
        return JSONResponse({"detail": str(error)}, status_code=404 if error.status == 404 else 502)

    return app


app = create_app()
