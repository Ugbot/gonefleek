import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.database import Base
from gonefleek.models.entities import ObservationSource, PriceObservation
from gonefleek.ontology.client import QLeverClient
from gonefleek.ontology.sync import OntologyStatus, OntologySyncService
from gonefleek.services.price_discovery import PriceDiscoveryService

QLEVER_URL = os.getenv("QLEVER_TEST_URL", "http://127.0.0.1:7019")
QLEVER_TOKEN = os.getenv("QLEVER_TEST_ACCESS_TOKEN", "gonefleek-local-development")


@pytest.mark.asyncio
async def test_qlever_cohort_blends_scraped_asks_with_market_outcomes(
    tmp_path: Path,
) -> None:
    probe = QLeverClient(QLEVER_URL, QLEVER_TOKEN, 2)
    if not await probe.health():
        await probe.close()
        pytest.skip("local QLever integration container is not available")
    await probe.close()

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'pricing.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    now = datetime.now(timezone.utc)
    async with sessions() as session:
        for index, unit_price in enumerate((10.0, 12.0, 14.0), start=1):
            session.add(
                PriceObservation(
                    source=ObservationSource.SCRAPED_LISTING,
                    source_name="joinfleek.com",
                    external_id=f"listing-{index}",
                    observed_at=now,
                    category="denim",
                    grade="A/B",
                    country="UK",
                    quantity=20,
                    total_price=unit_price * 20,
                    unit_price=unit_price,
                    currency="GBP",
                    confidence=1.0,
                )
            )
        session.add(
            PriceObservation(
                source=ObservationSource.AUCTION_MATCH,
                source_name="gonefleek-market",
                external_id="match-1",
                observed_at=now,
                category="denim",
                grade="A/B",
                country="UK",
                quantity=20,
                total_price=220,
                unit_price=11,
                currency="GBP",
                confidence=1.0,
            )
        )
        await session.commit()

    sync = OntologySyncService(
        QLeverClient(QLEVER_URL, QLEVER_TOKEN, 2),
        sessions,
        enabled=True,
        batch_size=20,
        retry_seconds=0.1,
    )
    pricing = PriceDiscoveryService(
        QLeverClient(QLEVER_URL, QLEVER_TOKEN, 2),
        ontology_status=lambda: OntologyStatus.READY,
    )
    try:
        await sync.reconcile()
        async with sessions() as session:
            quote = await pricing.quote(
                session,
                category="denim",
                grade="A/B",
                country="UK",
                quantity=20,
            )
        assert quote.sample_size == 4
        assert quote.unit_price == 11
        assert quote.ask_price == 220
        assert quote.floor_price < quote.reserve_price < quote.ask_price
        assert "qlever-semantic-cohort" in quote.provenance
        assert "auction_match" in quote.provenance
    finally:
        await pricing.close()
        await sync.stop()
        await engine.dispose()


@pytest.mark.asyncio
async def test_pricing_falls_back_to_sqlite_when_graph_is_unavailable(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fallback.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as session:
        session.add(
            PriceObservation(
                source=ObservationSource.SCRAPED_LISTING,
                source_name="joinfleek.com",
                external_id="fallback-listing",
                observed_at=datetime.now(timezone.utc),
                category="tees",
                grade="A/B",
                country=None,
                quantity=10,
                total_price=50,
                unit_price=5,
                currency="GBP",
                confidence=0.8,
            )
        )
        await session.commit()

        pricing = PriceDiscoveryService(
            QLeverClient("http://127.0.0.1:1", "unused", 0.1),
            ontology_status=lambda: OntologyStatus.UNAVAILABLE,
        )
        try:
            quote = await pricing.quote(
                session,
                category="tees",
                grade="A/B",
                country=None,
                quantity=10,
            )
        finally:
            await pricing.close()
    assert quote.ask_price == 50
    assert "sqlite-category-fallback" in quote.provenance
    await engine.dispose()
