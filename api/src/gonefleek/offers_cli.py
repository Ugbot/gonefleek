import argparse
import asyncio

from gonefleek.database import SessionLocal, init_db
from gonefleek.services.offer_market import OfferMarketService


async def _backfill() -> int:
    await init_db()
    async with SessionLocal() as session:
        count = await OfferMarketService(session).backfill_scraped_drafts()
    print({"offers_created": count})
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Maintain seller inventory offers.")
    parser.add_argument("command", choices=("backfill",))
    parser.parse_args()
    raise SystemExit(asyncio.run(_backfill()))
