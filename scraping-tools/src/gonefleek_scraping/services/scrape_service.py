from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from gonefleek_scraping.config import settings
from gonefleek_scraping.schemas.jobs import (
    AbsorbRequest,
    ExportedFileRead,
    HealthRead,
    ImportRequest,
    JobStatus,
    ScrapeJobCreate,
    ScrapeJobRead,
)
from gonefleek_scraping.services.job_store import JobStore
from gonefleek_scraping.workflow import run_scrape_workflow

logger = logging.getLogger(__name__)


class ScrapeService:
    def __init__(self, job_store: JobStore) -> None:
        self.job_store = job_store
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def start_job(self, config: ScrapeJobCreate) -> ScrapeJobRead:
        job = self.job_store.create_job(config)
        task = asyncio.create_task(self._run_job(job.id))
        self._tasks[job.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job.id, None))
        return job

    async def get_job(self, job_id: str) -> ScrapeJobRead | None:
        return self.job_store.get_job(job_id)

    async def list_jobs(self, *, limit: int = 20) -> list[ScrapeJobRead]:
        return self.job_store.list_jobs(limit=limit)

    async def absorb_more(self, request: AbsorbRequest) -> ScrapeJobRead:
        categories = request.categories or settings.default_categories
        config = ScrapeJobCreate(
            categories=categories,
            max_items_per_category=request.max_items_per_category,
            enrich_product_details=request.enrich_product_details,
            trigger_import=request.trigger_import,
            request_delay_seconds=request.request_delay_seconds,
        )
        return await self.start_job(config)

    async def list_exported_files(self) -> list[ExportedFileRead]:
        output_dir = settings.scrape_output_dir.resolve()
        if not output_dir.exists():
            return []
        files: list[ExportedFileRead] = []
        for path in sorted(output_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            listing_count = 0
            scraped_at: str | None = None
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                listings = data.get("listings", [])
                listing_count = len(listings) if isinstance(listings, list) else 0
                scraped_at = data.get("scraped_at")
            except (OSError, json.JSONDecodeError):
                pass
            files.append(
                ExportedFileRead(
                    filename=path.name,
                    path=str(path),
                    listing_count=listing_count,
                    scraped_at=scraped_at,
                    size_bytes=path.stat().st_size,
                )
            )
        return files

    async def read_exported_file(self, filename: str) -> dict[str, Any]:
        safe_name = Path(filename).name
        path = settings.scrape_output_dir.resolve() / safe_name
        if not path.exists():
            raise FileNotFoundError(f"File not found: {safe_name}")
        return json.loads(path.read_text(encoding="utf-8"))

    async def import_to_market(self, request: ImportRequest) -> dict[str, Any]:
        url = f"{settings.api_base_url.rstrip('/')}/api/v1/data/scraped/import-all"
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                url,
                params={
                    "go_live": request.go_live,
                    "duration_minutes": request.duration_minutes,
                },
            )
        if response.status_code >= 400:
            return {
                "ok": False,
                "status_code": response.status_code,
                "detail": response.text,
            }
        return {"ok": True, "result": response.json()}

    async def health(self) -> HealthRead:
        last = self.job_store.last_completed()
        return HealthRead(
            status="ok",
            active_jobs=self.job_store.count_active(),
            last_completed_job_id=last.id if last else None,
            mcp_enabled=settings.mcp_enabled,
            output_dir=str(settings.scrape_output_dir.resolve()),
            default_request_delay_seconds=settings.request_delay_seconds,
        )

    async def run_sync(
        self,
        config: ScrapeJobCreate,
        *,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        sid = session_id or f"scrape-{uuid.uuid4().hex[:8]}"
        categories = ",".join(config.categories)
        return await run_scrape_workflow(
            sid,
            categories,
            max_items_per_category=config.max_items_per_category,
            trigger_import=config.trigger_import,
            enrich_product_details=config.enrich_product_details,
            request_delay_seconds=config.request_delay_seconds,
        )

    async def _run_job(self, job_id: str) -> None:
        job = self.job_store.get_job(job_id)
        if job is None:
            return
        self.job_store.update_job(job_id, status=JobStatus.RUNNING)
        config = ScrapeJobCreate(
            categories=job.categories,
            max_items_per_category=job.max_items_per_category,
            enrich_product_details=job.enrich_product_details,
            trigger_import=job.trigger_import,
            request_delay_seconds=job.request_delay_seconds,
        )
        try:
            result = await self.run_sync(config, session_id=job.session_id)
            status = JobStatus.COMPLETED if result.get("status") == "completed" else JobStatus.FAILED
            error = result.get("error")
            self.job_store.update_job(
                job_id,
                status=status,
                result=result,
                error=str(error) if error else None,
            )
        except Exception as exc:
            logger.exception("Scrape job %s failed", job_id)
            self.job_store.update_job(
                job_id,
                status=JobStatus.FAILED,
                error=str(exc),
            )
