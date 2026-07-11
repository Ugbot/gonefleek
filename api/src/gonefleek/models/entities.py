import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, String, Text, func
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


class Lot(Base):
    __tablename__ = "lots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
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
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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
