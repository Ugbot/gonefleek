from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ScrapeJobCreate(BaseModel):
    categories: list[str] = Field(default_factory=lambda: ["denim", "y2k", "sportswear", "tees"])
    max_items_per_category: int = Field(default=10, gt=0, le=100)
    enrich_product_details: bool = True
    trigger_import: bool = False


class AbsorbRequest(BaseModel):
    categories: list[str] | None = None
    max_items_per_category: int = Field(default=20, gt=0, le=100)
    enrich_product_details: bool = True
    trigger_import: bool = True


class ImportRequest(BaseModel):
    go_live: bool = True
    duration_minutes: int = Field(default=60, gt=0)


class ScrapeJobRead(BaseModel):
    id: str
    status: JobStatus
    categories: list[str]
    max_items_per_category: int
    enrich_product_details: bool
    trigger_import: bool
    session_id: str
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class ExportedFileRead(BaseModel):
    filename: str
    path: str
    listing_count: int
    scraped_at: str | None = None
    size_bytes: int


class HealthRead(BaseModel):
    status: str
    active_jobs: int
    last_completed_job_id: str | None = None
    mcp_enabled: bool
    output_dir: str
