from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.database import Base
from gonefleek.schemas import (
    FillOrKillCreate,
    InventoryOfferCreate,
    MatchPreset,
    ParticipantCreate,
    ParticipantRole,
)
from gonefleek.services.market_analytics import MarketAnalyticsService
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.offer_market import OfferMarketService


@pytest.mark.asyncio
async def test_analytics_reflect_real_offer_and_consignment_activity(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'analytics.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Analytics Seller",
                email="analytics@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        buyer = await market.create_participant(
            ParticipantCreate(
                name="Analytics Buyer",
                email="analytics@buyer.synthetic",
                role=ParticipantRole.BUYER,
            )
        )
        offers = OfferMarketService(session)
        await offers.create_offer(
            InventoryOfferCreate(
                supplier_id=supplier.id,
                title="Analytics Denim",
                description="Vintage denim jeans",
                category="denim",
                quantity=20,
                base_unit_price=8,
                floor_unit_price=5,
                decay_percent=0,
                decay_interval_seconds=60,
                semantic_tags=["denim"],
            )
        )
        await offers.fill_or_kill(
            FillOrKillCreate(
                buyer_id=buyer.id,
                query_text="denim",
                semantic_tags=["denim"],
                quantity=5,
                target_total=50,
                tolerance_percent=0,
                match_preset=MatchPreset.BALANCED,
                idempotency_key="analytics-order-1",
            )
        )
        analytics = MarketAnalyticsService(session)
        first_points = await analytics.snapshot(
            simulator_side="demand", strategy="balanced"
        )
        last_id = max(point.id for point in first_points)
        await analytics.snapshot(simulator_side="supply", strategy="patient")
        deltas = await analytics.timeseries(after_id=last_id)
        summary = await analytics.summary()
        orderbook = await analytics.orderbook("denim")
        flow = await analytics.category_flow()
        semantic = await analytics.semantic_map()
        assert summary["sold_units"] >= 5
        assert orderbook["asks"]
        assert flow["links"]
        assert semantic
        assert deltas
        assert all(int(point["id"]) > last_id for point in deltas)
    await engine.dispose()
