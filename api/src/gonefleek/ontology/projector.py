from datetime import datetime
from decimal import Decimal
from typing import TypeAlias

from rdflib import RDF, SKOS, XSD, Literal, URIRef
from rdflib.term import Node

from gonefleek.models.entities import (
    AuctionType,
    Bid,
    BidStatus,
    DataSource,
    Lot,
    LotStatus,
    Participant,
    ParticipantRole,
)
from gonefleek.ontology.namespaces import (
    GF,
    ResourceKind,
    dynamic_category_iri,
    resource_iri,
)

Entity: TypeAlias = Participant | Lot | Bid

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
        else:
            self._bid(entity)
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
        category_key = " ".join(lot.category.strip().casefold().split())
        category = _CATEGORY_MAP.get(category_key)
        if category is None:
            category = dynamic_category_iri(category_key)
            self._add(category, RDF.type, SKOS.Concept)
            self._add(category, SKOS.inScheme, GF.CategoryScheme)
            self._add(category, SKOS.broader, GF.VintageClothing)
            self._add(category, SKOS.prefLabel, Literal(lot.category))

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

    def _decimal(self, subject: URIRef, predicate: URIRef, value: float) -> None:
        self._add(
            subject,
            predicate,
            Literal(Decimal(str(value)), datatype=XSD.decimal),
        )
