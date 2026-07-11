import argparse
import asyncio
import logging

from gonefleek.database import SessionLocal, init_db
from gonefleek.data.importer import DataImporter
from gonefleek.schemas import SyntheticSeedRequest

logging.basicConfig(level=logging.INFO)


async def run_synthetic(args: argparse.Namespace) -> None:
    await init_db()
    async with SessionLocal() as session:
        importer = DataImporter(session)
        result = await importer.seed_synthetic(
            SyntheticSeedRequest(
                suppliers=args.suppliers,
                buyers=args.buyers,
                lots=args.lots,
                go_live=not args.no_go_live,
                duration_minutes=args.duration_minutes,
            )
        )
        print(result.model_dump())


async def run_scraped(args: argparse.Namespace) -> None:
    await init_db()
    async with SessionLocal() as session:
        importer = DataImporter(session)
        if args.all:
            result = await importer.import_all_scraped(
                go_live=not args.no_go_live,
                duration_minutes=args.duration_minutes,
            )
        else:
            result = await importer.import_scraped_file(
                args.file,
                go_live=not args.no_go_live,
                duration_minutes=args.duration_minutes,
            )
        print(result.model_dump())


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed GoneFleek with synthetic or scraped data")
    subparsers = parser.add_subparsers(dest="command", required=True)

    synthetic_parser = subparsers.add_parser("synthetic", help="Generate synthetic marketplace data")
    synthetic_parser.add_argument("--suppliers", type=int, default=4)
    synthetic_parser.add_argument("--buyers", type=int, default=8)
    synthetic_parser.add_argument("--lots", type=int, default=12)
    synthetic_parser.add_argument("--duration-minutes", type=int, default=60)
    synthetic_parser.add_argument("--no-go-live", action="store_true")

    scraped_parser = subparsers.add_parser("scraped", help="Import scraped JSON listings")
    scraped_parser.add_argument("--file", type=str, help="JSON filename inside data/scraped/")
    scraped_parser.add_argument("--all", action="store_true", help="Import every scraped JSON file")
    scraped_parser.add_argument("--duration-minutes", type=int, default=60)
    scraped_parser.add_argument("--no-go-live", action="store_true")

    args = parser.parse_args()
    if args.command == "synthetic":
        asyncio.run(run_synthetic(args))
    elif args.command == "scraped":
        if not args.all and not args.file:
            parser.error("scraped requires --file or --all")
        asyncio.run(run_scraped(args))


if __name__ == "__main__":
    main()
