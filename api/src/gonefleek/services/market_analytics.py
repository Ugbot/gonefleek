import asyncio
import random
from datetime import datetime, timezone
from decimal import Decimal

import numpy as np
from sklearn.decomposition import PCA
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from gonefleek.database import SessionLocal
from gonefleek.models.entities import (
    ConsignmentOrder,
    ConsignmentStatus,
    DemoRun,
    InventoryOffer,
    MarketMetricPoint,
    OfferPurchase,
    OfferStatus,
    Participant,
    ProductEmbedding,
)
from gonefleek.schemas import (
    FillOrKillCreate,
    InventoryOfferCreate,
    MatchPreset,
    ParticipantCreate,
    ParticipantRole as ParticipantRoleSchema,
)
from gonefleek.services.event_bus import event_bus
from gonefleek.services.market_maker import MarketMakerService
from gonefleek.services.offer_market import OfferMarketService
from gonefleek.services.offer_pricing import local_embeddings, offer_pricing
from gonefleek.schemas import MarketEvent


class MarketAnalyticsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def snapshot(
        self,
        *,
        demo_run_id: int | None = None,
        simulator_side: str | None = None,
        strategy: str | None = None,
    ) -> list[MarketMetricPoint]:
        offers = list(
            (
                await self.session.execute(
                    select(InventoryOffer).options(selectinload(InventoryOffer.tiers))
                )
            )
            .scalars()
            .all()
        )
        categories = sorted({offer.category for offer in offers}) or ["all"]
        points: list[MarketMetricPoint] = []
        for category in categories:
            rows = [offer for offer in offers if offer.category == category]
            active = [offer for offer in rows if offer.status == OfferStatus.ACTIVE]
            sold = sum(
                offer.original_quantity - offer.remaining_quantity for offer in rows
            )
            gross = Decimal("0")
            floor = Decimal("0")
            for offer in active:
                if offer.remaining_quantity:
                    price = offer_pricing.quote(offer, 1, offer.tiers)
                    gross += price.effective_unit_price * offer.remaining_quantity
                    floor += (
                        Decimal(str(offer.floor_unit_price)) * offer.remaining_quantity
                    )
            purchase_result = await self.session.execute(
                select(
                    func.coalesce(func.sum(OfferPurchase.total_price), 0),
                    func.coalesce(func.sum(OfferPurchase.quantity), 0),
                )
                .join(InventoryOffer, InventoryOffer.id == OfferPurchase.offer_id)
                .where(InventoryOffer.category == category)
            )
            revenue, purchased = purchase_result.one()
            order_result = await self.session.execute(
                select(
                    func.sum(
                        func.iif(
                            ConsignmentOrder.status == ConsignmentStatus.FILLED, 1, 0
                        )
                    ),
                    func.sum(
                        func.iif(
                            ConsignmentOrder.status == ConsignmentStatus.KILLED, 1, 0
                        )
                    ),
                )
            )
            filled, killed = order_result.one()
            point = MarketMetricPoint(
                demo_run_id=demo_run_id,
                category=category,
                active_supply=sum(offer.remaining_quantity for offer in active),
                reserved_units=0,
                sold_units=int(max(sold, purchased or 0)),
                gross_market_value=float(gross),
                protected_floor_value=float(floor),
                realized_revenue=float(revenue or 0),
                clearing_unit_price=(
                    float(revenue) / int(purchased) if purchased else None
                ),
                filled_consignments=int(filled or 0),
                killed_consignments=int(killed or 0),
                simulator_side=simulator_side,
                strategy=strategy,
            )
            self.session.add(point)
            points.append(point)
        await self.session.commit()
        await event_bus.publish(
            MarketEvent(
                event="market_metric_point",
                payload=self._aggregate_payload(points),
            )
        )
        return points

    async def summary(self) -> dict[str, object]:
        recent = list(
            (
                await self.session.execute(
                    select(MarketMetricPoint)
                    .order_by(MarketMetricPoint.id.desc())
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        if not recent:
            recent = await self.snapshot()
        latest_by_category: dict[str, MarketMetricPoint] = {}
        for point in recent:
            latest_by_category.setdefault(point.category, point)
        latest = list(latest_by_category.values())
        return {
            "active_supply": sum(point.active_supply for point in latest),
            "sold_units": sum(point.sold_units for point in latest),
            "gross_market_value": sum(point.gross_market_value for point in latest),
            "protected_floor_value": sum(
                point.protected_floor_value for point in latest
            ),
            "realized_revenue": sum(point.realized_revenue for point in latest),
            "filled_consignments": max(
                (point.filled_consignments for point in latest), default=0
            ),
            "killed_consignments": max(
                (point.killed_consignments for point in latest), default=0
            ),
        }

    async def timeseries(self, after_id: int = 0) -> list[dict[str, object]]:
        points = list(
            (
                await self.session.execute(
                    select(MarketMetricPoint)
                    .where(MarketMetricPoint.id > after_id)
                    .order_by(MarketMetricPoint.id)
                    .limit(2000)
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[datetime, list[MarketMetricPoint]] = {}
        for point in points:
            grouped.setdefault(point.recorded_at, []).append(point)
        return [
            self._aggregate_payload(group)
            for _, group in sorted(grouped.items())[-300:]
        ]

    def _aggregate_payload(
        self, points: list[MarketMetricPoint]
    ) -> dict[str, object]:
        sold_units = sum(point.sold_units for point in points)
        revenue = sum(point.realized_revenue for point in points)
        latest = max(points, key=lambda point: point.id)
        return {
            "id": latest.id,
            "time": latest.recorded_at.isoformat(),
            "category": "all",
            "active_supply": sum(point.active_supply for point in points),
            "reserved_units": sum(point.reserved_units for point in points),
            "sold_units": sold_units,
            "gross_market_value": sum(
                point.gross_market_value for point in points
            ),
            "floor_value": sum(point.protected_floor_value for point in points),
            "revenue": revenue,
            "clearing_price": revenue / sold_units if sold_units else None,
            "filled_consignments": max(
                (point.filled_consignments for point in points), default=0
            ),
            "killed_consignments": max(
                (point.killed_consignments for point in points), default=0
            ),
            "simulator_side": latest.simulator_side,
            "strategy": latest.strategy,
        }

    def _point_payload(self, point: MarketMetricPoint) -> dict[str, object]:
        return {
            "id": point.id,
            "time": point.recorded_at.isoformat(),
            "category": point.category,
            "active_supply": point.active_supply,
            "reserved_units": point.reserved_units,
            "sold_units": point.sold_units,
            "gross_market_value": point.gross_market_value,
            "floor_value": point.protected_floor_value,
            "revenue": point.realized_revenue,
            "clearing_price": point.clearing_unit_price,
            "simulator_side": point.simulator_side,
            "strategy": point.strategy,
        }

    async def orderbook(self, category: str | None) -> dict[str, object]:
        query = (
            select(InventoryOffer)
            .options(selectinload(InventoryOffer.tiers))
            .where(
                InventoryOffer.status == OfferStatus.ACTIVE,
                InventoryOffer.remaining_quantity > 0,
            )
        )
        if category:
            query = query.where(InventoryOffer.category == category)
        offers = list((await self.session.execute(query)).scalars().all())
        asks: dict[float, int] = {}
        for offer in offers:
            price = offer_pricing.quote(offer, 1, offer.tiers)
            level = float(price.effective_unit_price)
            asks[level] = asks.get(level, 0) + offer.remaining_quantity
        orders = list(
            (
                await self.session.execute(
                    select(ConsignmentOrder)
                    .order_by(ConsignmentOrder.id.desc())
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        bids: dict[float, int] = {}
        for order in orders:
            level = order.target_total / order.requested_quantity
            bids[level] = bids.get(level, 0) + order.requested_quantity
        ask_levels = self._depth(asks, ascending=True)
        bid_levels = self._depth(bids, ascending=False)
        best_ask = ask_levels[0]["price"] if ask_levels else None
        best_bid = bid_levels[0]["price"] if bid_levels else None
        raw_spread = best_ask - best_bid if best_ask and best_bid else None
        return {
            "asks": ask_levels,
            "bids": bid_levels,
            "spread": max(0.0, raw_spread) if raw_spread is not None else None,
            "crossed": bool(raw_spread is not None and raw_spread < 0),
            "midpoint": (best_ask + best_bid) / 2 if best_ask and best_bid else None,
        }

    async def semantic_map(self) -> list[dict[str, object]]:
        result = await self.session.execute(
            select(ProductEmbedding, InventoryOffer)
            .join(InventoryOffer, InventoryOffer.id == ProductEmbedding.offer_id)
            .where(InventoryOffer.status == OfferStatus.ACTIVE)
            .limit(300)
        )
        rows = result.all()
        if not rows:
            return []
        vectors = np.stack(
            [
                local_embeddings.unpack(embedding.vector, embedding.dimensions)
                for embedding, _ in rows
            ]
        )
        coords = (
            PCA(n_components=2, svd_solver="full").fit_transform(vectors)
            if len(rows) > 1
            else np.zeros((1, 2))
        )
        return [
            {
                "offer_id": offer.id,
                "title": offer.title,
                "category": offer.category,
                "supplier_id": offer.supplier_id,
                "quantity": offer.remaining_quantity,
                "price": offer.base_unit_price,
                "x": float(coord[0]),
                "y": float(coord[1]),
            }
            for (_, offer), coord in zip(rows, coords, strict=True)
        ]

    async def category_flow(self) -> dict[str, object]:
        result = await self.session.execute(
            select(OfferPurchase, InventoryOffer, Participant)
            .join(InventoryOffer, InventoryOffer.id == OfferPurchase.offer_id)
            .join(Participant, Participant.id == OfferPurchase.buyer_id)
        )
        links: dict[tuple[str, str], int] = {}
        nodes: set[str] = set()
        for purchase, offer, buyer in result.all():
            supplier = f"Seller {offer.supplier_id}"
            category = offer.category
            buyer_name = buyer.name
            for source, target in ((supplier, category), (category, buyer_name)):
                nodes.update((source, target))
                links[(source, target)] = (
                    links.get((source, target), 0) + purchase.quantity
                )
        return {
            "nodes": [{"name": name} for name in sorted(nodes)],
            "links": [
                {"source": source, "target": target, "value": value}
                for (source, target), value in links.items()
            ],
        }

    def _depth(
        self, levels: dict[float, int], *, ascending: bool
    ) -> list[dict[str, float]]:
        cumulative = 0
        result: list[dict[str, float]] = []
        for price, quantity in sorted(
            levels.items(), key=lambda item: item[0], reverse=not ascending
        ):
            cumulative += quantity
            result.append(
                {"price": price, "quantity": quantity, "cumulative": cumulative}
            )
        return result


class DemoService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory
        self._tasks: dict[int, asyncio.Task[None]] = {}

    async def start(self, seed: int) -> DemoRun:
        async with self._sessions() as session:
            run = DemoRun(seed=seed, status="running", phase="seeding")
            session.add(run)
            await session.commit()
            await session.refresh(run)
            self._tasks[run.id] = asyncio.create_task(self._run(run.id, seed))
            return run

    async def _run(self, run_id: int, seed: int) -> None:
        generator = random.Random(seed)
        try:
            async with self._sessions() as session:
                market = MarketMakerService(session)
                offers = OfferMarketService(session)
                sellers: list[Participant] = []
                buyers: list[Participant] = []
                for index in range(3):
                    sellers.append(
                        await self._participant(
                            session,
                            market,
                            f"Demo Seller {seed}-{index}",
                            f"demo-seller-{seed}-{index}@supplier.synthetic",
                            ParticipantRoleSchema.SUPPLIER,
                        )
                    )
                    buyers.append(
                        await self._participant(
                            session,
                            market,
                            f"Demo Buyer {seed}-{index}",
                            f"demo-buyer-{seed}-{index}@buyer.synthetic",
                            ParticipantRoleSchema.BUYER,
                        )
                    )
                categories = ("denim", "tees", "sportswear")
                for index, seller in enumerate(sellers):
                    await offers.create_offer(
                        InventoryOfferCreate(
                            supplier_id=seller.id,
                            title=f"Demo {categories[index].title()} Bale",
                            description=f"Curated vintage {categories[index]} wholesale inventory",
                            category=categories[index],
                            quantity=30,
                            base_unit_price=8 + index * 2,
                            floor_unit_price=5 + index,
                            decay_percent=0.03 + index * 0.01,
                            decay_interval_seconds=4,
                            semantic_tags=[categories[index], "vintage"],
                        )
                    )
                await self._phase(session, run_id, "demand")
                for index, buyer in enumerate(buyers):
                    await offers.fill_or_kill(
                        FillOrKillCreate(
                            buyer_id=buyer.id,
                            query_text=f"vintage {categories[index]} consignment",
                            semantic_tags=[categories[index], "vintage"],
                            quantity=8 + index * 2,
                            target_total=100 + index * 30,
                            tolerance_percent=0.15,
                            match_preset=(
                                MatchPreset.CHEAPEST
                                if index == 0
                                else MatchPreset.CLOSEST_MATCH
                            ),
                            idempotency_key=f"demo-{run_id}-{index}",
                        )
                    )
                    await MarketAnalyticsService(session).snapshot(
                        demo_run_id=run_id,
                        simulator_side="demand",
                        strategy="balanced",
                    )
                    await asyncio.sleep(generator.uniform(0.5, 1.0))
                await self._phase(session, run_id, "complete")
                run = await session.get(DemoRun, run_id)
                assert run is not None
                run.status = "completed"
                run.completed_at = datetime.now(timezone.utc)
                await session.commit()
        except Exception:
            async with self._sessions() as session:
                run = await session.get(DemoRun, run_id)
                if run:
                    run.status = "failed"
                    run.phase = "failed"
                    await session.commit()

    async def _participant(
        self,
        session: AsyncSession,
        market: MarketMakerService,
        name: str,
        email: str,
        role: ParticipantRoleSchema,
    ) -> Participant:
        result = await session.execute(
            select(Participant).where(Participant.email == email)
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing
        created = await market.create_participant(
            ParticipantCreate(name=name, email=email, role=role)
        )
        participant = await session.get(Participant, created.id)
        assert participant is not None
        return participant

    async def _phase(self, session: AsyncSession, run_id: int, phase: str) -> None:
        run = await session.get(DemoRun, run_id)
        assert run is not None
        run.phase = phase
        await session.commit()
        await event_bus.publish(
            MarketEvent(
                event="demo_phase",
                payload={"run_id": run_id, "phase": phase},
            )
        )


demo_service = DemoService(SessionLocal)
