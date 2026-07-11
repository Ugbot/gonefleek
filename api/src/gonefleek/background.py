import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import select

from gonefleek.cache import init_cyredis
from gonefleek.config import settings
from gonefleek.database import SessionLocal, init_db
from gonefleek.data.importer import DataImporter
from gonefleek.models.entities import InventoryOffer, OfferStatus
from gonefleek.ontology import ontology_sync
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.market_analytics import MarketAnalyticsService
from gonefleek.services.offer_market import OfferMarketService
from gonefleek.services.offer_pricing import offer_pricing
from gonefleek.services.price_discovery import price_discovery
from gonefleek.services.semantic_matching import semantic_matching

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BackgroundRuntime:
    stop_event: asyncio.Event
    tasks: list[asyncio.Task[None]]

    async def stop(self) -> None:
        self.stop_event.set()
        await asyncio.gather(*self.tasks)
        await price_discovery.close()
        await semantic_matching.close()
        await ontology_sync.stop()


async def seed_startup_data() -> None:
    if not settings.seed_on_startup:
        return

    async with SessionLocal() as session:
        importer = DataImporter(session)
        await importer.bootstrap()


async def run_auction_engine(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            async with SessionLocal() as session:
                service = MarketMakerService(session)
                await service.tick_dutch_auctions()
                await service.finalize_expired_auctions()
        except Exception:
            logger.exception("Auction engine tick failed")

        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.dutch_tick_seconds
            )
            break
        except asyncio.TimeoutError:
            continue


async def run_offer_engine(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            async with SessionLocal() as session:
                result = await session.execute(
                    select(InventoryOffer).where(
                        InventoryOffer.status == OfferStatus.ACTIVE,
                        InventoryOffer.remaining_quantity > 0,
                    )
                )
                market = OfferMarketService(session)
                changed: list[tuple[int, float, int]] = []
                for offer in result.scalars().all():
                    price = offer_pricing.quote(offer, 1, [])
                    if price.completed_intervals > offer.last_decay_interval:
                        offer.last_decay_interval = price.completed_intervals
                        changed.append(
                            (
                                offer.id,
                                float(price.decayed_unit_price),
                                price.completed_intervals,
                            )
                        )
                if changed:
                    await session.commit()
                    for offer_id, unit_price, interval in changed:
                        await market._publish(
                            "offer_price_changed",
                            offer_id,
                            {"unit_price": unit_price, "interval": interval},
                        )
        except Exception:
            logger.exception("Offer decay engine tick failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=1.0)
        except TimeoutError:
            continue


async def run_market_metrics(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            async with SessionLocal() as session:
                await MarketAnalyticsService(session).snapshot()
        except Exception:
            logger.exception("Market analytics snapshot failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=5.0)
        except TimeoutError:
            continue


async def startup() -> BackgroundRuntime:
    await init_db()
    init_cyredis()
    await seed_startup_data()
    async with SessionLocal() as session:
        await OfferMarketService(session).backfill_scraped_drafts()
    stop_event = asyncio.Event()
    auction_task = asyncio.create_task(
        run_auction_engine(stop_event), name="auction-engine"
    )
    offer_task = asyncio.create_task(run_offer_engine(stop_event), name="offer-engine")
    metrics_task = asyncio.create_task(
        run_market_metrics(stop_event), name="market-metrics"
    )
    await ontology_sync.start()
    return BackgroundRuntime(
        stop_event=stop_event,
        tasks=[auction_task, offer_task, metrics_task],
    )
