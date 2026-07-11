import asyncio
import logging

from gonefleek.config import settings
from gonefleek.database import SessionLocal, init_db
from gonefleek.data.importer import DataImporter
from gonefleek.services.market_maker import MarketMakerService

logger = logging.getLogger(__name__)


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
            await asyncio.wait_for(stop_event.wait(), timeout=settings.dutch_tick_seconds)
            break
        except asyncio.TimeoutError:
            continue


async def startup() -> asyncio.Event:
    await init_db()
    await seed_startup_data()
    stop_event = asyncio.Event()
    asyncio.create_task(run_auction_engine(stop_event))
    return stop_event
