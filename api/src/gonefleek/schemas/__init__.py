from datetime import datetime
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
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class LotMatchResult(BaseModel):
    lot: LotRead
    winning_bid: BidRead | None = None
    match_price: float | None = None


class SyntheticSeedRequest(BaseModel):
    suppliers: int = Field(default=4, ge=1, le=50)
    buyers: int = Field(default=8, ge=1, le=100)
    lots: int = Field(default=12, ge=1, le=200)
    go_live: bool = True
    duration_minutes: int = Field(default=60, gt=0)


class ScrapedImportRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    go_live: bool = True
    duration_minutes: int = Field(default=60, gt=0)


class DataImportResult(BaseModel):
    source: DataSource
    participants_created: int
    lots_created: int
    lots_skipped: int = 0
    files_processed: list[str] = Field(default_factory=list)
