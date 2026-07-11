import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from gonefleek.models.entities import (
    AuctionType,
    BundleComponent,
    BundleStatus,
    ConsignmentFill,
    ConsignmentOrder,
    ConsignmentStatus,
    DataSource,
    InventoryOffer,
    Lot,
    LotStatus,
    MatchPreset,
    OfferPurchase,
    OfferBundle,
    OfferSemanticTag,
    OfferStatus,
    Participant,
    ParticipantRole,
    ProductEmbedding,
    SellerPolicy,
    SupplierProfile,
    VolumeDiscountTier,
)
from gonefleek.ontology import ResourceKind, ontology_sync
from gonefleek.schemas import (
    ConsignmentFillRead,
    ConsignmentOrderRead,
    FillOrKillCreate,
    BundleCreate,
    BundleRead,
    BundleComponentRead,
    InventoryOfferCreate,
    InventoryOfferRead,
    InventoryOfferUpdate,
    LotCreate,
    OfferPurchaseCreate,
    OfferPurchaseRead,
)
from gonefleek.services.event_bus import event_bus
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.offer_pricing import (
    local_embeddings,
    offer_pricing,
)
from gonefleek.services.semantic_matching import semantic_matching
from gonefleek.schemas import MarketEvent

_PRESET_WEIGHTS = {
    MatchPreset.BALANCED: {"price": 0.45, "vector": 0.35, "semantic": 0.20},
    MatchPreset.CHEAPEST: {"price": 0.70, "vector": 0.15, "semantic": 0.15},
    MatchPreset.CLOSEST_MATCH: {"price": 0.20, "vector": 0.55, "semantic": 0.25},
}


@dataclass(slots=True)
class _Allocation:
    offer_id: int
    quantity: int
    total: Decimal
    unit_price: Decimal
    price_score: float
    vector_score: float
    semantic_score: float
    weighted_score: float


@dataclass(slots=True)
class _State:
    cost: Decimal
    score: float
    allocations: list[_Allocation]


class OfferMarketService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_offers(
        self,
        *,
        supplier_id: int | None = None,
        status: OfferStatus | None = None,
    ) -> list[InventoryOfferRead]:
        query = (
            select(InventoryOffer)
            .options(
                selectinload(InventoryOffer.tiers),
                selectinload(InventoryOffer.tags),
            )
            .order_by(InventoryOffer.id.desc())
        )
        if supplier_id is not None:
            query = query.where(InventoryOffer.supplier_id == supplier_id)
        if status is not None:
            query = query.where(InventoryOffer.status == status)
        offers = list((await self.session.execute(query)).scalars().all())
        reserved = await self._reservation_map([offer.id for offer in offers])
        bundle_ids = await self._bundle_offer_ids([offer.id for offer in offers])
        return [
            self._offer_read(
                offer,
                reserved=reserved.get(offer.id, 0),
                is_bundle=offer.id in bundle_ids,
            )
            for offer in offers
        ]

    async def get_offer(self, offer_id: int) -> InventoryOfferRead | None:
        offer = await self._load_offer(offer_id)
        if offer is None:
            return None
        reserved = await self._reservation_map([offer_id])
        return self._offer_read(
            offer,
            reserved=reserved.get(offer_id, 0),
            is_bundle=bool(await self._bundle_offer_ids([offer_id])),
        )

    async def get_order(self, order_id: int) -> ConsignmentOrderRead | None:
        order = await self.session.get(ConsignmentOrder, order_id)
        return await self._order_read(order) if order else None

    async def list_supplier_orders(
        self, supplier_id: int
    ) -> list[ConsignmentOrderRead]:
        result = await self.session.execute(
            select(ConsignmentOrder)
            .join(ConsignmentFill, ConsignmentFill.order_id == ConsignmentOrder.id)
            .join(InventoryOffer, InventoryOffer.id == ConsignmentFill.offer_id)
            .where(InventoryOffer.supplier_id == supplier_id)
            .distinct()
            .order_by(ConsignmentOrder.id.desc())
        )
        return [await self._order_read(order) for order in result.scalars().all()]

    async def create_offer(self, data: InventoryOfferCreate) -> InventoryOfferRead:
        supplier = await self.session.get(Participant, data.supplier_id)
        if supplier is None or supplier.role != ParticipantRole.SUPPLIER:
            raise ValueError("supplier_id must reference a supplier")
        if data.floor_unit_price > data.base_unit_price:
            raise ValueError("floor price must not exceed base price")
        offer = InventoryOffer(
            supplier_id=data.supplier_id,
            title=data.title,
            description=data.description,
            category=data.category,
            grade=data.grade,
            country=data.country,
            original_quantity=data.quantity,
            remaining_quantity=data.quantity,
            base_unit_price=data.base_unit_price,
            floor_unit_price=data.floor_unit_price,
            decay_percent=data.decay_percent,
            decay_interval_seconds=data.decay_interval_seconds,
            decay_started_at=datetime.now(timezone.utc),
            status=OfferStatus.ACTIVE,
            tiers=[],
            tags=[],
        )
        self.session.add(offer)
        await self.session.flush()
        self._replace_tiers(offer, data.tiers)
        self._replace_tags(offer, data.semantic_tags)
        await self.session.commit()
        offer = await self._load_offer(offer.id)
        assert offer is not None
        self._enqueue_offer_graph(offer)
        await self._publish(
            "offer_created", offer.id, {"supplier_id": offer.supplier_id}
        )
        return self._offer_read(offer)

    async def create_bundle(self, data: BundleCreate) -> BundleRead:
        component_map: dict[int, int] = {}
        for component in data.components:
            component_map[component.offer_id] = (
                component_map.get(component.offer_id, 0) + component.quantity
            )
        source_ids = sorted(component_map)
        result = await self.session.execute(
            select(InventoryOffer)
            .options(selectinload(InventoryOffer.tiers))
            .where(InventoryOffer.id.in_(source_ids))
            .order_by(InventoryOffer.id)
            .with_for_update()
        )
        sources = list(result.scalars().all())
        if len(sources) != len(source_ids):
            raise ValueError("one or more source offers do not exist")
        reserved = await self._reservation_map(source_ids)
        base_total = Decimal("0")
        floor_total = Decimal("0")
        total_quantity = 0
        for source in sources:
            quantity = component_map[source.id]
            if source.supplier_id != data.supplier_id:
                raise ValueError("all bundle components must belong to one seller")
            if source.status != OfferStatus.ACTIVE:
                raise ValueError("bundle components must be active")
            if source.remaining_quantity - reserved.get(source.id, 0) < quantity:
                raise ValueError(
                    f"insufficient available inventory for offer {source.id}"
                )
            price = offer_pricing.quote(source, quantity, source.tiers)
            base_total += price.total_price
            floor_total += Decimal(str(source.floor_unit_price)) * quantity
            total_quantity += quantity
        discounted = base_total * (Decimal("1") - Decimal(str(data.discount_percent)))
        bundle_total = max(floor_total, discounted)
        bundle_offer = InventoryOffer(
            supplier_id=data.supplier_id,
            title=data.title,
            description=data.description,
            category="bundle",
            grade="mixed",
            original_quantity=total_quantity,
            remaining_quantity=total_quantity,
            base_unit_price=float(bundle_total / total_quantity),
            floor_unit_price=float(floor_total / total_quantity),
            decay_percent=data.decay_percent,
            decay_interval_seconds=data.decay_interval_seconds,
            decay_started_at=datetime.now(timezone.utc),
            status=OfferStatus.ACTIVE,
            tiers=[],
            tags=[],
        )
        self.session.add(bundle_offer)
        await self.session.flush()
        self._replace_tags(
            bundle_offer,
            [*data.semantic_tags, *(source.category for source in sources), "bundle"],
        )
        bundle = OfferBundle(
            bundle_offer_id=bundle_offer.id,
            supplier_id=data.supplier_id,
            discount_percent=data.discount_percent,
            status=BundleStatus.ACTIVE,
            components=[],
        )
        self.session.add(bundle)
        await self.session.flush()
        for source in sources:
            source.version += 1
            bundle.components.append(
                BundleComponent(
                    source_offer_id=source.id,
                    reserved_quantity=component_map[source.id],
                    source_version=source.version,
                )
            )
        await self.session.commit()
        loaded = await self.get_bundle(bundle_offer.id)
        assert loaded is not None
        await self._publish(
            "bundle_created",
            bundle_offer.id,
            {"bundle_id": bundle.id, "components": len(sources)},
        )
        return loaded

    async def get_bundle(self, offer_id: int) -> BundleRead | None:
        result = await self.session.execute(
            select(OfferBundle)
            .options(selectinload(OfferBundle.components))
            .where(OfferBundle.bundle_offer_id == offer_id)
        )
        bundle = result.scalar_one_or_none()
        if bundle is None:
            return None
        offer = await self._load_offer(offer_id)
        if offer is None:
            return None
        source_ids = [component.source_offer_id for component in bundle.components]
        source_result = await self.session.execute(
            select(InventoryOffer)
            .options(selectinload(InventoryOffer.tiers))
            .where(InventoryOffer.id.in_(source_ids))
        )
        sources = {item.id: item for item in source_result.scalars().all()}
        reservations = await self._reservation_map(source_ids)
        components: list[BundleComponentRead] = []
        for component in bundle.components:
            source = sources[component.source_offer_id]
            price = offer_pricing.quote(
                source, component.reserved_quantity, source.tiers
            )
            components.append(
                BundleComponentRead(
                    offer_id=source.id,
                    title=source.title,
                    reserved_quantity=component.reserved_quantity,
                    available_quantity=max(
                        0, source.remaining_quantity - reservations.get(source.id, 0)
                    ),
                    unit_price=float(price.effective_unit_price),
                    floor_unit_price=source.floor_unit_price,
                )
            )
        return BundleRead(
            id=bundle.id,
            bundle_offer_id=offer.id,
            supplier_id=bundle.supplier_id,
            title=offer.title,
            status=bundle.status.value,
            discount_percent=bundle.discount_percent,
            total_quantity=offer.original_quantity,
            base_total=offer.base_unit_price * offer.original_quantity,
            floor_total=offer.floor_unit_price * offer.original_quantity,
            components=components,
        )

    async def release_bundle(self, offer_id: int) -> BundleRead:
        result = await self.session.execute(
            select(OfferBundle)
            .options(selectinload(OfferBundle.components))
            .where(OfferBundle.bundle_offer_id == offer_id)
            .with_for_update()
        )
        bundle = result.scalar_one_or_none()
        if bundle is None:
            raise ValueError("bundle not found")
        if bundle.status == BundleStatus.RELEASED:
            loaded = await self.get_bundle(offer_id)
            assert loaded is not None
            return loaded
        if bundle.status != BundleStatus.ACTIVE:
            raise ValueError("terminal bundle cannot be released")
        source_ids = sorted(
            component.source_offer_id for component in bundle.components
        )
        sources = await self.session.execute(
            select(InventoryOffer)
            .where(InventoryOffer.id.in_(source_ids))
            .order_by(InventoryOffer.id)
            .with_for_update()
        )
        for source in sources.scalars().all():
            source.version += 1
        offer = await self.session.get(InventoryOffer, offer_id)
        assert offer is not None
        offer.status = OfferStatus.PAUSED
        bundle.status = BundleStatus.RELEASED
        bundle.version += 1
        await self.session.commit()
        await self._publish("bundle_released", offer_id, {"bundle_id": bundle.id})
        loaded = await self.get_bundle(offer_id)
        assert loaded is not None
        return loaded

    async def update_offer(
        self, offer_id: int, data: InventoryOfferUpdate
    ) -> InventoryOfferRead:
        offer = await self._load_offer(offer_id, for_update=True)
        if offer is None:
            raise ValueError("offer not found")
        if offer.version != data.expected_version:
            raise ValueError("offer version changed")
        if offer.status not in {OfferStatus.ACTIVE, OfferStatus.PAUSED}:
            raise ValueError("terminal offers cannot be edited")
        for name in (
            "base_unit_price",
            "floor_unit_price",
            "decay_percent",
            "decay_interval_seconds",
        ):
            value = getattr(data, name)
            if value is not None:
                setattr(offer, name, value)
        if offer.floor_unit_price > offer.base_unit_price:
            raise ValueError("floor price must not exceed base price")
        if data.tiers is not None:
            self._replace_tiers(offer, data.tiers)
        if data.semantic_tags is not None:
            self._replace_tags(offer, data.semantic_tags)
        offer.version += 1
        await self.session.commit()
        offer = await self._load_offer(offer_id)
        assert offer is not None
        self._enqueue_offer_graph(offer)
        return self._offer_read(offer)

    async def set_status(
        self, offer_id: int, status: OfferStatus
    ) -> InventoryOfferRead:
        if status not in {OfferStatus.ACTIVE, OfferStatus.PAUSED}:
            raise ValueError("only active and paused status can be set")
        offer = await self._load_offer(offer_id, for_update=True)
        if offer is None or offer.status in {
            OfferStatus.EXHAUSTED,
            OfferStatus.AUCTIONED,
        }:
            raise ValueError("offer cannot change status")
        offer.status = status
        offer.version += 1
        await self.session.commit()
        offer = await self._load_offer(offer_id)
        assert offer is not None
        self._enqueue_offer_graph(offer)
        await self._publish(f"offer_{status.value}", offer.id, {})
        return self._offer_read(offer)

    async def fill_or_kill(self, data: FillOrKillCreate) -> ConsignmentOrderRead:
        existing = await self.session.execute(
            select(ConsignmentOrder)
            .options(selectinload(ConsignmentOrder.fills))
            .where(
                ConsignmentOrder.buyer_id == data.buyer_id,
                ConsignmentOrder.idempotency_key == data.idempotency_key,
            )
        )
        prior = existing.scalar_one_or_none()
        if prior is not None:
            return await self._order_read(prior)
        buyer = await self.session.get(Participant, data.buyer_id)
        if buyer is None or buyer.role != ParticipantRole.BUYER:
            raise ValueError("buyer_id must reference a buyer")

        offers = await self._active_offers()
        if not offers:
            return await self._kill(data, "no active inventory")
        await self._ensure_embeddings(offers)
        query_vector = await asyncio.to_thread(
            local_embeddings.encode, [data.query_text]
        )
        query_tags = await semantic_matching.expand_labels(data.semantic_tags)
        weights = _PRESET_WEIGHTS[MatchPreset(data.match_preset.value)]
        max_total = Decimal(str(data.target_total)) * (
            Decimal("1") + Decimal(str(data.tolerance_percent))
        )
        target_unit = max_total / data.quantity
        embeddings = await self._embedding_map([offer.id for offer in offers])
        reservations = await self._reservation_map([offer.id for offer in offers])
        bundle_offer_ids = await self._bundle_offer_ids([offer.id for offer in offers])
        choices: list[list[_Allocation]] = []
        for offer in offers:
            embedding = embeddings.get(offer.id)
            if embedding is None:
                continue
            vector_score = max(
                0.0,
                min(1.0, (local_embeddings.cosine(query_vector[0], embedding) + 1) / 2),
            )
            labels = {tag.label.casefold() for tag in offer.tags}
            semantic_score = (
                len(query_tags & labels) / len(query_tags | labels)
                if query_tags or labels
                else 0.0
            )
            offer_choices: list[_Allocation] = []
            available = max(0, offer.remaining_quantity - reservations.get(offer.id, 0))
            quantities = (
                [available]
                if offer.id in bundle_offer_ids and available <= data.quantity
                else range(1, min(available, data.quantity) + 1)
            )
            for quantity in quantities:
                if quantity <= 0:
                    continue
                price = offer_pricing.quote(offer, quantity, offer.tiers)
                price_score = max(
                    0.0,
                    min(
                        1.0, 1.0 - float(price.effective_unit_price / (target_unit * 2))
                    ),
                )
                weighted = (
                    price_score * weights["price"]
                    + vector_score * weights["vector"]
                    + semantic_score * weights["semantic"]
                )
                offer_choices.append(
                    _Allocation(
                        offer.id,
                        quantity,
                        price.total_price,
                        price.effective_unit_price,
                        price_score,
                        vector_score,
                        semantic_score,
                        weighted,
                    )
                )
            choices.append(offer_choices)
        state = self._allocate(choices, data.quantity, max_total)
        if state is None:
            return await self._kill(data, "no exact fill within target tolerance")
        return await self._settle(data, state, weights)

    async def purchase(
        self, offer_id: int, data: OfferPurchaseCreate
    ) -> OfferPurchaseRead:
        existing = await self.session.execute(
            select(OfferPurchase).where(
                OfferPurchase.buyer_id == data.buyer_id,
                OfferPurchase.idempotency_key == data.idempotency_key,
            )
        )
        prior = existing.scalar_one_or_none()
        if prior is not None:
            return OfferPurchaseRead.model_validate(prior, from_attributes=True)
        buyer = await self.session.get(Participant, data.buyer_id)
        if buyer is None or buyer.role != ParticipantRole.BUYER:
            raise ValueError("buyer_id must reference a buyer")
        offer = await self._load_offer(offer_id, for_update=True)
        if offer is None or offer.status != OfferStatus.ACTIVE:
            raise ValueError("offer is not active")
        reserved = await self._reservation_map([offer_id])
        if data.quantity > offer.remaining_quantity - reserved.get(offer_id, 0):
            raise ValueError("quantity exceeds unreserved inventory")
        bundle_result = await self.session.execute(
            select(OfferBundle)
            .options(selectinload(OfferBundle.components))
            .where(
                OfferBundle.bundle_offer_id == offer_id,
                OfferBundle.status == BundleStatus.ACTIVE,
            )
            .with_for_update()
        )
        bundle = bundle_result.scalar_one_or_none()
        if bundle is not None and data.quantity != offer.remaining_quantity:
            raise ValueError("composite bundles must be purchased in full")
        price = offer_pricing.quote(offer, data.quantity, offer.tiers)
        purchase = OfferPurchase(
            offer_id=offer.id,
            buyer_id=data.buyer_id,
            quantity=data.quantity,
            unit_price=float(price.effective_unit_price),
            total_price=float(price.total_price),
            idempotency_key=data.idempotency_key,
        )
        offer.remaining_quantity -= data.quantity
        offer.version += 1
        if offer.remaining_quantity == 0:
            offer.status = OfferStatus.EXHAUSTED
        if bundle is not None:
            source_ids = sorted(
                component.source_offer_id for component in bundle.components
            )
            sources_result = await self.session.execute(
                select(InventoryOffer)
                .where(InventoryOffer.id.in_(source_ids))
                .order_by(InventoryOffer.id)
                .with_for_update()
            )
            sources = {source.id: source for source in sources_result.scalars().all()}
            for component in bundle.components:
                source = sources[component.source_offer_id]
                if source.remaining_quantity < component.reserved_quantity:
                    raise ValueError("bundle source inventory changed")
                source.remaining_quantity -= component.reserved_quantity
                source.version += 1
                if source.remaining_quantity == 0:
                    source.status = OfferStatus.EXHAUSTED
            bundle.status = BundleStatus.SOLD
            bundle.version += 1
        self.session.add(purchase)
        await self.session.commit()
        await self.session.refresh(purchase)
        ontology_sync.enqueue(ResourceKind.PURCHASE, purchase.id)
        ontology_sync.enqueue(ResourceKind.OFFER, offer.id)
        await self._publish(
            "offer_inventory_changed",
            offer.id,
            {"remaining_quantity": offer.remaining_quantity},
        )
        return OfferPurchaseRead.model_validate(purchase, from_attributes=True)

    async def auction_remainder(self, offer_id: int, duration_minutes: int) -> int:
        offer = await self._load_offer(offer_id, for_update=True)
        if offer is None or offer.status not in {
            OfferStatus.ACTIVE,
            OfferStatus.PAUSED,
        }:
            raise ValueError("offer is not available for remainder auction")
        if offer.remaining_quantity <= 0:
            raise ValueError("offer has no remaining inventory")
        if await self._bundle_offer_ids([offer.id]):
            raise ValueError("release a bundle before auctioning source inventory")
        reserved = await self._reservation_map([offer.id])
        if reserved.get(offer.id, 0) > 0:
            raise ValueError("release active bundles before auctioning this inventory")
        available = offer.remaining_quantity - reserved.get(offer.id, 0)
        if available <= 0:
            raise ValueError("all remaining inventory is reserved")
        profile_result = await self.session.execute(
            select(SupplierProfile).where(
                SupplierProfile.participant_id == offer.supplier_id
            )
        )
        profile = profile_result.scalar_one_or_none()
        auction_type = (
            profile.preferred_auction_type if profile else AuctionType.ENGLISH
        )
        current = offer_pricing.quote(offer, available, offer.tiers)
        market = MarketMakerService(self.session)
        lot = await market.create_lot(
            LotCreate(
                supplier_id=offer.supplier_id,
                title=f"{offer.title} — remainder",
                description=offer.description,
                category=offer.category,
                grade=offer.grade,
                quantity=available,
                auction_type=auction_type.value,
                reserve_price=float(current.total_price),
                ask_price=float(current.total_price),
                floor_price=float(Decimal(str(offer.floor_unit_price)) * available)
                if auction_type == AuctionType.DUTCH
                else 0,
                country=offer.country,
            )
        )
        offer.remainder_lot_id = lot.id
        offer.status = OfferStatus.AUCTIONED
        offer.version += 1
        await self.session.commit()
        ontology_sync.enqueue(ResourceKind.OFFER, offer.id)
        await market.go_live(lot.id, duration_minutes=duration_minutes)
        await self._publish("offer_remainder_auctioned", offer.id, {"lot_id": lot.id})
        return lot.id

    async def backfill_scraped_drafts(self) -> int:
        result = await self.session.execute(
            select(Lot).where(
                Lot.data_source == DataSource.SCRAPED,
                Lot.status == LotStatus.DRAFT,
                ~Lot.id.in_(
                    select(InventoryOffer.source_lot_id).where(
                        InventoryOffer.source_lot_id.is_not(None)
                    )
                ),
            )
        )
        lots = list(result.scalars().all())
        created = 0
        for lot in lots:
            profile_result = await self.session.execute(
                select(SupplierProfile).where(
                    SupplierProfile.participant_id == lot.supplier_id
                )
            )
            profile = profile_result.scalar_one_or_none()
            if profile is None:
                continue
            policy = await self._ensure_policy(profile)
            unit = lot.ask_price / lot.quantity
            offer = InventoryOffer(
                supplier_id=lot.supplier_id,
                source_lot_id=lot.id,
                external_id=lot.external_id,
                title=lot.title,
                description=lot.description,
                category=lot.category,
                grade=lot.grade,
                country=lot.country,
                original_quantity=lot.quantity,
                remaining_quantity=lot.quantity,
                base_unit_price=unit,
                floor_unit_price=max(0.01, unit * policy.floor_ratio),
                decay_percent=policy.default_decay_percent,
                decay_interval_seconds=policy.decay_interval_seconds,
                decay_started_at=datetime.now(timezone.utc),
                status=OfferStatus.ACTIVE,
                tiers=[],
                tags=[],
            )
            self.session.add(offer)
            await self.session.flush()
            for quantity, discount in ((10, 0.05), (25, 0.10), (50, 0.15)):
                if quantity <= lot.quantity:
                    offer.tiers.append(
                        VolumeDiscountTier(
                            min_quantity=quantity, discount_percent=discount
                        )
                    )
            self._replace_tags(offer, [lot.category, lot.grade])
            lot.status = LotStatus.CANCELLED
            created += 1
        await self.session.commit()
        for offer in await self._active_offers():
            self._enqueue_offer_graph(offer)
        if created:
            await self._ensure_embeddings(await self._active_offers())
        return created

    async def _ensure_policy(self, profile: SupplierProfile) -> SellerPolicy:
        result = await self.session.execute(
            select(SellerPolicy).where(SellerPolicy.supplier_profile_id == profile.id)
        )
        policy = result.scalar_one_or_none()
        if policy is None:
            policy = SellerPolicy(
                supplier_profile_id=profile.id,
                default_decay_percent=round(0.005 + profile.urgency * 0.025, 4),
                decay_interval_seconds=30 if profile.urgency > 0.7 else 60,
                floor_ratio=round(0.55 + (1 - profile.urgency) * 0.2, 3),
                remainder_age_seconds=180,
                remainder_quantity_threshold=max(1, profile.max_live_lots * 5),
            )
            self.session.add(policy)
            await self.session.flush()
        return policy

    async def _ensure_embeddings(self, offers: list[InventoryOffer]) -> None:
        pending: list[tuple[InventoryOffer, str, str]] = []
        for offer in offers:
            text = local_embeddings.source_text(
                offer, [tag.label for tag in offer.tags]
            )
            source_hash = local_embeddings.source_hash(text)
            result = await self.session.execute(
                select(ProductEmbedding).where(
                    ProductEmbedding.offer_id == offer.id,
                    ProductEmbedding.model_name == local_embeddings.model_name,
                )
            )
            existing = result.scalar_one_or_none()
            if existing is None or existing.source_hash != source_hash:
                if existing is not None:
                    await self.session.delete(existing)
                pending.append((offer, text, source_hash))
        if not pending:
            return
        vectors = await asyncio.to_thread(
            local_embeddings.encode, [item[1] for item in pending]
        )
        for (offer, _, source_hash), vector in zip(pending, vectors, strict=True):
            self.session.add(
                ProductEmbedding(
                    offer_id=offer.id,
                    model_name=local_embeddings.model_name,
                    source_hash=source_hash,
                    dimensions=len(vector),
                    vector=local_embeddings.pack(vector),
                )
            )
        await self.session.commit()

    async def _embedding_map(self, offer_ids: list[int]) -> dict[int, object]:
        result = await self.session.execute(
            select(ProductEmbedding).where(
                ProductEmbedding.offer_id.in_(offer_ids),
                ProductEmbedding.model_name == local_embeddings.model_name,
            )
        )
        return {
            item.offer_id: local_embeddings.unpack(item.vector, item.dimensions)
            for item in result.scalars().all()
        }

    def _allocate(
        self,
        offer_choices: list[list[_Allocation]],
        requested: int,
        max_total: Decimal,
    ) -> _State | None:
        frontier: dict[int, list[_State]] = {0: [_State(Decimal("0"), 0.0, [])]}
        for choices in offer_choices:
            updated = {quantity: list(states) for quantity, states in frontier.items()}
            for filled, states in frontier.items():
                for state in states:
                    for allocation in choices:
                        quantity = filled + allocation.quantity
                        cost = state.cost + allocation.total
                        if quantity > requested or cost > max_total:
                            continue
                        updated.setdefault(quantity, []).append(
                            _State(
                                cost,
                                state.score
                                + allocation.weighted_score * allocation.quantity,
                                [*state.allocations, allocation],
                            )
                        )
            frontier = {
                quantity: self._prune(states) for quantity, states in updated.items()
            }
        candidates = frontier.get(requested, [])
        if not candidates:
            return None
        return max(candidates, key=lambda state: (state.score, -state.cost))

    def _prune(self, states: list[_State]) -> list[_State]:
        states.sort(key=lambda state: (state.cost, -state.score))
        result: list[_State] = []
        best_score = -1.0
        for state in states:
            if state.score > best_score:
                result.append(state)
                best_score = state.score
        return result[-128:]

    async def _settle(
        self,
        data: FillOrKillCreate,
        state: _State,
        weights: dict[str, float],
    ) -> ConsignmentOrderRead:
        offer_ids = sorted(allocation.offer_id for allocation in state.allocations)
        locked_result = await self.session.execute(
            select(InventoryOffer)
            .options(selectinload(InventoryOffer.tiers))
            .where(InventoryOffer.id.in_(offer_ids))
            .order_by(InventoryOffer.id)
            .with_for_update()
        )
        locked = {offer.id: offer for offer in locked_result.scalars().all()}
        reservations = await self._reservation_map(offer_ids)
        final_total = Decimal("0")
        for allocation in state.allocations:
            offer = locked.get(allocation.offer_id)
            if (
                offer is None
                or offer.status != OfferStatus.ACTIVE
                or offer.remaining_quantity - reservations.get(offer.id, 0)
                < allocation.quantity
            ):
                await self.session.rollback()
                return await self._kill(data, "inventory changed during matching")
            price = offer_pricing.quote(offer, allocation.quantity, offer.tiers)
            allocation.total = price.total_price
            allocation.unit_price = price.effective_unit_price
            final_total += price.total_price
        maximum = Decimal(str(data.target_total)) * (
            Decimal("1") + Decimal(str(data.tolerance_percent))
        )
        if final_total > maximum:
            await self.session.rollback()
            return await self._kill(data, "price changed beyond target tolerance")
        order = ConsignmentOrder(
            buyer_id=data.buyer_id,
            query_text=data.query_text,
            semantic_tags=data.semantic_tags,
            requested_quantity=data.quantity,
            target_total=data.target_total,
            tolerance_percent=data.tolerance_percent,
            match_preset=MatchPreset(data.match_preset.value),
            weights=weights,
            final_total=float(final_total),
            status=ConsignmentStatus.FILLED,
            idempotency_key=data.idempotency_key,
            fills=[],
        )
        self.session.add(order)
        await self.session.flush()
        for index, allocation in enumerate(state.allocations):
            offer = locked[allocation.offer_id]
            offer.remaining_quantity -= allocation.quantity
            offer.version += 1
            if offer.remaining_quantity == 0:
                offer.status = OfferStatus.EXHAUSTED
            purchase = OfferPurchase(
                offer_id=offer.id,
                buyer_id=data.buyer_id,
                quantity=allocation.quantity,
                unit_price=float(allocation.unit_price),
                total_price=float(allocation.total),
                idempotency_key=f"{data.idempotency_key}:{index}",
            )
            self.session.add(purchase)
            await self.session.flush()
            order.fills.append(
                ConsignmentFill(
                    offer_id=offer.id,
                    purchase_id=purchase.id,
                    quantity=allocation.quantity,
                    total_price=float(allocation.total),
                    price_score=allocation.price_score,
                    vector_score=allocation.vector_score,
                    semantic_score=allocation.semantic_score,
                    weighted_score=allocation.weighted_score,
                )
            )
            bundle_result = await self.session.execute(
                select(OfferBundle)
                .options(selectinload(OfferBundle.components))
                .where(
                    OfferBundle.bundle_offer_id == offer.id,
                    OfferBundle.status == BundleStatus.ACTIVE,
                )
                .with_for_update()
            )
            bundle = bundle_result.scalar_one_or_none()
            if bundle is not None:
                source_ids = sorted(
                    component.source_offer_id for component in bundle.components
                )
                source_result = await self.session.execute(
                    select(InventoryOffer)
                    .where(InventoryOffer.id.in_(source_ids))
                    .order_by(InventoryOffer.id)
                    .with_for_update()
                )
                sources = {
                    source.id: source for source in source_result.scalars().all()
                }
                for component in bundle.components:
                    source = sources[component.source_offer_id]
                    source.remaining_quantity -= component.reserved_quantity
                    source.version += 1
                    if source.remaining_quantity == 0:
                        source.status = OfferStatus.EXHAUSTED
                bundle.status = BundleStatus.SOLD
                bundle.version += 1
        await self.session.commit()
        ontology_sync.enqueue(ResourceKind.CONSIGNMENT, order.id)
        for fill in order.fills:
            ontology_sync.enqueue(ResourceKind.CONSIGNMENT_FILL, fill.id)
            ontology_sync.enqueue(ResourceKind.PURCHASE, fill.purchase_id)
            ontology_sync.enqueue(ResourceKind.OFFER, fill.offer_id)
        await self._publish(
            "consignment_filled",
            None,
            {"order_id": order.id, "total": float(final_total)},
        )
        return await self._order_read(order)

    async def _kill(self, data: FillOrKillCreate, reason: str) -> ConsignmentOrderRead:
        order = ConsignmentOrder(
            buyer_id=data.buyer_id,
            query_text=data.query_text,
            semantic_tags=data.semantic_tags,
            requested_quantity=data.quantity,
            target_total=data.target_total,
            tolerance_percent=data.tolerance_percent,
            match_preset=MatchPreset(data.match_preset.value),
            weights=_PRESET_WEIGHTS[MatchPreset(data.match_preset.value)],
            status=ConsignmentStatus.KILLED,
            killed_reason=reason,
            idempotency_key=data.idempotency_key,
            fills=[],
        )
        self.session.add(order)
        await self.session.commit()
        ontology_sync.enqueue(ResourceKind.CONSIGNMENT, order.id)
        await self._publish(
            "consignment_killed", None, {"order_id": order.id, "reason": reason}
        )
        return await self._order_read(order)

    async def _order_read(self, order: ConsignmentOrder) -> ConsignmentOrderRead:
        result = await self.session.execute(
            select(ConsignmentOrder)
            .options(selectinload(ConsignmentOrder.fills))
            .where(ConsignmentOrder.id == order.id)
        )
        loaded = result.scalar_one()
        fills: list[ConsignmentFillRead] = []
        for fill in loaded.fills:
            purchase = await self.session.get(OfferPurchase, fill.purchase_id)
            offer = await self.session.get(InventoryOffer, fill.offer_id)
            assert purchase is not None and offer is not None
            fills.append(
                ConsignmentFillRead(
                    offer_id=fill.offer_id,
                    supplier_id=offer.supplier_id,
                    quantity=fill.quantity,
                    unit_price=purchase.unit_price,
                    total_price=fill.total_price,
                    price_score=fill.price_score,
                    vector_score=fill.vector_score,
                    semantic_score=fill.semantic_score,
                    weighted_score=fill.weighted_score,
                )
            )
        return ConsignmentOrderRead(
            id=loaded.id,
            buyer_id=loaded.buyer_id,
            query_text=loaded.query_text,
            requested_quantity=loaded.requested_quantity,
            target_total=loaded.target_total,
            tolerance_percent=loaded.tolerance_percent,
            match_preset=loaded.match_preset.value,
            final_total=loaded.final_total,
            status=loaded.status.value,
            killed_reason=loaded.killed_reason,
            fills=fills,
            created_at=loaded.created_at,
        )

    async def _active_offers(self) -> list[InventoryOffer]:
        result = await self.session.execute(
            select(InventoryOffer)
            .options(
                selectinload(InventoryOffer.tiers),
                selectinload(InventoryOffer.tags),
            )
            .where(
                InventoryOffer.status == OfferStatus.ACTIVE,
                InventoryOffer.remaining_quantity > 0,
            )
            .order_by(InventoryOffer.id)
        )
        return list(result.scalars().all())

    async def _reservation_map(self, offer_ids: list[int]) -> dict[int, int]:
        if not offer_ids:
            return {}
        result = await self.session.execute(
            select(
                BundleComponent.source_offer_id,
                func.sum(BundleComponent.reserved_quantity),
            )
            .join(OfferBundle, OfferBundle.id == BundleComponent.bundle_id)
            .where(
                BundleComponent.source_offer_id.in_(offer_ids),
                OfferBundle.status == BundleStatus.ACTIVE,
            )
            .group_by(BundleComponent.source_offer_id)
        )
        return {int(offer_id): int(quantity) for offer_id, quantity in result.all()}

    async def _bundle_offer_ids(self, offer_ids: list[int]) -> set[int]:
        if not offer_ids:
            return set()
        result = await self.session.execute(
            select(OfferBundle.bundle_offer_id).where(
                OfferBundle.bundle_offer_id.in_(offer_ids)
            )
        )
        return set(result.scalars().all())

    async def _load_offer(
        self, offer_id: int, *, for_update: bool = False
    ) -> InventoryOffer | None:
        query = (
            select(InventoryOffer)
            .options(
                selectinload(InventoryOffer.tiers),
                selectinload(InventoryOffer.tags),
            )
            .where(InventoryOffer.id == offer_id)
        )
        if for_update:
            query = query.with_for_update()
        return (await self.session.execute(query)).scalar_one_or_none()

    def _replace_tiers(self, offer: InventoryOffer, tiers: list[object]) -> None:
        offer.tiers.clear()
        for tier in sorted(tiers, key=lambda item: item.min_quantity):
            offer.tiers.append(
                VolumeDiscountTier(
                    min_quantity=tier.min_quantity,
                    discount_percent=tier.discount_percent,
                )
            )

    def _replace_tags(self, offer: InventoryOffer, tags: list[str]) -> None:
        offer.tags.clear()
        for label in sorted(
            {" ".join(tag.strip().split()) for tag in tags if tag.strip()}
        ):
            offer.tags.append(
                OfferSemanticTag(
                    tag_iri=f"urn:gonefleek:tag:{quote(label.casefold(), safe='')}",
                    label=label,
                    source="seller",
                    confidence=1.0,
                )
            )

    def _offer_read(
        self,
        offer: InventoryOffer,
        *,
        reserved: int = 0,
        is_bundle: bool = False,
    ) -> InventoryOfferRead:
        price = offer_pricing.quote(offer, 1, offer.tiers)
        return InventoryOfferRead(
            id=offer.id,
            supplier_id=offer.supplier_id,
            title=offer.title,
            description=offer.description,
            category=offer.category,
            grade=offer.grade,
            country=offer.country,
            original_quantity=offer.original_quantity,
            remaining_quantity=offer.remaining_quantity,
            base_unit_price=offer.base_unit_price,
            floor_unit_price=offer.floor_unit_price,
            current_unit_price=float(price.decayed_unit_price),
            decay_percent=offer.decay_percent,
            decay_interval_seconds=offer.decay_interval_seconds,
            completed_intervals=price.completed_intervals,
            status=offer.status.value,
            version=offer.version,
            remainder_lot_id=offer.remainder_lot_id,
            tiers=[
                {
                    "min_quantity": tier.min_quantity,
                    "discount_percent": tier.discount_percent,
                }
                for tier in sorted(offer.tiers, key=lambda item: item.min_quantity)
            ],
            semantic_tags=[tag.label for tag in offer.tags],
            created_at=offer.created_at,
            updated_at=offer.updated_at,
            available_quantity=max(0, offer.remaining_quantity - reserved),
            reserved_quantity=reserved,
            external_id=offer.external_id,
            is_bundle=is_bundle,
        )

    async def _publish(
        self, event: str, offer_id: int | None, payload: dict[str, object]
    ) -> None:
        await event_bus.publish(
            MarketEvent(
                event=event, lot_id=None, payload={"offer_id": offer_id, **payload}
            )
        )

    def _enqueue_offer_graph(self, offer: InventoryOffer) -> None:
        ontology_sync.enqueue(ResourceKind.OFFER, offer.id)
        for tier in offer.tiers:
            ontology_sync.enqueue(ResourceKind.DISCOUNT_TIER, tier.id)
        for tag in offer.tags:
            ontology_sync.enqueue(ResourceKind.SEMANTIC_TAG, tag.id)
