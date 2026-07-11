from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from agentkit.dbos_runtime import DbosRuntime
from fastapi import FastAPI

from gonefleek_scraping.api.deps import get_job_store
from gonefleek_scraping.api.routes import router as api_router
from gonefleek_scraping.config import settings
from gonefleek_scraping.mcp.server import get_mcp_http_app, mcp_lifespan

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    DbosRuntime.bootstrap("gonefleek-scraper")
    get_job_store()
    logger.info(
        "GoneFleek scraper started on %s:%s (mcp=%s)",
        settings.api_host,
        settings.api_port,
        settings.mcp_enabled,
    )
    if settings.mcp_enabled:
        async with mcp_lifespan():
            yield
    else:
        yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="GoneFleek Scraper",
        description="Standalone joinfleek.com scraper with REST control API and MCP",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.include_router(api_router)

    if settings.mcp_enabled:
        app.mount("/mcp", get_mcp_http_app())

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run(
        "gonefleek_scraping.app:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
    )


if __name__ == "__main__":
    run()
