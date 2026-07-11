import os
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.database import Base
from gonefleek.ontology.client import QLeverClient
from gonefleek.ontology.sync import OntologySyncService
from gonefleek.schemas import (
    BundleComponentInput,
    BundleCreate,
    FillOrKillCreate,
    InventoryOfferCreate,
    MatchPreset,
    ParticipantCreate,
    ParticipantRole,
)
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.offer_market import OfferMarketService

URL = os.getenv("QLEVER_TEST_URL", "http://127.0.0.1:7019")
TOKEN = os.getenv("QLEVER_TEST_ACCESS_TOKEN", "gonefleek-local-development")


@pytest.mark.asyncio
async def test_offers_and_consignments_project_to_qlever(tmp_path: Path) -> None:
    probe = QLeverClient(URL, TOKEN, 2)
    if not await probe.health():
        await probe.close()
        pytest.skip("QLever is unavailable")
    await probe.close()
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'offer-graph.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        market = MarketMakerService(session)
        supplier = await market.create_participant(
            ParticipantCreate(
                name="Graph Supplier",
                email="graph-offer@supplier.synthetic",
                role=ParticipantRole.SUPPLIER,
            )
        )
        buyer = await market.create_participant(
            ParticipantCreate(
                name="Graph Buyer",
                email="graph-offer@buyer.synthetic",
                role=ParticipantRole.BUYER,
            )
        )
        offers = OfferMarketService(session)
        first = await offers.create_offer(
            InventoryOfferCreate(
                supplier_id=supplier.id,
                title="Graph Denim",
                category="denim",
                quantity=10,
                base_unit_price=8,
                floor_unit_price=6,
                decay_percent=0,
                decay_interval_seconds=60,
                semantic_tags=["denim"],
            )
        )
        second = await offers.create_offer(
            InventoryOfferCreate(
                supplier_id=supplier.id,
                title="Graph Tees",
                category="tees",
                quantity=10,
                base_unit_price=6,
                floor_unit_price=4,
                decay_percent=0,
                decay_interval_seconds=60,
                semantic_tags=["tees"],
            )
        )
        await offers.create_bundle(
            BundleCreate(
                supplier_id=supplier.id,
                title="Graph Bundle",
                components=[
                    BundleComponentInput(offer_id=first.id, quantity=2),
                    BundleComponentInput(offer_id=second.id, quantity=2),
                ],
            )
        )
        order = await offers.fill_or_kill(
            FillOrKillCreate(
                buyer_id=buyer.id,
                query_text="denim",
                semantic_tags=["denim"],
                quantity=5,
                target_total=50,
                tolerance_percent=0,
                match_preset=MatchPreset.BALANCED,
                idempotency_key="graph-consignment-1",
            )
        )
        assert order.status == "filled"

    sync = OntologySyncService(
        QLeverClient(URL, TOKEN, 2),
        sessions,
        enabled=True,
        batch_size=50,
        retry_seconds=0.1,
    )
    query = QLeverClient(URL, TOKEN, 2)
    try:
        await sync.reconcile()
        result = await query.query(
            """
            PREFIX gf: <https://gonefleek.local/ontology#>
            ASK {
              GRAPH <urn:gonefleek:graph:market> {
                ?offer a gf:InventoryOffer .
                ?order a gf:ConsignmentOrder .
                ?fill a gf:ConsignmentFill ; gf:partOfConsignment ?order .
                ?bundle a gf:CompositeOffer .
                ?component a gf:BundleComponent ; gf:partOfBundle ?bundle .
              }
            }
            """
        )
        assert result["boolean"] is True
    finally:
        await query.close()
        await sync.stop()
        await engine.dispose()
