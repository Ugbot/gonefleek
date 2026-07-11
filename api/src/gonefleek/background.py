import asyncio
import logging
from dataclasses import dataclass

from gonefleek.cache import init_cyredis
from gonefleek.config import settings
from gonefleek.database import SessionLocal, init_db
from gonefleek.data.importer import DataImporter
from gonefleek.ontology import ontology_sync
from gonefleek.services.market_maker import MarketMakerService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BackgroundRuntime:
    stop_event: asyncio.Event
    tasks: list[asyncio.Task[None]]

    async def stop(self) -> None:
        self.stop_event.set()
        await asyncio.gather(*self.tasks)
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


async def startup() -> BackgroundRuntime:
    await init_db()
    init_cyredis()
    await seed_startup_data()
    stop_event = asyncio.Event()
    auction_task = asyncio.create_task(
        run_auction_engine(stop_event), name="auction-engine"
    )
    await ontology_sync.start()
    return BackgroundRuntime(stop_event=stop_event, tasks=[auction_task])
