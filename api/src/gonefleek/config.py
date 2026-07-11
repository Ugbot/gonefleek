from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="GONEFLEEK_")

    app_name: str = "GoneFleek Market Maker"
    database_url: str = "sqlite+aiosqlite:///./gonefleek.db"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:8000"]
    default_min_bid_increment: float = 5.0
    dutch_tick_seconds: int = 10
    auction_extension_seconds: int = 30

    data_dir: Path = Path("data")
    scraped_dir: Path = Path("data/scraped")
    seed_on_startup: bool = True
    synthetic_suppliers: int = 4
    synthetic_buyers: int = 8
    synthetic_lots: int = 12
    import_scraped_on_startup: bool = True
    go_live_on_seed: bool = True

    cache_enabled: bool = True
    cache_ttl_seconds: int = 30
    cyredis_namespace: str = "gonefleek"

    ontology_enabled: bool = True
    qlever_url: str = "http://127.0.0.1:7019"
    qlever_access_token: str = "gonefleek-local-development"
    ontology_timeout_seconds: float = 5.0
    ontology_sync_batch_size: int = 100
    ontology_retry_seconds: float = 2.0


settings = Settings()
