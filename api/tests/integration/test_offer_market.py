from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.database import Base
from gonefleek.models.entities import InventoryOffer
from gonefleek.schemas import (
    DiscountTierInput,
    BundleCreate,
    BundleComponentInput,
    FillOrKillCreate,
    InventoryOfferCreate,
    OfferPurchaseCreate,
    ParticipantCreate,
    ParticipantRole,
    MatchPreset,
)
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.offer_market import OfferMarketService
from gonefleek.services.offer_pricing import offer_pricing


@pytest.mark.asyncio
async def test_decay_tiers_partial_purchase_and_idempotency(tmp_path: Path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'offers.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Decay Supplier",
                email="decay@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        buyer = await market.create_participant(
            ParticipantCreate(
                name="Decay Buyer",
                email="decay@buyer.synthetic",
                role=ParticipantRole.BUYER,
            )
        )
        offers = OfferMarketService(session)
        created = await offers.create_offer(
            InventoryOfferCreate(
                supplier_id=supplier.id,
                title="Twenty Denim Pieces",
                category="denim",
                quantity=20,
                base_unit_price=100,
                floor_unit_price=80,
                decay_percent=0.10,
                decay_interval_seconds=60,
                tiers=[DiscountTierInput(min_quantity=10, discount_percent=0.10)],
                semantic_tags=["denim", "vintage"],
            )
        )
        offer = await session.get(InventoryOffer, created.id)
        assert offer is not None
        offer.decay_started_at = datetime.now(timezone.utc) - timedelta(seconds=125)
        await session.commit()
        loaded = await offers._load_offer(created.id)
        assert loaded is not None
        quote = offer_pricing.quote(loaded, 10, loaded.tiers)
        assert quote.completed_intervals == 2
        assert quote.decayed_unit_price == 81
        assert quote.effective_unit_price == 80
        assert quote.total_price == 800

        request = OfferPurchaseCreate(
            buyer_id=buyer.id,
            quantity=10,
            idempotency_key="purchase-decay-1",
        )
        purchase = await offers.purchase(created.id, request)
        retry = await offers.purchase(created.id, request)
        assert purchase.id == retry.id
        refreshed = await session.get(InventoryOffer, created.id)
        assert refreshed is not None
        assert refreshed.remaining_quantity == 10

    await engine.dispose()


@pytest.mark.asyncio
async def test_bundle_reserves_sources_and_release_restores_availability(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'bundle.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Bundle Supplier",
                email="bundle@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        service = OfferMarketService(session)
        source_ids: list[int] = []
        for title in ("Denim source", "Tee source"):
            source = await service.create_offer(
                InventoryOfferCreate(
                    supplier_id=supplier.id,
                    title=title,
                    category="mixed",
                    quantity=20,
                    base_unit_price=10,
                    floor_unit_price=6,
                    decay_percent=0,
                    decay_interval_seconds=60,
                )
            )
            source_ids.append(source.id)
        bundle = await service.create_bundle(
            BundleCreate(
                supplier_id=supplier.id,
                title="Reseller starter bundle",
                components=[
                    BundleComponentInput(offer_id=source_ids[0], quantity=5),
                    BundleComponentInput(offer_id=source_ids[1], quantity=5),
                ],
                discount_percent=0.1,
                semantic_tags=["starter", "mixed"],
            )
        )
        offers = {offer.id: offer for offer in await service.list_offers()}
        assert offers[source_ids[0]].reserved_quantity == 5
        assert offers[source_ids[0]].available_quantity == 15
        assert offers[bundle.bundle_offer_id].is_bundle is True
        released = await service.release_bundle(bundle.bundle_offer_id)
        retry = await service.release_bundle(bundle.bundle_offer_id)
        assert released.status == "released"
        assert retry.id == released.id
        offers = {offer.id: offer for offer in await service.list_offers()}
        assert offers[source_ids[0]].reserved_quantity == 0
        assert offers[source_ids[0]].available_quantity == 20
    await engine.dispose()


@pytest.mark.asyncio
async def test_weighted_multi_offer_fill_or_kill_is_atomic_and_repeatable(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fok.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Consignment Supplier",
                email="consignment@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        buyer = await market.create_participant(
            ParticipantCreate(
                name="Consignment Buyer",
                email="consignment@buyer.synthetic",
                role=ParticipantRole.BUYER,
            )
        )
        offers = OfferMarketService(session)
        for index, price in enumerate((8.0, 9.0), start=1):
            await offers.create_offer(
                InventoryOfferCreate(
                    supplier_id=supplier.id,
                    title=f"Vintage Denim Bundle {index}",
                    description="Blue vintage straight leg denim jeans",
                    category="denim",
                    grade="A/B",
                    quantity=10,
                    base_unit_price=price,
                    floor_unit_price=6,
                    decay_percent=0,
                    decay_interval_seconds=3600,
                    semantic_tags=["denim", "jeans", "vintage"],
                )
            )
        request = FillOrKillCreate(
            buyer_id=buyer.id,
            query_text="vintage blue denim jeans",
            semantic_tags=["denim", "vintage"],
            quantity=15,
            target_total=140,
            tolerance_percent=0.05,
            match_preset=MatchPreset.BALANCED,
            idempotency_key="consignment-fill-001",
        )
        result = await offers.fill_or_kill(request)
        retry = await offers.fill_or_kill(request)
        assert result.status == "filled"
        assert retry.id == result.id
        assert sum(fill.quantity for fill in result.fills) == 15
        assert result.final_total is not None and result.final_total <= 147

        killed = await offers.fill_or_kill(
            request.model_copy(
                update={
                    "quantity": 50,
                    "target_total": 10,
                    "idempotency_key": "consignment-kill-001",
                }
            )
        )
        assert killed.status == "killed"
        assert killed.fills == []

    await engine.dispose()
