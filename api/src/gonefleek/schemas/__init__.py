from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ParticipantRole(str, Enum):
    SUPPLIER = "supplier"
    BUYER = "buyer"


class AuctionType(str, Enum):
    ENGLISH = "english"
    DUTCH = "dutch"


class LotStatus(str, Enum):
    DRAFT = "draft"
    LIVE = "live"
    MATCHED = "matched"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class BidStatus(str, Enum):
    ACTIVE = "active"
    OUTBID = "outbid"
    WINNING = "winning"
    MATCHED = "matched"
    REJECTED = "rejected"


class DataSource(str, Enum):
    MANUAL = "manual"
    SYNTHETIC = "synthetic"
    SCRAPED = "scraped"


class OfferStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    EXHAUSTED = "exhausted"
    AUCTIONED = "auctioned"


class MatchPreset(str, Enum):
    BALANCED = "balanced"
    CHEAPEST = "cheapest"
    CLOSEST_MATCH = "closest_match"


class ParticipantCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    role: ParticipantRole


class ParticipantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    role: ParticipantRole
    created_at: datetime


class LotCreate(BaseModel):
    supplier_id: int
    title: str = Field(min_length=3, max_length=200)
    description: str = ""
    category: str = Field(min_length=2, max_length=80)
    grade: str = "A/B"
    quantity: int = Field(gt=0)
    auction_type: AuctionType = AuctionType.ENGLISH
    reserve_price: float = Field(gt=0)
    ask_price: float = Field(gt=0)
    floor_price: float = Field(ge=0, default=0)
    min_bid_increment: float = Field(gt=0, default=5.0)
    dutch_tick_amount: float = Field(gt=0, default=10.0)
    dutch_tick_seconds: int = Field(gt=0, default=10)
    duration_minutes: int = Field(gt=0, default=30)
    data_source: DataSource = DataSource.MANUAL
    source_url: str | None = None
    external_id: str | None = None
    image_url: str | None = None
    country: str | None = None


class LotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    supplier_id: int
    title: str
    description: str
    category: str
    grade: str
    quantity: int
    auction_type: AuctionType
    status: LotStatus
    reserve_price: float
    ask_price: float
    floor_price: float
    current_price: float
    min_bid_increment: float
    dutch_tick_amount: float
    dutch_tick_seconds: int
    ends_at: datetime | None
    winning_bid_id: int | None
    data_source: DataSource
    source_url: str | None
    external_id: str | None
    image_url: str | None
    country: str | None
    created_at: datetime
    updated_at: datetime


class BidCreate(BaseModel):
    buyer_id: int
    amount: float = Field(gt=0)


class BidRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    lot_id: int
    buyer_id: int
    amount: float
    status: BidStatus
    created_at: datetime


class MarketEvent(BaseModel):
    event: str
    lot_id: int | None = None
    payload: dict = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LotMatchResult(BaseModel):
    lot: LotRead
    winning_bid: BidRead | None = None
    match_price: float | None = None


class PriceQuoteRead(BaseModel):
    category: str
    grade: str
    country: str | None
    quantity: int
    ask_price: float
    reserve_price: float
    floor_price: float
    min_bid_increment: float
    unit_price: float
    sample_size: int
    confidence: float
    provenance: list[str]


class SupplierSimulationProfileRead(BaseModel):
    participant_id: int
    name: str
    source: str
    urgency: float
    preferred_auction_type: AuctionType
    activation_interval_seconds: int
    max_live_lots: int
    simulation_seed: int


class DiscountTierInput(BaseModel):
    min_quantity: int = Field(gt=0)
    discount_percent: float = Field(ge=0, lt=1)


class InventoryOfferCreate(BaseModel):
    supplier_id: int
    title: str = Field(min_length=3, max_length=200)
    description: str = ""
    category: str = Field(min_length=2, max_length=80)
    grade: str = "A/B"
    country: str | None = None
    quantity: int = Field(gt=0)
    base_unit_price: float = Field(gt=0)
    floor_unit_price: float = Field(gt=0)
    decay_percent: float = Field(ge=0, lt=1)
    decay_interval_seconds: int = Field(gt=0)
    tiers: list[DiscountTierInput] = Field(default_factory=list)
    semantic_tags: list[str] = Field(default_factory=list)


class InventoryOfferUpdate(BaseModel):
    expected_version: int = Field(gt=0)
    base_unit_price: float | None = Field(default=None, gt=0)
    floor_unit_price: float | None = Field(default=None, gt=0)
    decay_percent: float | None = Field(default=None, ge=0, lt=1)
    decay_interval_seconds: int | None = Field(default=None, gt=0)
    tiers: list[DiscountTierInput] | None = None
    semantic_tags: list[str] | None = None


class InventoryOfferRead(BaseModel):
    id: int
    supplier_id: int
    title: str
    description: str
    category: str
    grade: str
    country: str | None
    original_quantity: int
    remaining_quantity: int
    base_unit_price: float
    floor_unit_price: float
    current_unit_price: float
    decay_percent: float
    decay_interval_seconds: int
    completed_intervals: int
    status: OfferStatus
    version: int
    remainder_lot_id: int | None
    tiers: list[DiscountTierInput]
    semantic_tags: list[str]
    created_at: datetime
    updated_at: datetime
    available_quantity: int = 0
    reserved_quantity: int = 0
    external_id: str | None = None
    is_bundle: bool = False


class BundleComponentInput(BaseModel):
    offer_id: int
    quantity: int = Field(gt=0)


class BundleCreate(BaseModel):
    supplier_id: int
    title: str = Field(min_length=3, max_length=200)
    description: str = ""
    components: list[BundleComponentInput] = Field(min_length=2)
    discount_percent: float = Field(default=0.05, ge=0, lt=1)
    decay_percent: float = Field(default=0.01, ge=0, lt=1)
    decay_interval_seconds: int = Field(default=3600, gt=0)
    semantic_tags: list[str] = Field(default_factory=list)


class BundleComponentRead(BaseModel):
    offer_id: int
    title: str
    reserved_quantity: int
    available_quantity: int
    unit_price: float
    floor_unit_price: float


class BundleRead(BaseModel):
    id: int
    bundle_offer_id: int
    supplier_id: int
    title: str
    status: str
    discount_percent: float
    total_quantity: int
    base_total: float
    floor_total: float
    components: list[BundleComponentRead]


class ConsignmentFillRead(BaseModel):
    offer_id: int
    supplier_id: int
    quantity: int
    unit_price: float
    total_price: float
    price_score: float
    vector_score: float
    semantic_score: float
    weighted_score: float


class OfferPurchaseCreate(BaseModel):
    buyer_id: int
    quantity: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=120)


class OfferPurchaseRead(BaseModel):
    id: int
    offer_id: int
    buyer_id: int
    quantity: int
    unit_price: float
    total_price: float
    created_at: datetime


class FillOrKillCreate(BaseModel):
    buyer_id: int
    query_text: str = Field(min_length=3, max_length=500)
    semantic_tags: list[str] = Field(default_factory=list)
    quantity: int = Field(gt=0, le=10000)
    target_total: float = Field(gt=0)
    tolerance_percent: float = Field(ge=0, le=1)
    match_preset: MatchPreset = MatchPreset.BALANCED
    idempotency_key: str = Field(min_length=8, max_length=120)


class ConsignmentOrderRead(BaseModel):
    id: int
    buyer_id: int
    query_text: str
    requested_quantity: int
    target_total: float
    tolerance_percent: float
    match_preset: MatchPreset
    final_total: float | None
    status: str
    killed_reason: str | None
    fills: list[ConsignmentFillRead]
    created_at: datetime


class DemoRunRead(BaseModel):
    id: int
    seed: int
    status: str
    phase: str
    started_at: datetime
    completed_at: datetime | None


class SyntheticSeedRequest(BaseModel):
    suppliers: int = Field(default=4, ge=1, le=50)
    buyers: int = Field(default=8, ge=1, le=100)
    lots: int = Field(default=12, ge=1, le=200)
    go_live: bool = True
    duration_minutes: int = Field(default=60, gt=0)


class ScrapedImportRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    go_live: bool = False
    duration_minutes: int = Field(default=60, gt=0)


class DataImportResult(BaseModel):
    source: DataSource
    participants_created: int
    lots_created: int
    lots_updated: int = 0
    lots_skipped: int = 0
    observations_created: int = 0
    files_processed: list[str] = Field(default_factory=list)
