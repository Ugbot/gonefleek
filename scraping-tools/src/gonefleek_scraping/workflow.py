from __future__ import annotations

from typing import Any

from agentkit.async_orchestrator import AsyncAgentOrchestrator
from agentkit.async_saga import async_durable_workflow
from agentkit.htn import HtnPlanner, Method, Operator, TaskNetworkState

from gonefleek_scraping.config import settings
from gonefleek_scraping.ingest import build_scrape_hub
from gonefleek_scraping.steps import (
    store_export_result,
    store_fetch_result,
    store_import_result,
    store_parsed_listings,
)


def build_scrape_planner(*, trigger_import: bool = False) -> HtnPlanner:
    planner = HtnPlanner()
    subtasks = ["fetch_pages", "parse_listings", "export_dataset"]
    if trigger_import:
        subtasks.append("trigger_api_import")
    planner.add_method(Method(task="scrape_listings", subtasks=subtasks))
    planner.add_operator(Operator(task="fetch_pages", execute=lambda s, _: store_fetch_result(s)))
    planner.add_operator(Operator(task="parse_listings", execute=lambda s, _: store_parsed_listings(s)))
    planner.add_operator(Operator(task="export_dataset", execute=lambda s, _: store_export_result(s)))
    planner.add_operator(Operator(task="trigger_api_import", execute=lambda s, _: store_import_result(s)))
    return planner


@async_durable_workflow(name="gonefleek_scrape_workflow")
async def run_scrape_workflow(
    session_id: str,
    categories: str,
    *,
    max_items_per_category: int = 10,
    trigger_import: bool = False,
    enrich_product_details: bool | None = None,
    request_delay_seconds: float | None = None,
) -> dict[str, Any]:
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
    planner = build_scrape_planner(trigger_import=trigger_import)
    hub = build_scrape_hub(session_id)

    orchestrator = AsyncAgentOrchestrator(
        planner,
        "scrape_listings",
        ingestion_hub=hub,
    )
    state = TaskNetworkState(
        facts={
            "session_id": session_id,
            "categories": categories,
            "max_items_per_category": max_items_per_category,
            "enrich_product_details": enrich,
            "trigger_import": trigger_import,
            "request_delay_seconds": request_delay,
        }
    )
    outcome = await orchestrator.run(state)
    return {
        "status": outcome.status,
        "plan": outcome.plan,
        "listings": state.get("listings", []),
        "export_result": state.get("export_result"),
        "import_result": state.get("import_result"),
        "ingestion_metadata": getattr(outcome, "ingestion_metadata", None),
        "error": outcome.error,
    }
