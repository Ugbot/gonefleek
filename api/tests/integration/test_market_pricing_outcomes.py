from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.database import Base
from gonefleek.models.entities import ObservationSource, PriceObservation
from gonefleek.schemas import (
    AuctionType,
    BidCreate,
    LotCreate,
    ParticipantCreate,
    ParticipantRole,
)
from gonefleek.services.market_maker import MarketMakerService


@pytest.mark.asyncio
async def test_english_and_dutch_matches_create_transaction_evidence(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'outcomes.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Outcome Supplier",
                email="outcome@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        buyer = await market.create_participant(
            ParticipantCreate(
                name="Outcome Buyer",
                email="outcome@buyer.synthetic",
                role=ParticipantRole.BUYER,
            )
        )
        english = await market.create_lot(
            LotCreate(
                supplier_id=supplier.id,
                title="English Denim Outcome",
                category="denim",
                quantity=20,
                auction_type=AuctionType.ENGLISH,
                reserve_price=160,
                ask_price=200,
            )
        )
        dutch = await market.create_lot(
            LotCreate(
                supplier_id=supplier.id,
                title="Dutch Denim Outcome",
                category="denim",
                quantity=20,
                auction_type=AuctionType.DUTCH,
                reserve_price=160,
                ask_price=200,
                floor_price=140,
            )
        )
        await market.go_live(english.id)
        await market.go_live(dutch.id)
        await market.place_bid(
            english.id,
            BidCreate(buyer_id=buyer.id, amount=200),
        )
        await market.place_bid(
            dutch.id,
            BidCreate(buyer_id=buyer.id, amount=200),
        )

        count = await session.scalar(
            select(func.count(PriceObservation.id)).where(
                PriceObservation.source == ObservationSource.AUCTION_MATCH
            )
        )
        assert count == 2
        unit_prices = list(
            (
                await session.execute(
                    select(PriceObservation.unit_price).order_by(PriceObservation.id)
                )
            )
            .scalars()
            .all()
        )
        assert unit_prices == [10.0, 10.0]

    await engine.dispose()
