from datetime import datetime
from decimal import Decimal
from typing import TypeAlias

from rdflib import RDF, SKOS, XSD, Literal, URIRef
from rdflib.term import Node

from gonefleek.models.entities import (
    AuctionType,
    Bid,
    BidStatus,
    BundleComponent,
    DataSource,
    ConsignmentFill,
    ConsignmentOrder,
    InventoryOffer,
    Lot,
    LotStatus,
    Participant,
    ParticipantRole,
    PriceObservation,
    OfferPurchase,
    OfferBundle,
    OfferSemanticTag,
    SellerPolicy,
    VolumeDiscountTier,
)
from gonefleek.ontology.namespaces import (
    GF,
    ResourceKind,
    dynamic_category_iri,
    resource_iri,
)

Entity: TypeAlias = (
    Participant
    | Lot
    | Bid
    | PriceObservation
    | InventoryOffer
    | OfferPurchase
    | ConsignmentOrder
    | ConsignmentFill
    | SellerPolicy
    | VolumeDiscountTier
    | OfferSemanticTag
    | OfferBundle
    | BundleComponent
)

_CATEGORY_MAP: dict[str, URIRef] = {
    "accessories": GF.Accessories,
    "bottoms": GF.Bottoms,
    "denim": GF.Denim,
    "footwear": GF.Footwear,
    "jackets": GF.Outerwear,
    "knitwear": GF.Knitwear,
    "outerwear": GF.Outerwear,
    "shoes": GF.Footwear,
    "sportswear": GF.Sportswear,
    "tees": GF.Tops,
    "tops": GF.Tops,
}
_AUCTION_TYPES = {
    AuctionType.ENGLISH: GF.EnglishAuction,
    AuctionType.DUTCH: GF.DutchAuction,
}
_LOT_STATUSES = {
    LotStatus.DRAFT: GF.DraftLot,
    LotStatus.LIVE: GF.LiveLot,
    LotStatus.MATCHED: GF.MatchedLot,
    LotStatus.EXPIRED: GF.ExpiredLot,
    LotStatus.CANCELLED: GF.CancelledLot,
}
_BID_STATUSES = {
    BidStatus.ACTIVE: GF.ActiveBid,
    BidStatus.OUTBID: GF.OutbidBid,
    BidStatus.WINNING: GF.WinningBid,
    BidStatus.MATCHED: GF.MatchedBid,
    BidStatus.REJECTED: GF.RejectedBid,
}
_DATA_SOURCES = {
    DataSource.MANUAL: GF.ManualSource,
    DataSource.SYNTHETIC: GF.SyntheticSource,
    DataSource.SCRAPED: GF.ScrapedSource,
}


class RdfProjector:
    """Serialize ORM entities to N-Triples for SPARQL updates."""

    def __init__(self) -> None:
        self._lines: list[str] = []

    def project(self, entity: Entity) -> str:
        self._lines.clear()
        if isinstance(entity, Participant):
            self._participant(entity)
        elif isinstance(entity, Lot):
            self._lot(entity)
        elif isinstance(entity, Bid):
            self._bid(entity)
        elif isinstance(entity, PriceObservation):
            self._price_observation(entity)
        elif isinstance(entity, InventoryOffer):
            self._offer(entity)
        elif isinstance(entity, OfferPurchase):
            self._purchase(entity)
        elif isinstance(entity, ConsignmentOrder):
            self._consignment(entity)
        elif isinstance(entity, ConsignmentFill):
            self._consignment_fill(entity)
        elif isinstance(entity, SellerPolicy):
            self._seller_policy(entity)
        elif isinstance(entity, VolumeDiscountTier):
            self._discount_tier(entity)
        elif isinstance(entity, OfferBundle):
            self._bundle(entity)
        elif isinstance(entity, BundleComponent):
            self._bundle_component(entity)
        else:
            self._semantic_tag(entity)
        return "\n".join(self._lines)

    def _add(self, subject: URIRef, predicate: URIRef, obj: Node) -> None:
        self._lines.append(f"{subject.n3()} {predicate.n3()} {obj.n3()} .")

    def _optional_literal(
        self,
        subject: URIRef,
        predicate: URIRef,
        value: str | datetime | None,
        *,
        datatype: URIRef | None = None,
    ) -> None:
        if value is not None and value != "":
            rendered = value.isoformat() if isinstance(value, datetime) else value
            self._add(subject, predicate, Literal(rendered, datatype=datatype))

    def _participant(self, participant: Participant) -> None:
        subject = resource_iri(ResourceKind.PARTICIPANT, participant.id)
        role = GF.Supplier if participant.role == ParticipantRole.SUPPLIER else GF.Buyer
        self._add(subject, RDF.type, role)
        self._add(subject, GF.name, Literal(participant.name))
        self._add(subject, GF.email, Literal(participant.email))
        self._optional_literal(
            subject, GF.createdAt, participant.created_at, datatype=XSD.dateTime
        )

    def _lot(self, lot: Lot) -> None:
        subject = resource_iri(ResourceKind.LOT, lot.id)
        category = self._category(lot.category)

        self._add(subject, RDF.type, GF.Lot)
        self._add(
            subject,
            GF.suppliedBy,
            resource_iri(ResourceKind.PARTICIPANT, lot.supplier_id),
        )
        self._add(subject, GF.category, category)
        self._add(subject, GF.auctionType, _AUCTION_TYPES[lot.auction_type])
        self._add(subject, GF.lotStatus, _LOT_STATUSES[lot.status])
        self._add(subject, GF.dataSource, _DATA_SOURCES[lot.data_source])
        self._add(subject, GF.title, Literal(lot.title))
        self._add(subject, GF.description, Literal(lot.description))
        self._add(subject, GF.grade, Literal(lot.grade))
        self._add(subject, GF.quantity, Literal(lot.quantity, datatype=XSD.integer))
        self._decimal(subject, GF.reservePrice, lot.reserve_price)
        self._decimal(subject, GF.askPrice, lot.ask_price)
        self._decimal(subject, GF.floorPrice, lot.floor_price)
        self._decimal(subject, GF.currentPrice, lot.current_price)
        self._decimal(subject, GF.minBidIncrement, lot.min_bid_increment)
        self._optional_literal(subject, GF.country, lot.country)
        self._optional_literal(
            subject, GF.sourceUrl, lot.source_url, datatype=XSD.anyURI
        )
        self._optional_literal(subject, GF.externalId, lot.external_id)
        self._optional_literal(subject, GF.imageUrl, lot.image_url, datatype=XSD.anyURI)
        self._optional_literal(subject, GF.endsAt, lot.ends_at, datatype=XSD.dateTime)
        self._optional_literal(
            subject, GF.createdAt, lot.created_at, datatype=XSD.dateTime
        )
        self._optional_literal(
            subject, GF.updatedAt, lot.updated_at, datatype=XSD.dateTime
        )
        if lot.winning_bid_id is not None:
            self._add(
                subject,
                GF.winningBid,
                resource_iri(ResourceKind.BID, lot.winning_bid_id),
            )

    def _bid(self, bid: Bid) -> None:
        subject = resource_iri(ResourceKind.BID, bid.id)
        self._add(subject, RDF.type, GF.Bid)
        self._add(subject, GF.bidOn, resource_iri(ResourceKind.LOT, bid.lot_id))
        self._add(
            subject,
            GF.placedBy,
            resource_iri(ResourceKind.PARTICIPANT, bid.buyer_id),
        )
        self._add(subject, GF.bidStatus, _BID_STATUSES[bid.status])
        self._decimal(subject, GF.bidAmount, bid.amount)
        self._optional_literal(
            subject, GF.createdAt, bid.created_at, datatype=XSD.dateTime
        )

    def _price_observation(self, observation: PriceObservation) -> None:
        subject = resource_iri(ResourceKind.PRICE_OBSERVATION, observation.id)
        self._add(subject, RDF.type, GF.PriceObservation)
        self._add(subject, GF.category, self._category(observation.category))
        self._add(subject, GF.grade, Literal(observation.grade))
        self._add(
            subject, GF.quantity, Literal(observation.quantity, datatype=XSD.integer)
        )
        self._decimal(subject, GF.totalPrice, observation.total_price)
        self._decimal(subject, GF.unitPrice, observation.unit_price)
        self._add(subject, GF.currency, Literal(observation.currency))
        self._decimal(subject, GF.confidence, observation.confidence)
        self._add(subject, GF.observationSource, Literal(observation.source.value))
        self._add(subject, GF.sourceName, Literal(observation.source_name))
        self._add(
            subject,
            GF.observedAt,
            Literal(observation.observed_at.isoformat(), datatype=XSD.dateTime),
        )
        self._add(subject, GF.externalId, Literal(observation.external_id))
        self._optional_literal(subject, GF.country, observation.country)
        self._optional_literal(
            subject, GF.sourceUrl, observation.source_url, datatype=XSD.anyURI
        )
        if observation.lot_id is not None:
            self._add(
                subject,
                GF.observedLot,
                resource_iri(ResourceKind.LOT, observation.lot_id),
            )

    def _offer(self, offer: InventoryOffer) -> None:
        subject = resource_iri(ResourceKind.OFFER, offer.id)
        self._add(subject, RDF.type, GF.InventoryOffer)
        self._add(
            subject,
            GF.suppliedBy,
            resource_iri(ResourceKind.PARTICIPANT, offer.supplier_id),
        )
        self._add(subject, GF.category, self._category(offer.category))
        self._add(subject, GF.title, Literal(offer.title))
        self._add(subject, GF.grade, Literal(offer.grade))
        self._add(
            subject,
            GF.quantity,
            Literal(offer.original_quantity, datatype=XSD.integer),
        )
        self._add(
            subject,
            GF.quantityRemaining,
            Literal(offer.remaining_quantity, datatype=XSD.integer),
        )
        self._decimal(subject, GF.baseUnitPrice, offer.base_unit_price)
        self._decimal(subject, GF.floorUnitPrice, offer.floor_unit_price)
        self._decimal(subject, GF.decayPercent, offer.decay_percent)
        self._add(subject, GF.offerStatus, Literal(offer.status.value))

    def _purchase(self, purchase: OfferPurchase) -> None:
        subject = resource_iri(ResourceKind.PURCHASE, purchase.id)
        self._add(subject, RDF.type, GF.OfferPurchase)
        self._add(
            subject,
            GF.purchasedFrom,
            resource_iri(ResourceKind.OFFER, purchase.offer_id),
        )
        self._add(
            subject,
            GF.placedBy,
            resource_iri(ResourceKind.PARTICIPANT, purchase.buyer_id),
        )
        self._add(
            subject, GF.quantity, Literal(purchase.quantity, datatype=XSD.integer)
        )
        self._decimal(subject, GF.unitPrice, purchase.unit_price)
        self._decimal(subject, GF.totalPrice, purchase.total_price)

    def _consignment(self, order: ConsignmentOrder) -> None:
        subject = resource_iri(ResourceKind.CONSIGNMENT, order.id)
        self._add(subject, RDF.type, GF.ConsignmentOrder)
        self._add(
            subject,
            GF.placedBy,
            resource_iri(ResourceKind.PARTICIPANT, order.buyer_id),
        )
        self._add(subject, GF.queryText, Literal(order.query_text))
        self._add(
            subject,
            GF.quantity,
            Literal(order.requested_quantity, datatype=XSD.integer),
        )
        self._decimal(subject, GF.targetTotal, order.target_total)
        self._add(subject, GF.consignmentStatus, Literal(order.status.value))
        if order.final_total is not None:
            self._decimal(subject, GF.totalPrice, order.final_total)

    def _consignment_fill(self, fill: ConsignmentFill) -> None:
        subject = resource_iri(ResourceKind.CONSIGNMENT_FILL, fill.id)
        self._add(subject, RDF.type, GF.ConsignmentFill)
        self._add(
            subject,
            GF.partOfConsignment,
            resource_iri(ResourceKind.CONSIGNMENT, fill.order_id),
        )
        self._add(
            subject,
            GF.filledFrom,
            resource_iri(ResourceKind.OFFER, fill.offer_id),
        )
        self._add(subject, GF.quantity, Literal(fill.quantity, datatype=XSD.integer))
        self._decimal(subject, GF.totalPrice, fill.total_price)
        self._decimal(subject, GF.matchScore, fill.weighted_score)

    def _seller_policy(self, policy: SellerPolicy) -> None:
        subject = resource_iri(ResourceKind.SELLER_POLICY, policy.id)
        self._add(subject, RDF.type, GF.SellerPolicy)
        self._decimal(subject, GF.decayPercent, policy.default_decay_percent)
        self._decimal(subject, GF.floorRatio, policy.floor_ratio)

    def _discount_tier(self, tier: VolumeDiscountTier) -> None:
        subject = resource_iri(ResourceKind.DISCOUNT_TIER, tier.id)
        self._add(subject, RDF.type, GF.VolumeDiscountTier)
        self._add(
            subject,
            GF.tierFor,
            resource_iri(ResourceKind.OFFER, tier.offer_id),
        )
        self._add(
            subject,
            GF.minimumQuantity,
            Literal(tier.min_quantity, datatype=XSD.integer),
        )
        self._decimal(subject, GF.discountPercent, tier.discount_percent)

    def _semantic_tag(self, tag: OfferSemanticTag) -> None:
        subject = resource_iri(ResourceKind.SEMANTIC_TAG, tag.id)
        self._add(subject, RDF.type, GF.SemanticTag)
        self._add(
            subject,
            GF.tagFor,
            resource_iri(ResourceKind.OFFER, tag.offer_id),
        )
        self._add(subject, SKOS.prefLabel, Literal(tag.label))
        self._decimal(subject, GF.confidence, tag.confidence)

    def _bundle(self, bundle: OfferBundle) -> None:
        subject = resource_iri(ResourceKind.OFFER_BUNDLE, bundle.id)
        self._add(subject, RDF.type, GF.CompositeOffer)
        self._add(
            subject,
            GF.bundleOffer,
            resource_iri(ResourceKind.OFFER, bundle.bundle_offer_id),
        )
        self._add(subject, GF.bundleStatus, Literal(bundle.status.value))
        self._decimal(subject, GF.discountPercent, bundle.discount_percent)

    def _bundle_component(self, component: BundleComponent) -> None:
        subject = resource_iri(ResourceKind.BUNDLE_COMPONENT, component.id)
        self._add(subject, RDF.type, GF.BundleComponent)
        self._add(
            subject,
            GF.partOfBundle,
            resource_iri(ResourceKind.OFFER_BUNDLE, component.bundle_id),
        )
        self._add(
            subject,
            GF.composedOf,
            resource_iri(ResourceKind.OFFER, component.source_offer_id),
        )
        self._add(
            subject,
            GF.quantityReserved,
            Literal(component.reserved_quantity, datatype=XSD.integer),
        )

    def _category(self, name: str) -> URIRef:
        category_key = " ".join(name.strip().casefold().split())
        category = _CATEGORY_MAP.get(category_key)
        if category is not None:
            return category
        category = dynamic_category_iri(category_key)
        self._add(category, RDF.type, SKOS.Concept)
        self._add(category, SKOS.inScheme, GF.CategoryScheme)
        self._add(category, SKOS.broader, GF.VintageClothing)
        self._add(category, SKOS.prefLabel, Literal(name))
        return category

    def _decimal(self, subject: URIRef, predicate: URIRef, value: float) -> None:
        self._add(
            subject,
            predicate,
            Literal(Decimal(str(value)), datatype=XSD.decimal),
        )
