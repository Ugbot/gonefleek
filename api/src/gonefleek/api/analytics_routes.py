from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.database import get_session
from gonefleek.schemas import DemoRunRead
from gonefleek.schemas import MarketEvent
from gonefleek.services.event_bus import event_bus
from gonefleek.services.market_analytics import (
    MarketAnalyticsService,
    demo_service,
)

router = APIRouter(prefix="/api/v1", tags=["analytics", "demo"])


@router.get("/market/analytics/summary")
async def market_summary(
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    return await MarketAnalyticsService(session).summary()


@router.get("/market/analytics/timeseries")
async def market_timeseries(
    after_id: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, object]]:
    return await MarketAnalyticsService(session).timeseries(after_id=after_id)


@router.get("/market/analytics/orderbook")
async def market_orderbook(
    category: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    return await MarketAnalyticsService(session).orderbook(category)


@router.get("/market/analytics/semantic-map")
async def semantic_map(
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, object]]:
    return await MarketAnalyticsService(session).semantic_map()


@router.get("/market/analytics/category-flow")
async def category_flow(
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    return await MarketAnalyticsService(session).category_flow()


@router.post("/demo/run", response_model=DemoRunRead)
async def run_demo(seed: int = Query(default=2026)) -> DemoRunRead:
    run = await demo_service.start(seed)
    return DemoRunRead.model_validate(run, from_attributes=True)


@router.post("/simulation/events", status_code=202)
async def simulation_event(payload: dict[str, object]) -> dict[str, bool]:
    await event_bus.publish(
        MarketEvent(event="simulation_actor_action", payload=payload)
    )
    return {"accepted": True}
