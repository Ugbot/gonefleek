import enum
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from gonefleek.database import Base


class DataSource(str, enum.Enum):
    MANUAL = "manual"
    SYNTHETIC = "synthetic"
    SCRAPED = "scraped"


class ParticipantRole(str, enum.Enum):
    SUPPLIER = "supplier"
    BUYER = "buyer"


class AuctionType(str, enum.Enum):
    ENGLISH = "english"
    DUTCH = "dutch"


class LotStatus(str, enum.Enum):
    DRAFT = "draft"
    LIVE = "live"
    MATCHED = "matched"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class BidStatus(str, enum.Enum):
    ACTIVE = "active"
    OUTBID = "outbid"
    WINNING = "winning"
    MATCHED = "matched"
    REJECTED = "rejected"


class ObservationSource(str, enum.Enum):
    SCRAPED_LISTING = "scraped_listing"
    AUCTION_MATCH = "auction_match"


class OfferStatus(str, enum.Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    EXHAUSTED = "exhausted"
    AUCTIONED = "auctioned"


class ConsignmentStatus(str, enum.Enum):
    FILLED = "filled"
    KILLED = "killed"


class MatchPreset(str, enum.Enum):
    BALANCED = "balanced"
    CHEAPEST = "cheapest"
    CLOSEST_MATCH = "closest_match"


class BundleStatus(str, enum.Enum):
    ACTIVE = "active"
    RELEASED = "released"
    SOLD = "sold"


class Participant(Base):
    __tablename__ = "participants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    role: Mapped[ParticipantRole] = mapped_column(Enum(ParticipantRole), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lots: Mapped[list["Lot"]] = relationship(back_populates="supplier")
    bids: Mapped[list["Bid"]] = relationship(back_populates="buyer")
    supplier_profile: Mapped["SupplierProfile | None"] = relationship(
        back_populates="participant",
        cascade="all, delete-orphan",
        uselist=False,
    )


class Lot(Base):
    __tablename__ = "lots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    grade: Mapped[str] = mapped_column(String(20), default="A/B")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    auction_type: Mapped[AuctionType] = mapped_column(
        Enum(AuctionType), default=AuctionType.ENGLISH
    )
    status: Mapped[LotStatus] = mapped_column(Enum(LotStatus), default=LotStatus.DRAFT)
    reserve_price: Mapped[float] = mapped_column(Float, nullable=False)
    ask_price: Mapped[float] = mapped_column(Float, nullable=False)
    floor_price: Mapped[float] = mapped_column(Float, default=0.0)
    current_price: Mapped[float] = mapped_column(Float, nullable=False)
    min_bid_increment: Mapped[float] = mapped_column(Float, default=5.0)
    dutch_tick_amount: Mapped[float] = mapped_column(Float, default=10.0)
    dutch_tick_seconds: Mapped[int] = mapped_column(Integer, default=10)
    ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    winning_bid_id: Mapped[int | None] = mapped_column(
        ForeignKey("bids.id", use_alter=True, name="fk_lot_winning_bid"),
        nullable=True,
    )
    data_source: Mapped[DataSource] = mapped_column(
        Enum(DataSource), default=DataSource.MANUAL
    )
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    supplier: Mapped[Participant] = relationship(back_populates="lots")
    bids: Mapped[list["Bid"]] = relationship(
        back_populates="lot",
        foreign_keys="Bid.lot_id",
        cascade="all, delete-orphan",
    )
    price_observations: Mapped[list["PriceObservation"]] = relationship(
        back_populates="lot",
    )


class Bid(Base):
    __tablename__ = "bids"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("lots.id"), nullable=False)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[BidStatus] = mapped_column(Enum(BidStatus), default=BidStatus.ACTIVE)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lot: Mapped[Lot] = relationship(
        back_populates="bids",
        foreign_keys=[lot_id],
    )
    buyer: Mapped[Participant] = relationship(back_populates="bids")


class SupplierProfile(Base):
    __tablename__ = "supplier_profiles"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_vendor_id",
            name="uq_supplier_profile_source_vendor",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), unique=True, nullable=False
    )
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    external_vendor_id: Mapped[str] = mapped_column(String(160), nullable=False)
    simulation_seed: Mapped[int] = mapped_column(Integer, nullable=False)
    urgency: Mapped[float] = mapped_column(Float, nullable=False)
    preferred_auction_type: Mapped[AuctionType] = mapped_column(
        Enum(AuctionType), nullable=False
    )
    activation_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    max_live_lots: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    participant: Mapped[Participant] = relationship(back_populates="supplier_profile")


class PriceObservation(Base):
    __tablename__ = "price_observations"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_id",
            "observed_at",
            name="uq_price_observation_identity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[ObservationSource] = mapped_column(
        Enum(ObservationSource), nullable=False
    )
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    grade: Mapped[str] = mapped_column(String(20), nullable=False)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_price: Mapped[float] = mapped_column(Float, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("lots.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lot: Mapped[Lot | None] = relationship(back_populates="price_observations")


class SellerPolicy(Base):
    __tablename__ = "seller_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_profile_id: Mapped[int] = mapped_column(
        ForeignKey("supplier_profiles.id"), unique=True, nullable=False
    )
    default_decay_percent: Mapped[float] = mapped_column(Float, default=0.02)
    decay_interval_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    floor_ratio: Mapped[float] = mapped_column(Float, default=0.65)
    remainder_age_seconds: Mapped[int] = mapped_column(Integer, default=86400)
    remainder_quantity_threshold: Mapped[int] = mapped_column(Integer, default=10)
    automation_enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryOffer(Base):
    __tablename__ = "inventory_offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), nullable=False
    )
    source_lot_id: Mapped[int | None] = mapped_column(
        ForeignKey("lots.id"), nullable=True, unique=True
    )
    remainder_lot_id: Mapped[int | None] = mapped_column(
        ForeignKey("lots.id"), nullable=True
    )
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    grade: Mapped[str] = mapped_column(String(20), default="A/B")
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    original_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    base_unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    floor_unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    decay_percent: Mapped[float] = mapped_column(Float, nullable=False)
    decay_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    decay_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_decay_interval: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[OfferStatus] = mapped_column(
        Enum(OfferStatus), default=OfferStatus.ACTIVE
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    tiers: Mapped[list["VolumeDiscountTier"]] = relationship(
        back_populates="offer", cascade="all, delete-orphan"
    )
    tags: Mapped[list["OfferSemanticTag"]] = relationship(
        back_populates="offer", cascade="all, delete-orphan"
    )


class VolumeDiscountTier(Base):
    __tablename__ = "volume_discount_tiers"
    __table_args__ = (
        UniqueConstraint("offer_id", "min_quantity", name="uq_offer_tier_quantity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_percent: Mapped[float] = mapped_column(Float, nullable=False)

    offer: Mapped[InventoryOffer] = relationship(back_populates="tiers")


class OfferPurchase(Base):
    __tablename__ = "offer_purchases"
    __table_args__ = (
        UniqueConstraint(
            "buyer_id", "idempotency_key", name="uq_purchase_buyer_idempotency"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    buyer_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    total_price: Mapped[float] = mapped_column(Float, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ConsignmentOrder(Base):
    __tablename__ = "consignment_orders"
    __table_args__ = (
        UniqueConstraint(
            "buyer_id", "idempotency_key", name="uq_consignment_buyer_idempotency"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    semantic_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    requested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    target_total: Mapped[float] = mapped_column(Float, nullable=False)
    tolerance_percent: Mapped[float] = mapped_column(Float, nullable=False)
    match_preset: Mapped[MatchPreset] = mapped_column(Enum(MatchPreset), nullable=False)
    weights: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False)
    final_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[ConsignmentStatus] = mapped_column(
        Enum(ConsignmentStatus), nullable=False
    )
    killed_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    fills: Mapped[list["ConsignmentFill"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class ConsignmentFill(Base):
    __tablename__ = "consignment_fills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("consignment_orders.id"), nullable=False
    )
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("offer_purchases.id"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_price: Mapped[float] = mapped_column(Float, nullable=False)
    price_score: Mapped[float] = mapped_column(Float, nullable=False)
    vector_score: Mapped[float] = mapped_column(Float, nullable=False)
    semantic_score: Mapped[float] = mapped_column(Float, nullable=False)
    weighted_score: Mapped[float] = mapped_column(Float, nullable=False)

    order: Mapped[ConsignmentOrder] = relationship(back_populates="fills")


class ProductEmbedding(Base):
    __tablename__ = "product_embeddings"
    __table_args__ = (
        UniqueConstraint("offer_id", "model_name", name="uq_offer_embedding_model"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OfferSemanticTag(Base):
    __tablename__ = "offer_semantic_tags"
    __table_args__ = (
        UniqueConstraint("offer_id", "tag_iri", name="uq_offer_semantic_tag"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    tag_iri: Mapped[str] = mapped_column(String(300), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    offer: Mapped[InventoryOffer] = relationship(back_populates="tags")


class OfferBundle(Base):
    __tablename__ = "offer_bundles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bundle_offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), unique=True, nullable=False
    )
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), nullable=False
    )
    discount_percent: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[BundleStatus] = mapped_column(
        Enum(BundleStatus), default=BundleStatus.ACTIVE
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    components: Mapped[list["BundleComponent"]] = relationship(
        back_populates="bundle", cascade="all, delete-orphan"
    )


class BundleComponent(Base):
    __tablename__ = "bundle_components"
    __table_args__ = (
        UniqueConstraint("bundle_id", "source_offer_id", name="uq_bundle_source_offer"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bundle_id: Mapped[int] = mapped_column(
        ForeignKey("offer_bundles.id"), nullable=False
    )
    source_offer_id: Mapped[int] = mapped_column(
        ForeignKey("inventory_offers.id"), nullable=False
    )
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)

    bundle: Mapped[OfferBundle] = relationship(back_populates="components")


class DemoRun(Base):
    __tablename__ = "demo_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    phase: Mapped[str] = mapped_column(String(80), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MarketMetricPoint(Base):
    __tablename__ = "market_metric_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    demo_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("demo_runs.id"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    active_supply: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_units: Mapped[int] = mapped_column(Integer, nullable=False)
    sold_units: Mapped[int] = mapped_column(Integer, nullable=False)
    gross_market_value: Mapped[float] = mapped_column(Float, nullable=False)
    protected_floor_value: Mapped[float] = mapped_column(Float, nullable=False)
    realized_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    clearing_unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    filled_consignments: Mapped[int] = mapped_column(Integer, nullable=False)
    killed_consignments: Mapped[int] = mapped_column(Integer, nullable=False)
    simulator_side: Mapped[str | None] = mapped_column(String(20), nullable=True)
    strategy: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
