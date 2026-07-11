from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ScrapedListing(BaseModel):
    """Normalized shape for listings scraped from joinfleek.com pages."""

    external_id: str | None = None
    source_url: str | None = None
    title: str
    description: str = ""
    supplier_name: str
    category: str
    grade: str = "A/B"
    quantity: int = Field(gt=0)
    price: float = Field(gt=0)
    country: str | None = None
    image_url: str | None = None
    scraped_at: datetime | None = None

    @field_validator("title", "supplier_name", "category")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field cannot be empty")
        return cleaned


class ScrapedDataset(BaseModel):
    source: str = "joinfleek.com"
    scraped_at: datetime | None = None
    listings: list[ScrapedListing]
