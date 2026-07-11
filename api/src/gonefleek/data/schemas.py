from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator


class ScrapedListing(BaseModel):
    """Normalized shape for listings scraped from joinfleek.com pages."""

    external_id: str | None = None
    source_url: str | None = None
    title: str
    description: str = ""
    supplier_name: str
    vendor_id: str | None = None
    category: str
    grade: str = "A/B"
    quantity: int = Field(gt=0)
    price: float | None = Field(default=None, gt=0)
    total_price: float | None = Field(default=None, gt=0)
    unit_price: float | None = Field(default=None, gt=0)
    currency: str = Field(default="GBP", min_length=3, max_length=3)
    currency_inferred: bool = True
    shipping_included: bool = False
    country: str | None = None
    image_url: str | None = None
    scraped_at: datetime | None = None
    supplier_confidence: float = Field(default=0.5, ge=0, le=1)
    grade_confidence: float = Field(default=0.5, ge=0, le=1)
    country_confidence: float = Field(default=0.5, ge=0, le=1)
    price_confidence: float = Field(default=0.5, ge=0, le=1)

    @field_validator("title", "supplier_name", "category")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field cannot be empty")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def normalize_prices(self) -> "ScrapedListing":
        total_price = self.total_price or self.price
        if total_price is None:
            raise ValueError("total_price or price is required")
        unit_price = self.unit_price or total_price / self.quantity
        self.total_price = round(total_price, 2)
        self.unit_price = round(unit_price, 4)
        self.price = self.total_price
        return self


class ScrapedDataset(BaseModel):
    source: str = "joinfleek.com"
    scraped_at: datetime | None = None
    listings: list[ScrapedListing]
