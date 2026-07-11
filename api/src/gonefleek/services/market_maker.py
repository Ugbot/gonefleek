from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from gonefleek.cache import cache_service
from gonefleek.config import settings
from gonefleek.models.entities import (
    AuctionType,
    Bid,
    BidStatus,
    DataSource,
    Lot,
    LotStatus,
    ObservationSource,
    Participant,
    ParticipantRole,
    PriceObservation,
)
from gonefleek.ontology import ResourceKind, ontology_sync
from gonefleek.schemas import (
    BidCreate,
    BidRead,
    LotCreate,
    LotMatchResult,
    LotRead,
    MarketEvent,
    ParticipantCreate,
    ParticipantRead,
)
from gonefleek.services.event_bus import event_bus
from gonefleek.utils.time import utcnow


class MarketMakerService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_participant(self, data: ParticipantCreate) -> ParticipantRead:
        participant = Participant(
            name=data.name,
            email=data.email,
            role=ParticipantRole(data.role.value),
        )
        self.session.add(participant)
        await self.session.commit()
        await self.session.refresh(participant)
        ontology_sync.enqueue(ResourceKind.PARTICIPANT, participant.id)
        return ParticipantRead.model_validate(participant)

    async def list_participants(
        self, role: ParticipantRole | None = None
    ) -> list[ParticipantRead]:
        query = select(Participant).order_by(Participant.created_at.desc())
        if role is not None:
            query = query.where(Participant.role == role)
        result = await self.session.execute(query)
        return [ParticipantRead.model_validate(p) for p in result.scalars().all()]

    async def create_lot(self, data: LotCreate) -> LotRead:
        supplier = await self.session.get(Participant, data.supplier_id)
        if supplier is None or supplier.role != ParticipantRole.SUPPLIER:
            raise ValueError("supplier_id must reference an existing supplier")

        if data.ask_price < data.reserve_price:
            raise ValueError("ask_price must be >= reserve_price")

        if data.auction_type == AuctionType.DUTCH and data.floor_price <= 0:
            raise ValueError("Dutch auctions require a floor_price > 0")

        lot = Lot(
            supplier_id=data.supplier_id,
            title=data.title,
            description=data.description,
            category=data.category,
            grade=data.grade,
            quantity=data.quantity,
            auction_type=AuctionType(data.auction_type.value),
            reserve_price=data.reserve_price,
            ask_price=data.ask_price,
            floor_price=data.floor_price,
            current_price=data.ask_price,
            min_bid_increment=data.min_bid_increment,
            dutch_tick_amount=data.dutch_tick_amount,
            dutch_tick_seconds=data.dutch_tick_seconds,
            data_source=DataSource(data.data_source.value),
            source_url=data.source_url,
            external_id=data.external_id,
            image_url=data.image_url,
            country=data.country,
            status=LotStatus.DRAFT,
        )
        self.session.add(lot)
        await self.session.commit()
        await self.session.refresh(lot)
        ontology_sync.enqueue(ResourceKind.LOT, lot.id)
        return LotRead.model_validate(lot)

    async def list_lots(self, status: LotStatus | None = None) -> list[LotRead]:
        query = select(Lot).order_by(Lot.created_at.desc())
        if status is not None:
            query = query.where(Lot.status == status)
        result = await self.session.execute(query)
        return [LotRead.model_validate(lot) for lot in result.scalars().all()]

    async def get_lot(self, lot_id: int) -> LotRead | None:
        lot = await self.session.get(Lot, lot_id)
        if lot is None:
            return None
        return LotRead.model_validate(lot)

    async def list_bids(self, lot_id: int) -> list[BidRead]:
        result = await self.session.execute(
            select(Bid)
            .where(Bid.lot_id == lot_id)
            .order_by(Bid.amount.desc(), Bid.created_at.desc())
        )
        return [BidRead.model_validate(bid) for bid in result.scalars().all()]

    async def go_live(self, lot_id: int, duration_minutes: int = 30) -> LotRead:
        lot = await self._get_lot_for_update(lot_id)
        if lot.status != LotStatus.DRAFT:
            raise ValueError("Only draft lots can go live")

        now = utcnow()
        lot.status = LotStatus.LIVE
        lot.ends_at = now + timedelta(minutes=duration_minutes)
        if lot.auction_type == AuctionType.DUTCH:
            lot.current_price = lot.ask_price

        await self.session.commit()
        await self.session.refresh(lot)
        ontology_sync.enqueue(ResourceKind.LOT, lot.id)
        lot_read = LotRead.model_validate(lot)
        await event_bus.publish(
            MarketEvent(
                event="lot_live",
                lot_id=lot.id,
                payload=lot_read.model_dump(mode="json"),
            )
        )
        cache_service.invalidate_lots(lot.id)
        return lot_read

    async def place_bid(
        self, lot_id: int, data: BidCreate
    ) -> tuple[BidRead, LotMatchResult | None]:
        lot = await self._get_lot_for_update(lot_id)
        if lot.status != LotStatus.LIVE:
            raise ValueError("Bids can only be placed on live lots")

        buyer = await self.session.get(Participant, data.buyer_id)
        if buyer is None or buyer.role != ParticipantRole.BUYER:
            raise ValueError("buyer_id must reference an existing buyer")

        now = utcnow()
        if lot.ends_at and now > lot.ends_at:
            lot.status = LotStatus.EXPIRED
            await self.session.commit()
            ontology_sync.enqueue(ResourceKind.LOT, lot.id)
            raise ValueError("Auction has expired")

        match_result: LotMatchResult | None = None

        if lot.auction_type == AuctionType.ENGLISH:
            minimum = await self._minimum_english_bid(lot)
            if data.amount < minimum:
                raise ValueError(f"Bid must be at least {minimum:.2f}")

            outbid_ids = await self._outbid_existing(lot)
            bid = Bid(
                lot_id=lot.id,
                buyer_id=data.buyer_id,
                amount=data.amount,
                status=BidStatus.WINNING,
            )
            self.session.add(bid)
            lot.current_price = data.amount

            if (
                lot.ends_at
                and (lot.ends_at - now).total_seconds()
                < settings.auction_extension_seconds
            ):
                lot.ends_at = now + timedelta(
                    seconds=settings.auction_extension_seconds
                )

            await self.session.commit()
            await self.session.refresh(bid)
            ontology_sync.enqueue(ResourceKind.LOT, lot.id)
            ontology_sync.enqueue(ResourceKind.BID, bid.id)
            for outbid_id in outbid_ids:
                ontology_sync.enqueue(ResourceKind.BID, outbid_id)

            bid_read = BidRead.model_validate(bid)
            await event_bus.publish(
                MarketEvent(
                    event="bid_placed",
                    lot_id=lot.id,
                    payload={
                        "bid": bid_read.model_dump(mode="json"),
                        "current_price": lot.current_price,
                    },
                )
            )

            if data.amount >= lot.ask_price:
                match_result = await self._match_lot(lot, bid)

        else:
            if data.amount < lot.current_price:
                raise ValueError(
                    f"Dutch auction accepts bids at or above current price ({lot.current_price:.2f})"
                )
            bid = Bid(
                lot_id=lot.id,
                buyer_id=data.buyer_id,
                amount=lot.current_price,
                status=BidStatus.WINNING,
            )
            self.session.add(bid)
            await self.session.commit()
            await self.session.refresh(bid)
            ontology_sync.enqueue(ResourceKind.LOT, lot.id)
            ontology_sync.enqueue(ResourceKind.BID, bid.id)
            bid_read = BidRead.model_validate(bid)
            await event_bus.publish(
                MarketEvent(
                    event="bid_accepted",
                    lot_id=lot.id,
                    payload={
                        "bid": bid_read.model_dump(mode="json"),
                        "match_price": lot.current_price,
                    },
                )
            )
            match_result = await self._match_lot(lot, bid)

        cache_service.invalidate_lots(lot_id)
        return bid_read, match_result

    async def instant_buy(self, lot_id: int, buyer_id: int) -> LotMatchResult:
        lot = await self._get_lot_for_update(lot_id)
        if lot.status != LotStatus.LIVE:
            raise ValueError("Instant buy is only available on live lots")

        buyer = await self.session.get(Participant, buyer_id)
        if buyer is None or buyer.role != ParticipantRole.BUYER:
            raise ValueError("buyer_id must reference an existing buyer")

        outbid_ids = await self._outbid_existing(lot)
        bid = Bid(
            lot_id=lot.id,
            buyer_id=buyer_id,
            amount=lot.ask_price,
            status=BidStatus.WINNING,
        )
        self.session.add(bid)
        lot.current_price = lot.ask_price
        await self.session.commit()
        await self.session.refresh(bid)
        ontology_sync.enqueue(ResourceKind.LOT, lot.id)
        ontology_sync.enqueue(ResourceKind.BID, bid.id)
        for outbid_id in outbid_ids:
            ontology_sync.enqueue(ResourceKind.BID, outbid_id)
        return await self._match_lot(lot, bid)

    async def tick_dutch_auctions(self) -> list[LotRead]:
        now = utcnow()
        result = await self.session.execute(
            select(Lot)
            .where(
                Lot.status == LotStatus.LIVE,
                Lot.auction_type == AuctionType.DUTCH,
            )
            .with_for_update()
        )
        updated: list[LotRead] = []
        for lot in result.scalars().all():
            if lot.ends_at and now > lot.ends_at:
                lot.status = LotStatus.EXPIRED
                await event_bus.publish(
                    MarketEvent(
                        event="lot_expired",
                        lot_id=lot.id,
                        payload={"reason": "time_limit"},
                    )
                )
                updated.append(LotRead.model_validate(lot))
                continue

            next_price = max(lot.floor_price, lot.current_price - lot.dutch_tick_amount)
            if next_price == lot.current_price:
                lot.status = LotStatus.EXPIRED
                await event_bus.publish(
                    MarketEvent(
                        event="lot_expired",
                        lot_id=lot.id,
                        payload={"reason": "floor_reached"},
                    )
                )
            else:
                lot.current_price = next_price
                await event_bus.publish(
                    MarketEvent(
                        event="dutch_tick",
                        lot_id=lot.id,
                        payload={
                            "current_price": lot.current_price,
                            "floor_price": lot.floor_price,
                        },
                    )
                )
            updated.append(LotRead.model_validate(lot))

        await self.session.commit()
        for lot in updated:
            ontology_sync.enqueue(ResourceKind.LOT, lot.id)
        return updated

    async def finalize_expired_auctions(self) -> list[LotMatchResult]:
        now = utcnow()
        result = await self.session.execute(
            select(Lot)
            .options(selectinload(Lot.bids))
            .where(
                Lot.status == LotStatus.LIVE,
                Lot.auction_type == AuctionType.ENGLISH,
                Lot.ends_at.is_not(None),
                Lot.ends_at <= now,
            )
            .with_for_update()
        )

        outcomes: list[LotMatchResult] = []
        for lot in result.scalars().all():
            winning_bid = self._highest_bid(lot.bids)
            if winning_bid and winning_bid.amount >= lot.reserve_price:
                outcomes.append(await self._match_lot(lot, winning_bid))
            else:
                lot.status = LotStatus.EXPIRED
                await self.session.commit()
                await self.session.refresh(lot)
                ontology_sync.enqueue(ResourceKind.LOT, lot.id)
                await event_bus.publish(
                    MarketEvent(
                        event="lot_expired",
                        lot_id=lot.id,
                        payload={"reason": "reserve_not_met"},
                    )
                )
                outcomes.append(
                    LotMatchResult(
                        lot=LotRead.model_validate(lot),
                        winning_bid=None,
                        match_price=None,
                    )
                )
        return outcomes

    async def _get_lot_for_update(self, lot_id: int) -> Lot:
        result = await self.session.execute(
            select(Lot).where(Lot.id == lot_id).with_for_update()
        )
        lot = result.scalar_one_or_none()
        if lot is None:
            raise ValueError("Lot not found")
        return lot

    async def _minimum_english_bid(self, lot: Lot) -> float:
        result = await self.session.execute(
            select(Bid.amount)
            .where(Bid.lot_id == lot.id, Bid.status == BidStatus.WINNING)
            .limit(1)
        )
        current_winning = result.scalar_one_or_none()
        if current_winning is None:
            return max(lot.reserve_price, lot.min_bid_increment)
        return current_winning + lot.min_bid_increment

    async def _outbid_existing(self, lot: Lot) -> list[int]:
        result = await self.session.execute(
            select(Bid).where(Bid.lot_id == lot.id, Bid.status == BidStatus.WINNING)
        )
        outbid_ids: list[int] = []
        for bid in result.scalars().all():
            bid.status = BidStatus.OUTBID
            outbid_ids.append(bid.id)
            await event_bus.publish(
                MarketEvent(
                    event="bid_outbid",
                    lot_id=lot.id,
                    payload={"bid_id": bid.id, "buyer_id": bid.buyer_id},
                )
            )
        return outbid_ids

    def _highest_bid(self, bids: list[Bid]) -> Bid | None:
        active = [b for b in bids if b.status in {BidStatus.WINNING, BidStatus.ACTIVE}]
        if not active:
            return None
        return max(active, key=lambda b: (b.amount, b.created_at))

    async def _match_lot(self, lot: Lot, winning_bid: Bid) -> LotMatchResult:
        lot.status = LotStatus.MATCHED
        lot.winning_bid_id = winning_bid.id
        lot.current_price = winning_bid.amount
        winning_bid.status = BidStatus.MATCHED

        await self.session.commit()
        await self.session.refresh(lot)
        await self.session.refresh(winning_bid)
        ontology_sync.enqueue(ResourceKind.LOT, lot.id)
        ontology_sync.enqueue(ResourceKind.BID, winning_bid.id)
        await self._record_match_observation(lot, winning_bid)

        result = LotMatchResult(
            lot=LotRead.model_validate(lot),
            winning_bid=BidRead.model_validate(winning_bid),
            match_price=winning_bid.amount,
        )
        await event_bus.publish(
            MarketEvent(
                event="lot_matched",
                lot_id=lot.id,
                payload=result.model_dump(mode="json"),
            )
        )
        cache_service.invalidate_lots(lot.id)
        return result

    async def _record_match_observation(self, lot: Lot, bid: Bid) -> None:
        external_id = f"match:{lot.id}:{bid.id}"
        existing = await self.session.execute(
            select(PriceObservation.id).where(
                PriceObservation.source == ObservationSource.AUCTION_MATCH,
                PriceObservation.external_id == external_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return
        observation = PriceObservation(
            source=ObservationSource.AUCTION_MATCH,
            source_name="gonefleek-market",
            external_id=external_id,
            observed_at=utcnow(),
            category=lot.category,
            grade=lot.grade,
            country=lot.country,
            quantity=lot.quantity,
            total_price=bid.amount,
            unit_price=bid.amount / lot.quantity,
            currency="GBP",
            confidence=1.0,
            source_url=lot.source_url,
            lot_id=lot.id,
        )
        self.session.add(observation)
        await self.session.commit()
        await self.session.refresh(observation)
        ontology_sync.enqueue(ResourceKind.PRICE_OBSERVATION, observation.id)
