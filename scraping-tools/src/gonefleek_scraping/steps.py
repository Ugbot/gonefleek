from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx

from agentkit.async_saga import async_agent_step
from agentkit.htn import TaskNetworkState

from gonefleek_scraping.config import settings
from gonefleek_scraping.parser import parse_pages


@async_agent_step(retries_allowed=True, max_attempts=2)
async def fetch_pages_step(
    session_id: str,
    categories: str,
    max_items: int,
    *,
    enrich_product_details: bool | None = None,
    request_delay_seconds: float | None = None,
) -> dict[str, Any]:
    from gonefleek_scraping.connectors.joinfleek import JoinFleekConnector

    enrich = (
        settings.enrich_product_details
        if enrich_product_details is None
        else enrich_product_details
    )
    request_delay = (
        settings.request_delay_seconds
        if request_delay_seconds is None
        else request_delay_seconds
    )
    connector = JoinFleekConnector()
    category_list = [c.strip() for c in categories.split(",") if c.strip()]
    result = await connector.fetch(
        query={
            "categories": category_list,
            "max_items_per_category": max_items,
            "enrich_product_details": enrich,
            "request_delay_seconds": request_delay,
        }
    )
    payload = result.payload if isinstance(result.payload, dict) else {}
    return {
        "pages": payload.get("pages", []),
        "errors": payload.get("errors", []),
        "ok": result.ok,
    }


@async_agent_step(retries_allowed=False)
async def parse_listings_step(
    session_id: str, fetch_result: dict[str, Any]
) -> list[dict[str, Any]]:
    pages = fetch_result.get("pages", [])
    listings = parse_pages(pages)
    return listings


@async_agent_step(retries_allowed=False)
async def export_dataset_step(
    session_id: str, listings: list[dict[str, Any]]
) -> dict[str, Any]:
    output_dir = settings.scrape_output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"scrape_{timestamp}.json"
    output_path = output_dir / filename

    dataset = {
        "source": "joinfleek.com",
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "listings": listings,
    }
    output_path.write_text(json.dumps(dataset, indent=2), encoding="utf-8")
    return {
        "filename": filename,
        "path": str(output_path),
        "listing_count": len(listings),
    }


@async_agent_step(retries_allowed=True, max_attempts=2)
async def trigger_api_import_step(
    session_id: str, export_result: dict[str, Any]
) -> dict[str, Any]:
    url = f"{settings.api_base_url.rstrip('/')}/api/v1/data/scraped/import"
    filename = export_result.get("filename")
    if not filename:
        return {"ok": False, "detail": "export did not produce a filename"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            json={
                "filename": filename,
                "go_live": False,
                "duration_minutes": 60,
            },
        )
    if response.status_code >= 400:
        return {
            "ok": False,
            "status_code": response.status_code,
            "detail": response.text,
        }
    return {"ok": True, "result": response.json()}


async def store_fetch_result(state: TaskNetworkState) -> dict[str, Any]:
    enrich = bool(state.get("enrich_product_details", settings.enrich_product_details))
    outcome = await fetch_pages_step(
        state.get("session_id", ""),
        state.get("categories", ",".join(settings.default_categories)),
        int(state.get("max_items_per_category", settings.max_items_per_category)),
        enrich_product_details=enrich,
        request_delay_seconds=float(
            state.get("request_delay_seconds", settings.request_delay_seconds)
        ),
    )
    state.set("fetch_result", outcome)
    return outcome


async def store_parsed_listings(state: TaskNetworkState) -> list[dict[str, Any]]:
    fetch_result = state.get("fetch_result", {})
    listings = await parse_listings_step(state.get("session_id", ""), fetch_result)
    state.set("listings", listings)
    return listings


async def store_export_result(state: TaskNetworkState) -> dict[str, Any]:
    listings = state.get("listings", [])
    outcome = await export_dataset_step(state.get("session_id", ""), listings)
    state.set("export_result", outcome)
    return outcome


async def store_import_result(state: TaskNetworkState) -> dict[str, Any]:
    if not state.get("trigger_import", False):
        return {"ok": True, "skipped": True}
    export_result = state.get("export_result", {})
    outcome = await trigger_api_import_step(state.get("session_id", ""), export_result)
    state.set("import_result", outcome)
    return outcome
