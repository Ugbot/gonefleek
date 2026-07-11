from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from agentkit.connectors.base import ConnectorRegistry
from agentkit.data.tiers import DataRecord, DataStore, DataTier, promote
from agentkit.goap import _hashable_fact_value
from agentkit.htn import TaskNetworkState
from agentkit.ingestors import BatchIngestor, IngestMode, Ingestor

from gonefleek_scraping.config import settings


@dataclass
class ScrapeBatchIngestor(BatchIngestor):
    """Batch ingestor that forwards pipeline categories to the connector query."""

    async def ingest(self, state: TaskNetworkState) -> list[DataRecord]:
        conn = self.registry.get(self.connector)
        query = {
            "session_id": state.get("session_id", ""),
            "categories": [
                c.strip()
                for c in str(state.get("categories", "")).split(",")
                if c.strip()
            ],
            "max_items_per_category": int(
                state.get("max_items_per_category", 10)
            ),
            "enrich_product_details": bool(
                state.get("enrich_product_details", False)
            ),
            "request_delay_seconds": float(
                state.get("request_delay_seconds", settings.request_delay_seconds)
            ),
        }
        result = await conn.fetch(query=query)
        payload = result.payload
        if self.normalize is not None:
            payload = self.normalize(payload, self.name)

        record = DataRecord(
            tier=DataTier.RAW,
            key=self.record_key,
            payload=payload,
            source=self.name,
            ingested_at=time.time(),
            metadata={"trigger": self.last_trigger, "ok": result.ok},
        )
        self.store.put(record)
        records = [record]

        for fact_key, payload_field in self.auto_promote.items():
            if payload_field == "*":
                value = payload if _hashable_fact_value(payload) else True
                promoted = promote(
                    self.store,
                    record,
                    fact_key=fact_key,
                    transform=lambda _p, v=value: v,
                )
                records.append(promoted)
        return records


from agentkit.ingestion.hub import IngestionHub
from agentkit.sensors import PollingSensor

from gonefleek_scraping.connectors.joinfleek import JoinFleekConnector


def build_scrape_hub(session_id: str) -> IngestionHub:
    hub = IngestionHub(session_id=session_id, namespace="gonefleek-scraper")
    hub.connectors.register(JoinFleekConnector())
    assert hub.store is not None

    ingestor = ScrapeBatchIngestor(
        name="joinfleek_fetch",
        connector="joinfleek",
        registry=hub.connectors,
        store=hub.store,
        record_key="joinfleek_pages",
        auto_promote={"pages_fetched": "*"},
    )
    hub.add_ingestor(ingestor.trigger("scrape"))
    hub.add_sensor(
        PollingSensor(
            name="joinfleek_sensor",
            connector="joinfleek",
            registry=hub.connectors,
            board=hub.blackboard,
        )
    )
    return hub
