import asyncio
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from gonefleek.database import Base
from gonefleek.main import app
from gonefleek.models.entities import (
    AuctionType,
    Bid,
    BidStatus,
    DataSource,
    Lot,
    LotStatus,
    Participant,
    ParticipantRole,
)
from gonefleek.ontology.client import QLeverClient
from gonefleek.ontology.namespaces import ResourceKind
from gonefleek.ontology.sync import OntologyStatus, OntologySyncService

QLEVER_URL = os.getenv("QLEVER_TEST_URL", "http://127.0.0.1:7019")
QLEVER_TOKEN = os.getenv("QLEVER_TEST_ACCESS_TOKEN", "gonefleek-local-development")


@dataclass(slots=True)
class IntegrationContext:
    sessions: async_sessionmaker[AsyncSession]
    query_client: QLeverClient
    participant_id: int
    lot_id: int
    bid_id: int

    def sync_service(self, timeout_seconds: float = 2.0) -> OntologySyncService:
        return OntologySyncService(
            QLeverClient(QLEVER_URL, QLEVER_TOKEN, timeout_seconds),
            self.sessions,
            enabled=True,
            batch_size=10,
            retry_seconds=0.1,
        )


@pytest_asyncio.fixture
async def context(tmp_path: Path) -> AsyncIterator[IntegrationContext]:
    query_client = QLeverClient(QLEVER_URL, QLEVER_TOKEN, 2.0)
    if not await query_client.health():
        await query_client.close()
        pytest.skip("local QLever integration container is not available")

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'market.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with sessions() as session:
        supplier = Participant(
            name="Ontology Supplier",
            email="ontology-supplier@example.test",
            role=ParticipantRole.SUPPLIER,
        )
        buyer = Participant(
            name="Ontology Buyer",
            email="ontology-buyer@example.test",
            role=ParticipantRole.BUYER,
        )
        session.add_all((supplier, buyer))
        await session.flush()
        lot = Lot(
            supplier_id=supplier.id,
            title="Y2K Test Bundle",
            description="Integration ontology inventory",
            category="y2k",
            grade="A/B",
            quantity=24,
            auction_type=AuctionType.ENGLISH,
            status=LotStatus.LIVE,
            reserve_price=100.0,
            ask_price=180.0,
            floor_price=0.0,
            current_price=120.0,
            min_bid_increment=5.0,
            dutch_tick_amount=10.0,
            dutch_tick_seconds=10,
            data_source=DataSource.MANUAL,
        )
        session.add(lot)
        await session.flush()
        bid = Bid(
            lot_id=lot.id,
            buyer_id=buyer.id,
            amount=120.0,
            status=BidStatus.WINNING,
        )
        session.add(bid)
        await session.commit()
        result = IntegrationContext(
            sessions=sessions,
            query_client=query_client,
            participant_id=supplier.id,
            lot_id=lot.id,
            bid_id=bid.id,
        )

    try:
        yield result
    finally:
        await query_client.update("CLEAR SILENT GRAPH <urn:gonefleek:graph:market>")
        await query_client.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_reconciles_market_entities_and_dynamic_taxonomy(
    context: IntegrationContext,
) -> None:
    service = context.sync_service()
    try:
        vocabulary = await context.query_client.query(
            """
            PREFIX gf: <https://gonefleek.local/ontology#>
            PREFIX owl: <http://www.w3.org/2002/07/owl#>
            ASK { gf:Lot a owl:Class }
            """
        )
        assert vocabulary["boolean"] is True

        await service.reconcile()
        assert service.status == OntologyStatus.READY

        result = await context.query_client.query(
            """
            PREFIX gf: <https://gonefleek.local/ontology#>
            PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
            ASK {
              GRAPH <urn:gonefleek:graph:market> {
                <urn:gonefleek:lot:1> a gf:Lot ;
                  gf:suppliedBy <urn:gonefleek:participant:1> ;
                  gf:category ?category .
                <urn:gonefleek:bid:1> gf:bidOn <urn:gonefleek:lot:1> .
                ?category skos:broader gf:VintageClothing ;
                  skos:prefLabel "y2k" .
              }
            }
            """
        )
        assert result["boolean"] is True
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_incrementally_projects_market_status_changes(
    context: IntegrationContext,
) -> None:
    service = context.sync_service()
    await service.start()
    try:
        await service.wait_until_idle()
        async with context.sessions() as session:
            lot = await session.get(Lot, context.lot_id)
            bid = await session.get(Bid, context.bid_id)
            assert lot is not None and bid is not None
            lot.status = LotStatus.MATCHED
            lot.winning_bid_id = bid.id
            bid.status = BidStatus.MATCHED
            await session.commit()

        service.enqueue(ResourceKind.LOT, context.lot_id)
        service.enqueue(ResourceKind.BID, context.bid_id)
        await service.wait_until_idle()

        result = await context.query_client.query(
            """
            PREFIX gf: <https://gonefleek.local/ontology#>
            ASK {
              GRAPH <urn:gonefleek:graph:market> {
                <urn:gonefleek:lot:1> gf:lotStatus gf:MatchedLot ;
                  gf:winningBid <urn:gonefleek:bid:1> .
                <urn:gonefleek:bid:1> gf:bidStatus gf:MatchedBid .
              }
            }
            """
        )
        assert result["boolean"] is True
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_retries_queued_projection_after_real_container_restart(
    context: IntegrationContext,
) -> None:
    container = os.getenv("QLEVER_TEST_CONTAINER")
    runtime = shutil.which("podman")
    if not container or runtime is None:
        pytest.skip("set QLEVER_TEST_CONTAINER to run the outage recovery test")

    service = context.sync_service(timeout_seconds=0.5)
    await service.start()
    await service.wait_until_idle()
    subprocess.run((runtime, "stop", container), check=True, capture_output=True)
    try:
        async with context.sessions() as session:
            lot = await session.get(Lot, context.lot_id)
            assert lot is not None
            lot.current_price = 133.0
            await session.commit()
        service.enqueue(ResourceKind.LOT, context.lot_id)

        await _wait_for_status(service, OntologyStatus.UNAVAILABLE)
        assert service.pending_count == 1

        subprocess.run((runtime, "start", container), check=True, capture_output=True)
        await service.wait_until_idle(timeout_seconds=30.0)
        verification_client = QLeverClient(QLEVER_URL, QLEVER_TOKEN, 2.0)
        try:
            result = await verification_client.query(
                """
                PREFIX gf: <https://gonefleek.local/ontology#>
                ASK {
                  GRAPH <urn:gonefleek:graph:market> {
                    <urn:gonefleek:lot:1> gf:currentPrice ?price .
                    FILTER (?price = 133.0)
                  }
                }
                """
            )
        finally:
            await verification_client.close()
        assert result["boolean"] is True
    finally:
        subprocess.run((runtime, "start", container), check=False, capture_output=True)
        await service.stop()


def test_does_not_expose_sparql_or_graph_management_routes() -> None:
    paths = {
        path
        for route in app.routes
        if (path := getattr(route, "path", None)) is not None
    }
    assert "/api/v1/ontology/query" not in paths
    assert "/api/v1/ontology/reconcile" not in paths
    assert all("sparql" not in path.casefold() for path in paths)


async def _wait_for_status(
    service: OntologySyncService,
    status: OntologyStatus,
    timeout_seconds: float = 10.0,
) -> None:
    async with asyncio.timeout(timeout_seconds):
        while service.status != status:
            await asyncio.sleep(0.02)
