import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.config import settings
from gonefleek.data.generators import ScrapedDataLoader, SyntheticDataGenerator
from gonefleek.data.schemas import ScrapedListing
from gonefleek.models.entities import DataSource, Lot, LotStatus, Participant, ParticipantRole
from gonefleek.schemas import (
    AuctionType,
    DataImportResult,
    DataSource as DataSourceSchema,
    LotCreate,
    ParticipantCreate,
    ParticipantRole as ParticipantRoleSchema,
    SyntheticSeedRequest,
)
from gonefleek.services.market_maker import MarketMakerService

logger = logging.getLogger(__name__)


class DataImporter:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.market_maker = MarketMakerService(session)

    async def seed_synthetic(self, request: SyntheticSeedRequest) -> DataImportResult:
        generator = SyntheticDataGenerator()
        suppliers = await self._ensure_participants(generator.generate_suppliers(request.suppliers))
        buyers = await self._ensure_participants(generator.generate_buyers(request.buyers))
        supplier_names = [participant.name for participant in suppliers]
        lots_created = await self._import_lot_payloads(
            generator.generate_lots(request.lots, supplier_names),
            data_source=DataSource.SYNTHETIC,
            go_live=request.go_live,
            duration_minutes=request.duration_minutes,
        )
        return DataImportResult(
            source=DataSourceSchema.SYNTHETIC,
            participants_created=len(suppliers) + len(buyers),
            lots_created=lots_created,
        )

    async def import_scraped_file(
        self,
        filename: str,
        *,
        go_live: bool = True,
        duration_minutes: int = 60,
    ) -> DataImportResult:
        loader = ScrapedDataLoader()
        dataset = loader.load_file(filename)
        lots_created, lots_skipped = await self._import_scraped_listings(
            dataset.listings,
            go_live=go_live,
            duration_minutes=duration_minutes,
        )
        return DataImportResult(
            source=DataSourceSchema.SCRAPED,
            participants_created=0,
            lots_created=lots_created,
            lots_skipped=lots_skipped,
            files_processed=[filename],
        )

    async def import_all_scraped(
        self,
        *,
        go_live: bool = True,
        duration_minutes: int = 60,
    ) -> DataImportResult:
        loader = ScrapedDataLoader()
        lots_created = 0
        lots_skipped = 0
        files_processed: list[str] = []

        for filename in loader.list_files():
            try:
                result = await self.import_scraped_file(
                    filename,
                    go_live=False,
                    duration_minutes=duration_minutes,
                )
                lots_created += result.lots_created
                lots_skipped += result.lots_skipped
                files_processed.append(filename)
            except Exception as exc:
                logger.warning("Failed importing scraped file %s: %s", filename, exc)

        if go_live and lots_created:
            await self._go_live_recent_lots(lots_created, duration_minutes)

        return DataImportResult(
            source=DataSourceSchema.SCRAPED,
            participants_created=0,
            lots_created=lots_created,
            lots_skipped=lots_skipped,
            files_processed=files_processed,
        )

    async def bootstrap(self) -> list[DataImportResult]:
        results: list[DataImportResult] = []
        if not await self._database_is_empty():
            logger.info("Database already seeded, skipping bootstrap")
            return results

        if settings.synthetic_suppliers or settings.synthetic_buyers or settings.synthetic_lots:
            results.append(
                await self.seed_synthetic(
                    SyntheticSeedRequest(
                        suppliers=settings.synthetic_suppliers,
                        buyers=settings.synthetic_buyers,
                        lots=settings.synthetic_lots,
                        go_live=False,
                        duration_minutes=60,
                    )
                )
            )

        if settings.import_scraped_on_startup:
            scraped_result = await self.import_all_scraped(go_live=False, duration_minutes=60)
            if scraped_result.lots_created or scraped_result.files_processed:
                results.append(scraped_result)

        if settings.go_live_on_seed:
            live_count = sum(result.lots_created for result in results)
            if live_count:
                await self._go_live_recent_lots(live_count, duration_minutes=60)

        total_lots = sum(result.lots_created for result in results)
        logger.info("Bootstrap complete: %s lots loaded from synthetic/scraped data", total_lots)
        return results

    async def _database_is_empty(self) -> bool:
        result = await self.session.execute(select(Participant.id).limit(1))
        return result.scalar_one_or_none() is None

    async def _ensure_participants(self, records: list[dict[str, str]]) -> list[Participant]:
        created: list[Participant] = []
        for record in records:
            existing = await self.session.execute(
                select(Participant).where(Participant.email == record["email"])
            )
            participant = existing.scalar_one_or_none()
            if participant is None:
                participant = await self.market_maker.create_participant(
                    ParticipantCreate(
                        name=record["name"],
                        email=record["email"],
                        role=ParticipantRoleSchema(record["role"]),
                    )
                )
                participant = await self.session.get(Participant, participant.id)
            created.append(participant)
        return created

    async def _get_or_create_supplier(self, supplier_name: str) -> Participant:
        existing = await self.session.execute(
            select(Participant).where(
                Participant.name == supplier_name,
                Participant.role == ParticipantRole.SUPPLIER,
            )
        )
        participant = existing.scalar_one_or_none()
        if participant is not None:
            return participant

        slug = supplier_name.lower().replace(" ", "-")
        email = f"{slug}@supplier.scraped"
        created = await self.market_maker.create_participant(
            ParticipantCreate(
                name=supplier_name,
                email=email,
                role=ParticipantRoleSchema.SUPPLIER,
            )
        )
        participant = await self.session.get(Participant, created.id)
        if participant is None:
            raise ValueError(f"Failed to create supplier {supplier_name}")
        return participant

    async def _import_scraped_listings(
        self,
        listings: list[ScrapedListing],
        *,
        go_live: bool,
        duration_minutes: int,
    ) -> tuple[int, int]:
        created = 0
        skipped = 0
        for listing in listings:
            if listing.external_id:
                existing = await self.session.execute(
                    select(Lot.id).where(
                        Lot.external_id == listing.external_id,
                        Lot.data_source == DataSource.SCRAPED,
                    )
                )
                if existing.scalar_one_or_none() is not None:
                    skipped += 1
                    continue

            supplier = await self._get_or_create_supplier(listing.supplier_name)
            reserve_price = round(listing.price * 0.65, 2)
            await self.market_maker.create_lot(
                LotCreate(
                    supplier_id=supplier.id,
                    title=listing.title,
                    description=listing.description,
                    category=listing.category,
                    grade=listing.grade,
                    quantity=listing.quantity,
                    auction_type=AuctionType.ENGLISH,
                    reserve_price=reserve_price,
                    ask_price=listing.price,
                    data_source=DataSourceSchema.SCRAPED,
                    source_url=listing.source_url,
                    external_id=listing.external_id,
                    image_url=listing.image_url,
                    country=listing.country,
                )
            )
            created += 1

        if go_live and created:
            await self._go_live_recent_lots(created, duration_minutes)
        return created, skipped

    async def _import_lot_payloads(
        self,
        payloads: list[dict],
        *,
        data_source: DataSource,
        go_live: bool,
        duration_minutes: int,
    ) -> int:
        created = 0
        for payload in payloads:
            supplier = await self._get_or_create_supplier(payload["supplier_name"])
            auction_type = AuctionType(payload.get("auction_type", AuctionType.ENGLISH.value))
            reserve_price = float(payload.get("reserve_price", payload["price"] * 0.65))
            floor_price = float(payload.get("floor_price", 0.0))
            await self.market_maker.create_lot(
                LotCreate(
                    supplier_id=supplier.id,
                    title=payload["title"],
                    description=payload.get("description", ""),
                    category=payload["category"],
                    grade=payload.get("grade", "A/B"),
                    quantity=int(payload["quantity"]),
                    auction_type=auction_type,
                    reserve_price=reserve_price,
                    ask_price=float(payload["price"]),
                    floor_price=floor_price,
                    data_source=DataSourceSchema(data_source.value),
                    source_url=payload.get("source_url"),
                    external_id=payload.get("external_id"),
                    image_url=payload.get("image_url"),
                    country=payload.get("country"),
                )
            )
            created += 1

        if go_live and created:
            await self._go_live_recent_lots(created, duration_minutes)
        return created

    async def _go_live_recent_lots(self, count: int, duration_minutes: int) -> None:
        result = await self.session.execute(
            select(Lot).order_by(Lot.id.desc()).limit(count)
        )
        for lot in reversed(result.scalars().all()):
            if lot.status == LotStatus.DRAFT:
                await self.market_maker.go_live(lot.id, duration_minutes=duration_minutes)
