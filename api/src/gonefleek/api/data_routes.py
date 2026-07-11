from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.cache import cache_service
from gonefleek.config import settings
from gonefleek.data.generators import ScrapedDataLoader
from gonefleek.data.importer import DataImporter
from gonefleek.database import get_session
from gonefleek.schemas import (
    DataImportResult,
    ScrapedImportRequest,
    SyntheticSeedRequest,
)
from gonefleek.services.offer_market import OfferMarketService

router = APIRouter(prefix="/api/v1/data", tags=["data"])


def get_importer(session: AsyncSession = Depends(get_session)) -> DataImporter:
    return DataImporter(session)


@router.get("/scraped/files")
async def list_scraped_files() -> dict[str, object]:
    loader = ScrapedDataLoader()
    return {"files": loader.list_files(), "directory": str(settings.scraped_dir)}


@router.post("/synthetic", response_model=DataImportResult)
async def seed_synthetic_data(
    request: SyntheticSeedRequest,
    importer: DataImporter = Depends(get_importer),
) -> DataImportResult:
    try:
        return await importer.seed_synthetic(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scraped/import", response_model=DataImportResult)
async def import_scraped_data(
    request: ScrapedImportRequest,
    importer: DataImporter = Depends(get_importer),
) -> DataImportResult:
    try:
        result = await importer.import_scraped_file(
            request.filename,
            go_live=request.go_live,
            duration_minutes=request.duration_minutes,
        )
        if not request.go_live:
            await OfferMarketService(importer.session).backfill_scraped_drafts()
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scraped/import-all", response_model=DataImportResult)
async def import_all_scraped_data(
    go_live: bool = False,
    duration_minutes: int = 60,
    importer: DataImporter = Depends(get_importer),
) -> DataImportResult:
    result = await importer.import_all_scraped(
        go_live=go_live,
        duration_minutes=duration_minutes,
    )
    if not go_live:
        await OfferMarketService(importer.session).backfill_scraped_drafts()
    cache_service.invalidate_lots()
    cache_service.set_scrape_status(result.model_dump(mode="json"))
    return result
