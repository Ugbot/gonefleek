import asyncio
import logging
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from gonefleek.config import settings
from gonefleek.database import SessionLocal
from gonefleek.models.entities import (
    Bid,
    BundleComponent,
    ConsignmentFill,
    ConsignmentOrder,
    InventoryOffer,
    Lot,
    OfferPurchase,
    OfferBundle,
    OfferSemanticTag,
    Participant,
    PriceObservation,
    SellerPolicy,
    VolumeDiscountTier,
)
from gonefleek.ontology.client import QLeverClient, QLeverError
from gonefleek.ontology.namespaces import MARKET_GRAPH, ResourceKind, resource_iri
from gonefleek.ontology.projector import Entity, RdfProjector

logger = logging.getLogger(__name__)

_MODEL_BY_KIND = {
    ResourceKind.PARTICIPANT: Participant,
    ResourceKind.LOT: Lot,
    ResourceKind.BID: Bid,
    ResourceKind.PRICE_OBSERVATION: PriceObservation,
    ResourceKind.OFFER: InventoryOffer,
    ResourceKind.PURCHASE: OfferPurchase,
    ResourceKind.CONSIGNMENT: ConsignmentOrder,
    ResourceKind.CONSIGNMENT_FILL: ConsignmentFill,
    ResourceKind.SELLER_POLICY: SellerPolicy,
    ResourceKind.DISCOUNT_TIER: VolumeDiscountTier,
    ResourceKind.SEMANTIC_TAG: OfferSemanticTag,
    ResourceKind.OFFER_BUNDLE: OfferBundle,
    ResourceKind.BUNDLE_COMPONENT: BundleComponent,
}


class OntologyStatus(StrEnum):
    READY = "ready"
    SYNCING = "syncing"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class EntityRef:
    kind: ResourceKind
    entity_id: int


class OntologySyncService:
    def __init__(
        self,
        client: QLeverClient,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        enabled: bool,
        batch_size: int,
        retry_seconds: float,
    ) -> None:
        self._client = client
        self._session_factory = session_factory
        self._enabled = enabled
        self._batch_size = max(1, batch_size)
        self._retry_seconds = max(0.1, retry_seconds)
        self._projector = RdfProjector()
        self._pending: set[EntityRef] = set()
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._reconcile_requested = False
        self._failure_count = 0
        self._status = (
            OntologyStatus.UNAVAILABLE if enabled else OntologyStatus.DISABLED
        )

    @property
    def status(self) -> OntologyStatus:
        return self._status

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    async def start(self) -> None:
        if not self._enabled or self._task is not None:
            return
        self._stop.clear()
        self.request_reconcile()
        self._task = asyncio.create_task(self._run(), name="ontology-sync")

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._task is not None:
            await self._task
            self._task = None
        await self._client.close()

    def enqueue(self, kind: ResourceKind, entity_id: int) -> None:
        if not self._enabled:
            return
        self._pending.add(EntityRef(kind, entity_id))
        self._wake.set()

    def request_reconcile(self) -> None:
        if not self._enabled:
            return
        self._reconcile_requested = True
        self._wake.set()

    async def reconcile(self) -> None:
        if not self._enabled:
            return
        self._status = OntologyStatus.SYNCING
        async with self._session_factory() as session:
            participants = list(
                (await session.execute(select(Participant).order_by(Participant.id)))
                .scalars()
                .all()
            )
            lots = list(
                (await session.execute(select(Lot).order_by(Lot.id))).scalars().all()
            )
            bids = list(
                (await session.execute(select(Bid).order_by(Bid.id))).scalars().all()
            )
            observations = list(
                (
                    await session.execute(
                        select(PriceObservation).order_by(PriceObservation.id)
                    )
                )
                .scalars()
                .all()
            )
            extra_entities: list[Entity] = []
            for model in (
                InventoryOffer,
                OfferPurchase,
                ConsignmentOrder,
                ConsignmentFill,
                SellerPolicy,
                VolumeDiscountTier,
                OfferSemanticTag,
                OfferBundle,
                BundleComponent,
            ):
                extra_entities.extend(
                    list(
                        (await session.execute(select(model).order_by(model.id)))
                        .scalars()
                        .all()
                    )
                )

            await self._client.update(f"CLEAR SILENT GRAPH {MARKET_GRAPH.n3()}")
            entities: list[Entity] = [
                *participants,
                *lots,
                *bids,
                *observations,
                *extra_entities,
            ]
            for offset in range(0, len(entities), self._batch_size):
                triples = "\n".join(
                    self._projector.project(entity)
                    for entity in entities[offset : offset + self._batch_size]
                )
                if triples:
                    await self._client.update(self._insert_data(triples))
        self._status = OntologyStatus.READY

    async def wait_until_idle(self, timeout_seconds: float = 10.0) -> None:
        async with asyncio.timeout(timeout_seconds):
            while (
                self._status == OntologyStatus.SYNCING
                or self._pending
                or self._reconcile_requested
            ):
                await asyncio.sleep(0.02)

    async def _run(self) -> None:
        while not self._stop.is_set():
            await self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                break

            try:
                if self._reconcile_requested:
                    self._pending.clear()
                    await self.reconcile()
                    self._reconcile_requested = False
                else:
                    await self._sync_pending_batch()
                self._failure_count = 0
            except (QLeverError, OSError):
                self._failure_count += 1
                self._status = OntologyStatus.UNAVAILABLE
                logger.warning(
                    "Ontology projection unavailable; retrying in background"
                )
                await self._wait_before_retry()

            if self._pending or self._reconcile_requested:
                self._wake.set()

    async def _sync_pending_batch(self) -> None:
        refs: list[EntityRef] = []
        while self._pending and len(refs) < self._batch_size:
            refs.append(self._pending.pop())
        if not refs:
            return

        self._status = OntologyStatus.SYNCING
        statements: list[str] = []
        async with self._session_factory() as session:
            for ref in refs:
                model = _MODEL_BY_KIND[ref.kind]
                entity = await session.get(model, ref.entity_id)
                statements.append(self._replace_statement(ref, entity))

        try:
            await self._client.update(";\n".join(statements))
        except QLeverError:
            self._pending.update(refs)
            raise
        self._status = OntologyStatus.READY

    def _replace_statement(self, ref: EntityRef, entity: Entity | None) -> str:
        subject = resource_iri(ref.kind, ref.entity_id)
        delete = (
            f"DELETE WHERE {{ GRAPH {MARKET_GRAPH.n3()} "
            f"{{ {subject.n3()} ?predicate ?object }} }}"
        )
        if entity is None:
            return delete
        return f"{delete};\n{self._insert_data(self._projector.project(entity))}"

    def _insert_data(self, triples: str) -> str:
        return f"INSERT DATA {{ GRAPH {MARKET_GRAPH.n3()} {{\n{triples}\n}} }}"

    async def _wait_before_retry(self) -> None:
        delay = min(
            self._retry_seconds * (2 ** min(self._failure_count - 1, 4)),
            30.0,
        )
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=delay)
        except TimeoutError:
            pass


ontology_sync = OntologySyncService(
    QLeverClient(
        settings.qlever_url,
        settings.qlever_access_token,
        settings.ontology_timeout_seconds,
    ),
    SessionLocal,
    enabled=settings.ontology_enabled,
    batch_size=settings.ontology_sync_batch_size,
    retry_seconds=settings.ontology_retry_seconds,
)
