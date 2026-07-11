from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import httpx

from agentkit.connectors.base import Connector, ConnectorResult
from gonefleek_scraping.config import settings


@dataclass
class JoinFleekConnector(Connector):
    """Fetch joinfleek.com collection and product HTML pages."""

    name: str = "joinfleek"
    base_url: str = field(default_factory=lambda: settings.joinfleek_base_url)
    timeout: float = field(default_factory=lambda: settings.request_timeout)
    request_delay: float = field(
        default_factory=lambda: settings.request_delay_seconds
    )
    user_agent: str = field(default_factory=lambda: settings.user_agent)

    async def fetch(self, *, query: dict[str, Any] | None = None) -> ConnectorResult:
        query = query or {}
        categories = query.get("categories") or settings.default_categories
        max_items = int(query.get("max_items_per_category", settings.max_items_per_category))
        enrich = bool(query.get("enrich_product_details", settings.enrich_product_details))
        request_delay = float(
            query.get("request_delay_seconds", self.request_delay)
        )

        pages: list[dict[str, Any]] = []
        errors: list[str] = []

        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers={"User-Agent": self.user_agent},
            follow_redirects=True,
        ) as client:
            for category in categories:
                collection_url = f"{self.base_url}/collections/{category}"
                try:
                    response = await client.get(collection_url)
                    pages.append({
                        "page_type": "collection",
                        "category": category,
                        "max_items": max_items,
                        "url": collection_url,
                        "html": response.text,
                        "status_code": response.status_code,
                    })
                except Exception as exc:
                    errors.append(f"collection:{category}:{exc}")
                await asyncio.sleep(request_delay)

            product_slugs: list[str] = []
            for page in pages:
                if page.get("page_type") != "collection":
                    continue
                from gonefleek_scraping.parser import extract_collection_slugs

                product_slugs.extend(
                    extract_collection_slugs(page["html"], max_items=max_items)
                )

            if enrich:
                for slug in product_slugs[: max_items * len(categories)]:
                    product_url = f"{self.base_url}{slug}"
                    try:
                        response = await client.get(product_url)
                        pages.append({
                            "page_type": "product",
                            "url": product_url,
                            "html": response.text,
                            "status_code": response.status_code,
                        })
                    except Exception as exc:
                        errors.append(f"product:{slug}:{exc}")
                    await asyncio.sleep(request_delay)

        ok = bool(pages) and not errors
        return ConnectorResult(
            payload={"pages": pages, "errors": errors},
            source=self.name,
            ok=ok,
            metadata={"categories": categories, "page_count": len(pages)},
        )

    async def health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                response = await client.get(self.base_url)
            return response.status_code == 200
        except Exception:
            return False
