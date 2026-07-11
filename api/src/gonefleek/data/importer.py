import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.config import settings
from gonefleek.data.generators import ScrapedDataLoader, SyntheticDataGenerator
from gonefleek.data.schemas import ScrapedListing
from gonefleek.models.entities import (
    AuctionType as DbAuctionType,
    DataSource,
    Lot,
    LotStatus,
    ObservationSource,
    Participant,
    ParticipantRole,
    PriceObservation,
    SupplierProfile,
)
from gonefleek.ontology import ResourceKind, ontology_sync
from gonefleek.schemas import (
    AuctionType,
    DataImportResult,
    DataSource as DataSourceSchema,
    LotCreate,
    ParticipantCreate,
    ParticipantRole as ParticipantRoleSchema,
    PriceQuoteRead,
    SyntheticSeedRequest,
)
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.price_discovery import price_discovery

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ScrapedImportStats:
    participants_created: int = 0
    lots_created: int = 0
    lots_updated: int = 0
    lots_skipped: int = 0
    observations_created: int = 0


class DataImporter:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.market_maker = MarketMakerService(session)

    async def seed_synthetic(self, request: SyntheticSeedRequest) -> DataImportResult:
        generator = SyntheticDataGenerator()
        suppliers = await self._ensure_participants(
            generator.generate_suppliers(request.suppliers)
        )
        buyers = await self._ensure_participants(
            generator.generate_buyers(request.buyers)
        )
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
        go_live: bool = False,
        duration_minutes: int = 60,
    ) -> DataImportResult:
        loader = ScrapedDataLoader()
        dataset = loader.load_file(filename)
        stats = await self._import_scraped_listings(
            dataset.listings,
            source_name=dataset.source,
            dataset_observed_at=dataset.scraped_at,
            go_live=go_live,
            duration_minutes=duration_minutes,
        )
        return DataImportResult(
            source=DataSourceSchema.SCRAPED,
            participants_created=stats.participants_created,
            lots_created=stats.lots_created,
            lots_updated=stats.lots_updated,
            lots_skipped=stats.lots_skipped,
            observations_created=stats.observations_created,
            files_processed=[filename],
        )

    async def import_all_scraped(
        self,
        *,
        go_live: bool = False,
        duration_minutes: int = 60,
    ) -> DataImportResult:
        loader = ScrapedDataLoader()
        lots_created = 0
        lots_updated = 0
        lots_skipped = 0
        observations_created = 0
        participants_created = 0
        files_processed: list[str] = []

        for filename in loader.list_files():
            try:
                result = await self.import_scraped_file(
                    filename,
                    go_live=False,
                    duration_minutes=duration_minutes,
                )
                lots_created += result.lots_created
                lots_updated += result.lots_updated
                lots_skipped += result.lots_skipped
                observations_created += result.observations_created
                participants_created += result.participants_created
                files_processed.append(filename)
            except Exception as exc:
                logger.warning("Failed importing scraped file %s: %s", filename, exc)

        if go_live and lots_created:
            await self._go_live_recent_lots(lots_created, duration_minutes)

        return DataImportResult(
            source=DataSourceSchema.SCRAPED,
            participants_created=participants_created,
            lots_created=lots_created,
            lots_updated=lots_updated,
            lots_skipped=lots_skipped,
            observations_created=observations_created,
            files_processed=files_processed,
        )

    async def bootstrap(self) -> list[DataImportResult]:
        results: list[DataImportResult] = []
        if not await self._database_is_empty():
            logger.info("Database already seeded, skipping bootstrap")
            return results

        if (
            settings.synthetic_suppliers
            or settings.synthetic_buyers
            or settings.synthetic_lots
        ):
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
            scraped_result = await self.import_all_scraped(
                go_live=False, duration_minutes=60
            )
            if scraped_result.lots_created or scraped_result.files_processed:
                results.append(scraped_result)

        if settings.go_live_on_seed:
            live_count = sum(result.lots_created for result in results)
            if live_count:
                await self._go_live_recent_lots(live_count, duration_minutes=60)

        total_lots = sum(result.lots_created for result in results)
        logger.info(
            "Bootstrap complete: %s lots loaded from synthetic/scraped data", total_lots
        )
        return results

    async def _database_is_empty(self) -> bool:
        result = await self.session.execute(select(Participant.id).limit(1))
        return result.scalar_one_or_none() is None

    async def _ensure_participants(
        self, records: list[dict[str, str]]
    ) -> list[Participant]:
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
        source_name: str,
        dataset_observed_at: datetime | None,
        go_live: bool,
        duration_minutes: int,
    ) -> ScrapedImportStats:
        stats = ScrapedImportStats()
        created_lot_ids: list[int] = []
        for listing in listings:
            supplier, participant_created = await self._get_or_create_scraped_supplier(
                listing,
                source_name,
            )
            stats.participants_created += int(participant_created)
            observed_at = (
                listing.scraped_at or dataset_observed_at or datetime.now(timezone.utc)
            )
            external_id = listing.external_id or self._listing_identity(
                source_name, listing
            )
            observation, observation_created = await self._create_listing_observation(
                listing,
                source_name=source_name,
                external_id=external_id,
                observed_at=observed_at,
            )
            stats.observations_created += int(observation_created)
            if not observation_created:
                stats.lots_skipped += 1
                continue
            quote = await price_discovery.quote(
                self.session,
                category=listing.category,
                grade=listing.grade,
                country=listing.country,
                quantity=listing.quantity,
                anchor_unit_price=listing.unit_price,
            )
            profile = await self._supplier_profile(supplier.id)

            existing_lot = await self._latest_scraped_lot(external_id)
            if existing_lot is not None and existing_lot.status == LotStatus.DRAFT:
                self._update_draft_from_listing(
                    existing_lot,
                    listing,
                    supplier.id,
                    profile,
                    quote,
                )
                observation.lot_id = existing_lot.id
                await self.session.commit()
                ontology_sync.enqueue(ResourceKind.LOT, existing_lot.id)
                ontology_sync.enqueue(ResourceKind.PRICE_OBSERVATION, observation.id)
                stats.lots_updated += 1
                created_lot_ids.append(existing_lot.id)
                continue

            if existing_lot is not None and existing_lot.status == LotStatus.LIVE:
                observation.lot_id = existing_lot.id
                await self.session.commit()
                ontology_sync.enqueue(ResourceKind.PRICE_OBSERVATION, observation.id)
                stats.lots_skipped += 1
                continue

            created = await self.market_maker.create_lot(
                LotCreate(
                    supplier_id=supplier.id,
                    title=listing.title,
                    description=listing.description,
                    category=listing.category,
                    grade=listing.grade,
                    quantity=listing.quantity,
                    auction_type=AuctionType(profile.preferred_auction_type.value),
                    reserve_price=quote.reserve_price,
                    ask_price=quote.ask_price,
                    floor_price=(
                        quote.floor_price
                        if profile.preferred_auction_type == DbAuctionType.DUTCH
                        else 0
                    ),
                    min_bid_increment=quote.min_bid_increment,
                    dutch_tick_amount=max(
                        quote.min_bid_increment, round(quote.ask_price * 0.05, 2)
                    ),
                    data_source=DataSourceSchema.SCRAPED,
                    source_url=listing.source_url,
                    external_id=external_id,
                    image_url=listing.image_url,
                    country=listing.country,
                )
            )
            observation.lot_id = created.id
            await self.session.commit()
            ontology_sync.enqueue(ResourceKind.PRICE_OBSERVATION, observation.id)
            stats.lots_created += 1
            created_lot_ids.append(created.id)

        if go_live:
            for lot_id in created_lot_ids:
                lot = await self.session.get(Lot, lot_id)
                if lot is not None and lot.status == LotStatus.DRAFT:
                    await self.market_maker.go_live(
                        lot_id, duration_minutes=duration_minutes
                    )
        return stats

    async def _get_or_create_scraped_supplier(
        self,
        listing: ScrapedListing,
        source_name: str,
    ) -> tuple[Participant, bool]:
        vendor_key, supplier_name = self._supplier_identity(listing, source_name)
        result = await self.session.execute(
            select(SupplierProfile).where(
                SupplierProfile.source == source_name,
                SupplierProfile.external_vendor_id == vendor_key,
            )
        )
        profile = result.scalar_one_or_none()
        if profile is not None:
            participant = await self.session.get(Participant, profile.participant_id)
            if participant is None:
                raise ValueError(f"Supplier profile {profile.id} has no participant")
            return participant, False

        digest = hashlib.sha256(f"{source_name}:{vendor_key}".encode()).digest()
        simulation_seed = int.from_bytes(digest[:4], "big") & 0x7FFFFFFF
        email = f"scraped-{digest[:6].hex()}@supplier.scraped"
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
        self.session.add(
            SupplierProfile(
                participant_id=participant.id,
                source=source_name,
                external_vendor_id=vendor_key,
                simulation_seed=simulation_seed,
                urgency=round(0.35 + (simulation_seed % 61) / 100, 2),
                preferred_auction_type=(
                    DbAuctionType.DUTCH
                    if simulation_seed % 3 == 0
                    else DbAuctionType.ENGLISH
                ),
                activation_interval_seconds=15 + (simulation_seed % 4) * 15,
                max_live_lots=1 + simulation_seed % 3,
            )
        )
        await self.session.commit()
        return participant, True

    def _supplier_identity(
        self,
        listing: ScrapedListing,
        source_name: str,
    ) -> tuple[str, str]:
        if listing.vendor_id:
            return f"vendor:{listing.vendor_id}", listing.supplier_name
        normalized_name = " ".join(listing.supplier_name.casefold().split())
        if normalized_name and normalized_name != "unknown supplier":
            return f"name:{normalized_name}", listing.supplier_name
        identity = listing.external_id or self._listing_identity(source_name, listing)
        partition = (
            int.from_bytes(hashlib.sha256(identity.encode()).digest()[:2], "big") % 4
        )
        category = listing.category.casefold().replace(" ", "-")
        return (
            f"simulated:{category}:{partition}",
            f"{listing.category.title()} Supply Desk {partition + 1}",
        )

    def _listing_identity(self, source_name: str, listing: ScrapedListing) -> str:
        raw = f"{source_name}|{listing.source_url or ''}|{listing.title}"
        return f"generated-{hashlib.sha256(raw.encode()).hexdigest()[:20]}"

    async def _create_listing_observation(
        self,
        listing: ScrapedListing,
        *,
        source_name: str,
        external_id: str,
        observed_at: datetime,
    ) -> tuple[PriceObservation, bool]:
        result = await self.session.execute(
            select(PriceObservation).where(
                PriceObservation.source == ObservationSource.SCRAPED_LISTING,
                PriceObservation.external_id == external_id,
                PriceObservation.observed_at == observed_at,
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            return existing, False
        observation = PriceObservation(
            source=ObservationSource.SCRAPED_LISTING,
            source_name=source_name,
            external_id=external_id,
            observed_at=observed_at,
            category=listing.category,
            grade=listing.grade,
            country=listing.country,
            quantity=listing.quantity,
            total_price=listing.total_price or 0,
            unit_price=listing.unit_price or 0,
            currency=listing.currency,
            confidence=listing.price_confidence,
            source_url=listing.source_url,
        )
        self.session.add(observation)
        await self.session.flush()
        return observation, True

    async def _latest_scraped_lot(self, external_id: str) -> Lot | None:
        result = await self.session.execute(
            select(Lot)
            .where(
                Lot.external_id == external_id,
                Lot.data_source == DataSource.SCRAPED,
            )
            .order_by(Lot.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _supplier_profile(self, participant_id: int) -> SupplierProfile:
        result = await self.session.execute(
            select(SupplierProfile).where(
                SupplierProfile.participant_id == participant_id
            )
        )
        profile = result.scalar_one_or_none()
        if profile is None:
            raise ValueError(f"Supplier {participant_id} has no simulation profile")
        return profile

    def _update_draft_from_listing(
        self,
        lot: Lot,
        listing: ScrapedListing,
        supplier_id: int,
        profile: SupplierProfile,
        quote: PriceQuoteRead,
    ) -> None:
        lot.supplier_id = supplier_id
        lot.title = listing.title
        lot.description = listing.description
        lot.category = listing.category
        lot.grade = listing.grade
        lot.quantity = listing.quantity
        lot.auction_type = profile.preferred_auction_type
        lot.ask_price = quote.ask_price
        lot.reserve_price = quote.reserve_price
        lot.floor_price = (
            quote.floor_price
            if profile.preferred_auction_type == DbAuctionType.DUTCH
            else 0
        )
        lot.current_price = quote.ask_price
        lot.min_bid_increment = quote.min_bid_increment
        lot.dutch_tick_amount = max(
            quote.min_bid_increment, round(quote.ask_price * 0.05, 2)
        )
        lot.source_url = listing.source_url
        lot.image_url = listing.image_url
        lot.country = listing.country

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
            auction_type = AuctionType(
                payload.get("auction_type", AuctionType.ENGLISH.value)
            )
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
                await self.market_maker.go_live(
                    lot.id, duration_minutes=duration_minutes
                )
