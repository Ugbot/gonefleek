import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from gonefleek.schemas import MarketEvent


class EventBus:
    def __init__(self) -> None:
        self._global_subscribers: list[Callable[[MarketEvent], Awaitable[None]]] = []
        self._lot_subscribers: dict[int, list[Callable[[MarketEvent], Awaitable[None]]]] = (
            defaultdict(list)
        )
        self._lock = asyncio.Lock()

    async def subscribe_global(
        self, handler: Callable[[MarketEvent], Awaitable[None]]
    ) -> None:
        async with self._lock:
            self._global_subscribers.append(handler)

    async def unsubscribe_global(
        self, handler: Callable[[MarketEvent], Awaitable[None]]
    ) -> None:
        async with self._lock:
            if handler in self._global_subscribers:
                self._global_subscribers.remove(handler)

    async def subscribe_lot(
        self, lot_id: int, handler: Callable[[MarketEvent], Awaitable[None]]
    ) -> None:
        async with self._lock:
            self._lot_subscribers[lot_id].append(handler)

    async def unsubscribe_lot(
        self, lot_id: int, handler: Callable[[MarketEvent], Awaitable[None]]
    ) -> None:
        async with self._lock:
            handlers = self._lot_subscribers.get(lot_id, [])
            if handler in handlers:
                handlers.remove(handler)

    async def publish(self, event: MarketEvent) -> None:
        async with self._lock:
            handlers = list(self._global_subscribers)
            if event.lot_id is not None:
                handlers.extend(self._lot_subscribers.get(event.lot_id, []))

        await asyncio.gather(*(handler(event) for handler in handlers), return_exceptions=True)

        from gonefleek.cache import cache_service

        cache_service.append_market_event(event.model_dump(mode="json"))


event_bus = EventBus()
