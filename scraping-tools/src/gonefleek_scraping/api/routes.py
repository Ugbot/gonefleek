from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from gonefleek_scraping.api.deps import get_scrape_service
from gonefleek_scraping.schemas.jobs import (
    AbsorbRequest,
    ExportedFileRead,
    HealthRead,
    ImportRequest,
    ScrapeJobCreate,
    ScrapeJobRead,
)
from gonefleek_scraping.services.scrape_service import ScrapeService

router = APIRouter(prefix="/api/v1")


@router.get("/health", response_model=HealthRead)
async def health(service: ScrapeService = Depends(get_scrape_service)) -> HealthRead:
    return await service.health()


@router.post("/scrape/jobs", response_model=ScrapeJobRead, status_code=202)
async def start_scrape_job(
    config: ScrapeJobCreate,
    service: ScrapeService = Depends(get_scrape_service),
) -> ScrapeJobRead:
    return await service.start_job(config)


@router.get("/scrape/jobs", response_model=list[ScrapeJobRead])
async def list_scrape_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    service: ScrapeService = Depends(get_scrape_service),
) -> list[ScrapeJobRead]:
    return await service.list_jobs(limit=limit)


@router.get("/scrape/jobs/{job_id}", response_model=ScrapeJobRead)
async def get_scrape_job(
    job_id: str,
    service: ScrapeService = Depends(get_scrape_service),
) -> ScrapeJobRead:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/scrape/absorb", response_model=ScrapeJobRead, status_code=202)
async def absorb_more_data(
    request: AbsorbRequest,
    service: ScrapeService = Depends(get_scrape_service),
) -> ScrapeJobRead:
    return await service.absorb_more(request)


@router.get("/scrape/files", response_model=list[ExportedFileRead])
async def list_scraped_files(
    service: ScrapeService = Depends(get_scrape_service),
) -> list[ExportedFileRead]:
    return await service.list_exported_files()


@router.post("/scrape/import")
async def import_to_market(
    request: ImportRequest,
    service: ScrapeService = Depends(get_scrape_service),
) -> dict:
    return await service.import_to_market(request)
