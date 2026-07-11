from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP

from gonefleek_scraping.api.deps import get_scrape_service
from gonefleek_scraping.config import settings
from gonefleek_scraping.schemas.jobs import AbsorbRequest, ImportRequest, ScrapeJobCreate

mcp = FastMCP(
    "gonefleek-scraper",
    json_response=True,
    streamable_http_path="/",
)


def get_mcp_http_app():
    """Return the streamable-HTTP ASGI app (initializes session manager)."""
    return mcp.streamable_http_app()


@asynccontextmanager
async def mcp_lifespan():
    """Run MCP session manager in the parent FastAPI lifespan."""
    get_mcp_http_app()
    async with mcp._session_manager.run():
        yield


def _service():
    return get_scrape_service()


@mcp.tool()
async def start_scrape(
    categories: list[str] | None = None,
    max_items_per_category: int = 10,
    enrich_product_details: bool = True,
    trigger_import: bool = False,
    request_delay_seconds: float = settings.request_delay_seconds,
) -> dict[str, Any]:
    """Start a background scrape job for joinfleek.com collection pages."""
    config = ScrapeJobCreate(
        categories=categories or ["denim", "y2k", "sportswear", "tees"],
        max_items_per_category=max_items_per_category,
        enrich_product_details=enrich_product_details,
        trigger_import=trigger_import,
        request_delay_seconds=request_delay_seconds,
    )
    job = await _service().start_job(config)
    return job.model_dump(mode="json")


@mcp.tool()
async def get_scrape_job(job_id: str) -> dict[str, Any]:
    """Get status and result for a scrape job."""
    job = await _service().get_job(job_id)
    if job is None:
        return {"error": f"Job not found: {job_id}"}
    return job.model_dump(mode="json")


@mcp.tool()
async def list_scrape_jobs(limit: int = 20) -> list[dict[str, Any]]:
    """List recent scrape jobs."""
    jobs = await _service().list_jobs(limit=limit)
    return [job.model_dump(mode="json") for job in jobs]


@mcp.tool()
async def absorb_more_data(
    categories: list[str] | None = None,
    max_items_per_category: int = 20,
    enrich_product_details: bool = True,
    trigger_import: bool = True,
    request_delay_seconds: float = settings.request_delay_seconds,
) -> dict[str, Any]:
    """Absorb more listing data from joinfleek.com and optionally import to market API."""
    request = AbsorbRequest(
        categories=categories,
        max_items_per_category=max_items_per_category,
        enrich_product_details=enrich_product_details,
        trigger_import=trigger_import,
        request_delay_seconds=request_delay_seconds,
    )
    job = await _service().absorb_more(request)
    return job.model_dump(mode="json")


@mcp.tool()
async def list_scraped_files() -> list[dict[str, Any]]:
    """List exported scraped JSON files."""
    files = await _service().list_exported_files()
    return [f.model_dump(mode="json") for f in files]


@mcp.tool()
async def import_to_market(go_live: bool = False, duration_minutes: int = 60) -> dict[str, Any]:
    """Import all scraped JSON files into the GoneFleek market API."""
    request = ImportRequest(go_live=go_live, duration_minutes=duration_minutes)
    return await _service().import_to_market(request)


@mcp.resource("scraper://status")
async def scraper_status() -> str:
    """Current scraper health and last completed job."""
    health = await _service().health()
    return json.dumps(health.model_dump(mode="json"), indent=2)


@mcp.resource("scraper://files/{filename}")
async def scraper_file(filename: str) -> str:
    """Read an exported scraped JSON file by filename."""
    data = await _service().read_exported_file(filename)
    return json.dumps(data, indent=2)
