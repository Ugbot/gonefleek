from __future__ import annotations

import argparse
import asyncio
import json
import logging
import uuid

from agentkit.dbos_runtime import DbosRuntime

from gonefleek_scraping.config import settings
from gonefleek_scraping.schemas.jobs import ScrapeJobCreate
from gonefleek_scraping.services.job_store import JobStore
from gonefleek_scraping.services.scrape_service import ScrapeService

logging.basicConfig(level=logging.INFO)

DbosRuntime.bootstrap("gonefleek-scraper")


def _parse_categories(value: str) -> list[str]:
    return [c.strip() for c in value.split(",") if c.strip()]


async def run(args: argparse.Namespace) -> dict:
    store = JobStore(settings.job_db_path.resolve())
    service = ScrapeService(store)
    categories = _parse_categories(args.categories or ",".join(settings.default_categories))
    config = ScrapeJobCreate(
        categories=categories,
        max_items_per_category=args.max_items,
        enrich_product_details=not args.no_enrich,
        trigger_import=args.import_data,
        request_delay_seconds=args.request_delay,
    )
    if args.wait:
        return await service.run_sync(config, session_id=args.session_id)
    job = await service.start_job(config)
    while True:
        current = await service.get_job(job.id)
        if current is None:
            break
        if current.status.value in {"completed", "failed"}:
            return current.result or {"status": current.status.value, "error": current.error}
        await asyncio.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape joinfleek.com listings into GoneFleek API")
    parser.add_argument(
        "--categories",
        type=str,
        default=",".join(settings.default_categories),
        help="Comma-separated collection slugs (e.g. denim,y2k)",
    )
    parser.add_argument("--max-items", type=int, default=settings.max_items_per_category)
    parser.add_argument(
        "--request-delay",
        type=float,
        default=settings.request_delay_seconds,
        help="Seconds between HTTP requests (default: slow crawl)",
    )
    parser.add_argument("--import", dest="import_data", action="store_true", help="POST to API after export")
    parser.add_argument("--no-enrich", action="store_true", help="Skip product detail enrichment")
    parser.add_argument("--session-id", type=str, default=None)
    parser.add_argument("--wait", action="store_true", default=True, help="Wait for job completion")
    args = parser.parse_args()

    result = asyncio.run(run(args))
    print(json.dumps({
        "status": result.get("status"),
        "listing_count": len(result.get("listings", [])),
        "export_result": result.get("export_result"),
        "import_result": result.get("import_result"),
        "error": result.get("error"),
    }, indent=2, default=str))

    if result.get("status") != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
