from __future__ import annotations

from typing import Any

from gonefleek.cache import cyredis as store
from gonefleek.config import settings


class CacheService:
    def __init__(self) -> None:
        self._ttl = settings.cache_ttl_seconds

    def backend(self) -> str:
        return store.cache_backend_name()

    def get_lots(self, status: str | None) -> list[dict[str, Any]] | None:
        key = f"lots:all:{status or 'all'}"
        return store.get_json(key)

    def set_lots(self, status: str | None, lots: list[dict[str, Any]]) -> None:
        key = f"lots:all:{status or 'all'}"
        store.set_json(key, lots, ttl_seconds=self._ttl)

    def get_lot(self, lot_id: int) -> dict[str, Any] | None:
        return store.get_json(f"lots:{lot_id}")

    def set_lot(self, lot_id: int, lot: dict[str, Any]) -> None:
        store.set_json(f"lots:{lot_id}", lot, ttl_seconds=self._ttl)

    def get_bids(self, lot_id: int) -> list[dict[str, Any]] | None:
        return store.get_json(f"bids:{lot_id}")

    def set_bids(self, lot_id: int, bids: list[dict[str, Any]]) -> None:
        store.set_json(f"bids:{lot_id}", bids, ttl_seconds=self._ttl)

    def invalidate_lots(self, lot_id: int | None = None) -> None:
        store.delete_pattern("lots:all:")
        if lot_id is not None:
            store.delete(f"lots:{lot_id}")
            store.delete(f"bids:{lot_id}")

    def append_market_event(self, event: dict[str, Any]) -> None:
        store.append_feed_event(event)

    def get_market_feed(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return store.get_feed_events(limit=limit)

    def set_scrape_status(self, status: dict[str, Any]) -> None:
        store.set_json("scrape:status", status, ttl_seconds=self._ttl * 4)

    def get_scrape_status(self) -> dict[str, Any] | None:
        return store.get_json("scrape:status")


cache_service = CacheService()
