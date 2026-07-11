from __future__ import annotations

from gonefleek_scraping.config import settings
from gonefleek_scraping.services.job_store import JobStore
from gonefleek_scraping.services.scrape_service import ScrapeService

_store: JobStore | None = None
_service: ScrapeService | None = None


def get_job_store() -> JobStore:
    global _store
    if _store is None:
        _store = JobStore(settings.job_db_path.resolve())
    return _store


def get_scrape_service() -> ScrapeService:
    global _service
    if _service is None:
        _service = ScrapeService(get_job_store())
    return _service
