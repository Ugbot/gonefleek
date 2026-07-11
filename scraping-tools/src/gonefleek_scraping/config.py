from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class ScraperSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="GONEFLEEK_SCRAPER_")

    joinfleek_base_url: str = "https://www.joinfleek.com"
    api_base_url: str = "http://127.0.0.1:8000"
    scrape_output_dir: Path = Path("../api/data/scraped")
    default_categories: list[str] = ["denim", "y2k", "sportswear", "tees"]
    max_items_per_category: int = 10
    enrich_product_details: bool = True
    request_timeout: float = 30.0
    request_delay_seconds: float = 15.0
    user_agent: str = "GoneFleekScraper/0.1 (hackathon)"

    api_host: str = "0.0.0.0"
    api_port: int = 8010
    job_db_path: Path = Path(".data/scraper_jobs.db")
    mcp_enabled: bool = True


settings = ScraperSettings()
